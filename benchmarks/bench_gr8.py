#!/usr/bin/env python3
import argparse, base64, concurrent.futures, hashlib, json, statistics, struct, subprocess, time, urllib.request, zlib

URL = "http://127.0.0.1:8100/v1/chat/completions"
MODEL = "GLM-5.3-Flash-EXL3"

def chat_stream(messages, max_tokens=256, temp=0.0):
    body = json.dumps({
        "model": MODEL,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temp,
        "reasoning_effort": "low",
        "stream": True,
        "stream_options": {"include_usage": True},
    }).encode()
    req = urllib.request.Request(URL, data=body, headers={"Content-Type": "application/json", "Authorization": "Bearer EMPTY"})
    t0 = time.perf_counter()
    t_first = None
    usage = None
    text_parts = []
    with urllib.request.urlopen(req, timeout=300) as resp:
        for raw in resp:
            if not raw.startswith(b"data: "):
                continue
            payload = raw[6:].strip()
            if payload == b"[DONE]":
                break
            chunk = json.loads(payload)
            if chunk.get("usage"):
                usage = chunk["usage"]
            choices = chunk.get("choices") or []
            if choices:
                delta = choices[0].get("delta", {})
                tok_txt = delta.get("content") or delta.get("reasoning_content") or delta.get("reasoning")
                if tok_txt and t_first is None:
                    t_first = time.perf_counter()
                if delta.get("content"):
                    text_parts.append(delta["content"])
    t_end = time.perf_counter()
    if t_first is None:
        t_first = t_end
    pt = usage["prompt_tokens"] if usage else 0
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0) if usage else 0
    ct = usage["completion_tokens"] if usage else 0
    ttft = t_first - t0
    dec_s = max(t_end - t_first, 1e-6)
    dec_tps = max(ct - 1, 0) / dec_s if ct > 1 else 0.0
    total_tps = ct / max(t_end - t0, 1e-6)
    return {
        "prompt_tokens": pt,
        "cached_tokens": cached,
        "completion_tokens": ct,
        "ttft": ttft,
        "dec_s": dec_s,
        "total_s": t_end - t0,
        "dec_tps": dec_tps,
        "total_tps": total_tps,
        "text": "".join(text_parts),
    }

def roce_snap():
    cmd = """for f in /sys/class/infiniband/*/ports/1/hw_counters/out_of_sequence /sys/class/infiniband/*/ports/1/hw_counters/packet_seq_err; do echo "$f=$(cat "$f")"; done
for dev in enp1s0f1np1 enP2p1s0f1np1; do ethtool -S "$dev" | grep -E "rx_prio0_buf_discard|rx_prio3_buf_discard|rx_prio3_packets|tx_prio3_packets" | sed "s/ *//;s/^/$dev./"; done"""
    out = subprocess.check_output(["bash", "-c", cmd]).decode().splitlines()
    return {k.strip(): int(v.strip()) for k, v in (l.split(":") if ":" in l else l.split("=") for l in out if "=" in l or ":" in l)}

def run_exactness():
    prompts = [
        "Compute the sum of primes below 50. Answer with the integer only.",
        "Write a Python one-liner to flatten a list of lists named x.",
        "List 5 short marketing hooks for a bilingual kids picture book about trying tofu.",
        "Explain Priority Flow Control in 2 concise sentences.",
    ]
    hashes = []
    for p in prompts:
        r = chat_stream([{"role": "user", "content": p}], max_tokens=128)
        hashes.append(hashlib.sha256(r["text"].encode()).hexdigest()[:12])

    # Vision PNG test
    w, h = 112, 112
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        rgb = (240, 20, 20) if y < h // 2 else (20, 60, 240)
        raw.extend(rgb * w)
    def ch(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xffffffff)
    png = b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(bytes(raw))) + ch(b"IEND", b"")
    b64 = base64.b64encode(png).decode()
    vr = chat_stream([{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
        {"type": "text", "text": "What two colors are in the top half and bottom half?"}
    ]}], max_tokens=128)
    vis_ok = ("red" in vr["text"].lower() and "blue" in vr["text"].lower())
    return hashes, vis_ok

_WORDS = ("the", "quick", "brown", "fox", "jumps", "over", "lazy", "dog", "server", "network", "memory", "token", "layer", "cache", "packet", "cluster", "batch", "prefill", "decode", "router", "expert", "weight", "tensor", "matrix", "stream", "window", "prefix", "session", "prompt", "output", "kernel", "thread")
def filler(salt, words):
    # ~1.03 tokens per word; salt at start busts cold prefix reuse cleanly
    head = f"salt {salt} "
    return head + " ".join(_WORDS[(i * 7 + (i // 32)) % 32] for i in range(words))

def run_concurrent_short(n, salt, max_tokens=220):
    prompts = [f"Run {salt}-{i}: Write a thorough 500-word technical essay on angle #{i} of RDMA RoCEv2 lossless Congestion Control, S2 speculative decoding, and FP8 KV compression for multi-agent LLM serving. Use numbered sections and do not stop early." for i in range(n)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=n) as ex:
        res = list(ex.map(lambda p: chat_stream([{"role": "user", "content": p}], max_tokens=max_tokens), prompts))
    agg_dec = sum(r["dec_tps"] for r in res)
    per_dec = statistics.median(r["dec_tps"] for r in res)
    ttft_med = statistics.median(r["ttft"] for r in res)
    cts = [r["completion_tokens"] for r in res]
    return {"agg_dec": round(agg_dec, 2), "per_dec": round(per_dec, 2), "ttft_med": round(ttft_med, 3), "min_ct": min(cts), "max_ct": max(cts)}

def run_prefill(target_words, salt):
    p = f"Cold prefill {salt}: Summarize in 1 sentence what follows. " + filler(salt, target_words)
    r = chat_stream([{"role": "user", "content": p}], max_tokens=16)
    uncached = max(r["prompt_tokens"] - r["cached_tokens"], 0)
    pf_tps = uncached / max(r["ttft"], 1e-6)
    return {"prompt_tok": r["prompt_tokens"], "cached": r["cached_tokens"], "ttft": r["ttft"], "pf_tps": pf_tps}

def run_agent_c4(salt):
    sys_prefix = "System policy and tool reference for multi-agent marketing & code execution: " + filler(f"sys_{salt}", 11800)  # ~11-12K tok shared prefix
    sess_prompts = [sys_prefix + f"\n\nSession {i} workspace context: " + filler(f"u_{salt}_{i}", 18000) + "\n\nGive 6 concise bullet points synthesizing next steps." for i in range(4)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        t1 = list(ex.map(lambda p: chat_stream([{"role": "user", "content": p}], max_tokens=200), sess_prompts))
    t1_ttft = statistics.median(r["ttft"] for r in t1)
    t1_agg = sum(r["dec_tps"] for r in t1)
    t1_per = statistics.median(r["dec_tps"] for r in t1)
    t1_cached = sum(r["cached_tokens"] for r in t1)
    t1_prompt = sum(r["prompt_tokens"] for r in t1)

    # Turn 2 warm follow-up
    msgs_list = [
        [
            {"role": "user", "content": sess_prompts[i]},
            {"role": "assistant", "content": t1[i]["text"] or "Acknowledged."},
            {"role": "user", "content": "Follow-up: expand point 2 and point 4 cleanly. " + filler(f"f2_{salt}_{i}", 200)},
        ]
        for i in range(4)
    ]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        t2 = list(ex.map(lambda m: chat_stream(m, max_tokens=200), msgs_list))
    t2_ttft = statistics.median(r["ttft"] for r in t2)
    t2_agg = sum(r["dec_tps"] for r in t2)
    t2_per = statistics.median(r["dec_tps"] for r in t2)
    return {
        "pt_avg": t1_prompt // 4,
        "t1_cached": t1_cached // 4,
        "t1_ttft": t1_ttft, "t1_agg": t1_agg, "t1_per": t1_per,
        "t2_ttft": t2_ttft, "t2_agg": t2_agg, "t2_per": t2_per,
    }

def run_mixed_c4(salt):
    dec_prompts = [f"Mixed {salt}-{i}: " + filler(f"mix_{salt}_{i}", 16000) + "\nWrite 10 numbered architectural observations." for i in range(3)]
    pf_prompt = f"Mixed prefill {salt}: " + filler(f"mixpf_{salt}", 24000) + "\nGive 1 sentence summary."
    def worker(idx):
        if idx < 3:
            return chat_stream([{"role": "user", "content": dec_prompts[idx]}], max_tokens=260)
        time.sleep(0.4)
        return chat_stream([{"role": "user", "content": pf_prompt}], max_tokens=16)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        res = list(ex.map(worker, range(4)))
    dec_rates = [r["dec_tps"] for r in res[:3]]
    return {"dec_per_med": statistics.median(dec_rates), "dec_3_agg": sum(dec_rates), "pf_ttft": res[3]["ttft"]}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--url", default="http://127.0.0.1:8100/v1/chat/completions")
    ap.add_argument("--model", default="GLM-5.3-Flash-EXL3")
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()
    global URL, MODEL
    URL = args.url
    MODEL = args.model

    salt = f"{args.label}_{int(time.time())}"
    r_before = roce_snap()

    # Warm up 1 tiny call
    chat_stream([{"role": "user", "content": "Say ok."}], max_tokens=8)

    hashes, vis_ok = run_exactness()
    c1 = run_concurrent_short(1, salt)
    c4 = run_concurrent_short(4, salt)
    c8 = run_concurrent_short(8, salt)
    pf8 = run_prefill(7900, f"{salt}_8k")     # ~8K tokens
    pf32 = run_prefill(31500, f"{salt}_32k")  # ~32K tokens
    agent4 = run_agent_c4(salt)
    mix4 = run_mixed_c4(salt)

    r_after = roce_snap()
    bad_deltas = {k: r_after[k] - r_before[k] for k in r_before if any(x in k for x in ("discard", "out_of_sequence", "packet_seq_err")) and (r_after[k] - r_before[k]) != 0}
    mem_kb = int([l.split()[1] for l in open("/proc/meminfo") if l.startswith("MemAvailable:")][0])

    out = {
        "label": args.label,
        "hashes": hashes,
        "vis_ok": vis_ok,
        "c1": c1, "c4": c4, "c8": c8,
        "pf8": pf8, "pf32": pf32,
        "agent4": agent4, "mix4": mix4,
        "bad_roce_deltas": bad_deltas,
        "mem_avail_gib": round(mem_kb / 1048576, 2),
    }
    print(json.dumps(out, indent=2))
    with open(f"./{args.label}.json", "w") as f:
        json.dump(out, f, indent=2)

if __name__ == "__main__":
    main()
