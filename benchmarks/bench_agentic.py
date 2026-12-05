#!/usr/bin/env python3
import argparse, concurrent.futures, hashlib, json, statistics, sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bench_gr8

CODE_MODULE = """import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger("spark_gateway")

@dataclass
class EndpointHealth:
    host: str
    port: int
    healthy: bool = True
    consecutive_failures: int = 0
    last_latency_ms: float = 0.0
    active_requests: int = 0
    tags: Dict[str, str] = field(default_factory=dict)

class UpstreamPool:
    def __init__(self, endpoints: List[EndpointHealth], max_failures: int = 3):
        self.endpoints = list(endpoints)
        self.max_failures = max_failures
        self._lock = asyncio.Lock()

    async def acquire(self, model_tag: Optional[str] = None) -> EndpointHealth:
        async with self._lock:
            candidates = [
                ep for ep in self.endpoints
                if ep.healthy and (model_tag is None or ep.tags.get("model") == model_tag)
            ]
            if not candidates:
                raise RuntimeError(f"No healthy upstream for model_tag={model_tag}")
            chosen = min(candidates, key=lambda ep: (ep.active_requests, ep.last_latency_ms))
            chosen.active_requests += 1
            return chosen

    async def release(self, ep: EndpointHealth, latency_ms: float, ok: bool) -> None:
        async with self._lock:
            ep.active_requests = max(0, ep.active_requests - 1)
            ep.last_latency_ms = latency_ms
            if ok:
                ep.consecutive_failures = 0
                ep.healthy = True
            else:
                ep.consecutive_failures += 1
                if ep.consecutive_failures >= self.max_failures:
                    ep.healthy = False
                    logger.warning("Marking %s:%s unhealthy after %d failures", ep.host, ep.port, ep.consecutive_failures)

    async def health_sweep(self, probe_fn) -> Dict[str, Any]:
        results = {}
        for ep in self.endpoints:
            t0 = time.monotonic()
            ok = await probe_fn(ep.host, ep.port)
            dt = (time.monotonic() - t0) * 1000.0
            async with self._lock:
                if ok:
                    ep.healthy = True
                    ep.consecutive_failures = 0
                    ep.last_latency_ms = dt
                results[f"{ep.host}:{ep.port}"] = {"ok": ok, "latency_ms": round(dt, 2)}
        return results
"""

DOC_SPEC = """# Architecture Spec: 4-Node DGX Spark RoCEv2 & S2 Speculative Batching

## 1. Fabric & Rail Isolation (GR8_FABRIC_TC, Rail-0 / Rail-1)
- Nodes node1 (10.0.0.1 / 10.0.1.1), node2 (10.0.0.2 / 10.0.1.2), node3 (10.0.0.3 / 10.0.1.3), node4 (10.0.0.4 / 10.0.1.4) connect over dual 200GbE ConnectX-7 NICs (`enp1s0f1np1` and `enP2p1s0f1np1`).
- Traffic class `GR8_FABRIC_TC=106` maps RoCEv2 QPs onto lossless PFC priority 3 queue with ECN marking, keeping `rx_prio0_buf_discard`, `rx_prio3_buf_discard`, `out_of_sequence`, and `packet_seq_err` strictly at zero.
- Context-parallel KV replication cutoff `SHARE_LIMIT=32768` keeps contexts up to 32,768 tokens replicated across ranks (avoiding remote CP attention collectives `GR8_CP_ONECHAIN=1`), while contexts past 32,768 tokens distribute KV pages across the 4 ranks.

## 2. S2 Speculative Waterfill Scheduler & KV Cache Layout
- `MTP=3` paired with `S2_SHARED_WATERFILL=1` runs shared multi-session verify steps over up to `M=32` batch rows.
- Each active session slot tracks cumulative survival probability `reach[q]` under `kwaterfill()` and compares `expected[m] / (main0 + main_row * m + draft_chain_ms)` against `S2_SHARED_WF_MARGIN`.
- Decode attention uses `GR8_ATTN_CTX3=4` (32 pairs per batch over 512 dims), `GR8_ATTN_SEL2=32` (rank-by-count index selector), `GR8_K1_TLBW=64`, `GR8_K1_SPLIT=4-32:/4`, and `GR8_L2PF_GBPS=240` (`GR8_L2PF_WAVE=16`).
- Prefill uses `GR8_PF_OWN=4` (pair-owner QO), `GR8_PF_QP_EARLY=2`, `GR8_PF_ISGRT_RG=32`, `GR8_PF_SELX_CTX=32769`, and `GR8_DTR_PF_COPY=1`.
- KV storage uses `KV_STORE=ssd:/var/lib/gr8/home/kv,size=100G,persist=on,keep=all` with `KV_FORMAT=fp8` (`656` bytes/row) and zero lossy quantization.
"""

TASKS = [
    (
        "code_edit",
        [{"role": "user", "content": (
            "Refactor the Python module below in place to add (1) a `circuit_open_until: float = 0.0` field on `EndpointHealth` with automatic 30s half-open recovery in `acquire()`, and (2) an exponential moving average latency update `0.7 * old + 0.3 * new` in `release()`. Preserve all existing class names, docstrings, logging format, and unchanged lines verbatim:\n\n```python\n"
            + CODE_MODULE + "\n```"
        )}]
    ),
    (
        "tool_json",
        [
            {"role": "system", "content": (
                "You are an SRE automation agent. Available tools:\n"
                "- `check_roce_counters(nodes: list[str], rail: int)`\n"
                "- `restart_lane(lane: str, port: int, extra_env: dict[str, str])`\n"
                "- `run_health_probe(url: str, timeout_s: int)`\n"
                "Respond with strict JSON matching schema: "
                "{\"summary\": str, \"findings\": [{\"node\": str, \"status\": str, \"metric\": str}], "
                "\"tool_calls\": [{\"name\": str, \"arguments\": dict}]}"
            )},
            {"role": "user", "content": (
                "Tool output from `check_roce_counters([10.0.0.1,10.0.0.2,10.0.0.3,10.0.0.4], rail=1)`:\n"
                "```json\n"
                "{\"10.0.0.1\": {\"rx_prio3_buf_discard\": 0, \"out_of_sequence\": 0, \"mem_avail_gib\": 7.70}, "
                "\"10.0.0.2\": {\"rx_prio3_buf_discard\": 0, \"out_of_sequence\": 0, \"mem_avail_gib\": 7.30}, "
                "\"10.0.0.3\": {\"rx_prio3_buf_discard\": 0, \"out_of_sequence\": 0, \"mem_avail_gib\": 7.50}, "
                "\"10.0.0.4\": {\"rx_prio3_buf_discard\": 0, \"out_of_sequence\": 0, \"mem_avail_gib\": 7.53}}\n"
                "```\n"
                "Tool output from `run_health_probe(http://127.0.0.1:8100/health, 5)`: `{\"ready\": true}`.\n"
                "Synthesize the verification report and schedule follow-up `restart_lane` calls for `glm53-gr8` on port `8100` preserving `GR8_FABRIC_TC=106` and `GR8_DTR_PF_COPY=1`."
            )}
        ]
    ),
    (
        "rag_doc",
        [{"role": "user", "content": (
            "Summarize the exact configuration architecture below as a structured Markdown runbook. Cite exact variable names (`GR8_FABRIC_TC`, `SHARE_LIMIT`, `GR8_CP_ONECHAIN`, `GR8_ATTN_CTX3`, `GR8_K1_SPLIT`, `GR8_DTR_PF_COPY`, `KV_STORE`, `KV_FORMAT`), NIC names, node IPs, and invariants:\n\n"
            + DOC_SPEC
        )}]
    ),
    (
        "multi_turn",
        [
            {"role": "user", "content": "Outline a zero-downtime deployment script on `node3` to validate `.env` across `10.0.0.1`, `10.0.0.2`, `10.0.0.4`, verify `http://127.0.0.1:8100/health` returns `\"ready\":true`, and assert zero RoCE `rx_prio3_buf_discard` deltas."},
            {"role": "assistant", "content": (
                "Plan:\n"
                "1. Sync `.env` via `scp` to `10.0.0.1`, `10.0.0.2`, `10.0.0.4`.\n"
                "2. Run `docker compose -f compose.yaml -f compose.attic.yaml -f compose.override.yaml up -d` on workers then head `node3`.\n"
                "3. Poll `http://127.0.0.1:8100/health` for `\"ready\":true` and verify `ethtool -S enp1s0f1np1` / `enP2p1s0f1np1` counters `rx_prio3_buf_discard` and `out_of_sequence` remain 0."
            )},
            {"role": "user", "content": "Emit the complete bash script `deploy_verify.sh` implementing steps 1-3 cleanly with `set -euo pipefail`, exact file paths, node IPs, and counter checks."}
        ]
    ),
]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--url", default="http://127.0.0.1:8100/v1/chat/completions")
    ap.add_argument("--model", default="GLM-5.3-Flash-EXL3")
    args = ap.parse_args()
    bench_gr8.URL = args.url
    bench_gr8.MODEL = args.model

    r_before = bench_gr8.roce_snap()
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(TASKS)) as ex:
        res = list(ex.map(lambda item: bench_gr8.chat_stream(item[1], max_tokens=320, temp=0.0), TASKS))
    r_after = bench_gr8.roce_snap()
    bad_deltas = {k: r_after[k] - r_before[k] for k in r_before if any(x in k for x in ("discard", "out_of_sequence", "packet_seq_err")) and (r_after[k] - r_before[k]) != 0}
    mem_kb = int([l.split()[1] for l in open("/proc/meminfo") if l.startswith("MemAvailable:")][0])

    per_task = {}
    hashes = []
    for (name, _), r in zip(TASKS, res):
        h = hashlib.sha256(r["text"].encode()).hexdigest()[:12]
        hashes.append(h)
        per_task[name] = {
            "ct": r["completion_tokens"],
            "pt": r["prompt_tokens"],
            "ttft": round(r["ttft"], 3),
            "dec_tps": round(r["dec_tps"], 2),
            "hash": h,
        }
    out = {
        "label": args.label,
        "agg_dec": round(sum(r["dec_tps"] for r in res), 2),
        "med_dec": round(statistics.median(r["dec_tps"] for r in res), 2),
        "ttft_med": round(statistics.median(r["ttft"] for r in res), 3),
        "total_tok": sum(r["completion_tokens"] for r in res),
        "hashes": hashes,
        "tasks": per_task,
        "bad_roce_deltas": bad_deltas,
        "mem_avail_gib": round(mem_kb / 1048576, 2),
    }
    print(json.dumps(out, indent=2))
    with open(f"./{args.label}.json", "w") as f:
        json.dump(out, f, indent=2)

if __name__ == "__main__":
    main()
