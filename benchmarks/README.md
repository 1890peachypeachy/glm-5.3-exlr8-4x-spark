# Lossless Hill-Climb & Optional DSpine2 Drafter on 4x DGX Spark (`gr8 v1.8.0-dspine2`)

This fork builds on [`bertholomus/glm-5.3-exlr8-4x-spark`](https://github.com/bertholomus/glm-5.3-exlr8-4x-spark) (`v3.4`), [`kindlingai/gr8`](https://github.com/kindlingai/gr8) (`v1.8.0`), [`incoai/GLM-5.3-DFlash2`](https://huggingface.co/incoai/GLM-5.3-DFlash2), and **DSpine2** (Tencent YouTu Lab / 0xSero) to optimize **strictly lossless (FP8 KV only, exact target verification)** C1–C8 decode, multi-agent concurrency, and prefill throughput on a 4-node 200GbE DGX Spark TP=4 cluster.

## Credits & Attribution

- **DSpine / DSpine2 Architecture:** **Tencent YouTu Lab** — original DSpine / DSpine2 parallel speculative drafting with inter-layer `AdjacentInjection` and `refine()` conditioning (*"Draft in Parallel, Condition Through Depth"*).
- **DSpine2 Port, Trainer & GLM-5.3 DSpine Drafters:** **0xSero** — [`0xSero/dspine-trainer`](https://github.com/0xSero/dspine-trainer), [`0xSero/GLM-5.3-Flash-DSpine`](https://huggingface.co/0xSero/GLM-5.3-Flash-DSpine), and `GLM-5.3-DSpine2` (Step 1,100 checkpoint used in our measurements below).
- **DFlash2 Speculative Drafter:** **Inco AI** — [`incoai/GLM-5.3-DFlash2`](https://huggingface.co/incoai/GLM-5.3-DFlash2) (**CC BY-NC-ND 4.0** — base initialization for DSpine2; weights are **not** redistributed; each node downloads and converts its own rank slice).
- **Inference Engine & Quantization:** **KindlingAI** — [`kindlingai/gr8`](https://github.com/kindlingai/gr8) (MIT), [`kindlingai/glm-5.3-exlr8-k2-k3-k4`](https://huggingface.co/kindlingai/glm-5.3-exlr8-k2-k3-k4), and `glm-5.3-vision-beta` (Steve `@coffeedev`, Matt Mastracci `@mmastrac`, Chuck `@ck2084`, Albert Lee).
- **SSD KV Store:** Chuck (`@ck2084`, `@chuck-ads` / `@adapt-ai-systems`, KindlingAI) (`gr8` `#484/#498/#500/#501`).
- **Upstream 4x DGX Spark Recipe:** [`bertholomus/glm-5.3-exlr8-4x-spark`](https://github.com/bertholomus/glm-5.3-exlr8-4x-spark) (MIT) — cluster orchestration, `CONC` memory-floor sweeps, `spark-attic` integration, and methodology.

---

## Option A: DSpine2 + Lossless C1–C8 & Prefill Tuning (`v1.8.0-dspine2`)

### What's New in [`1890peachypeachy/gr8` `v1.8.0-dspine2`](https://github.com/1890peachypeachy/gr8/tree/v1.8.0-dspine2)
Built cleanly on top of `v1.8.0-tc-pld` (`+411 / -11` lines across 3 files):
1. **Native CUDA DSpine2 `AdjacentInjection` + `refine()` TG (`engine/runtime/dflash.cuh`, `engine/runtime/g6m4.cu`):**
   - Coalesced `uint4` CUDA kernels implementing all 6 `AdjacentInjection` layers (`readouts`, `writes`, `predecessor_gate`, `receiver_gate`, `message`, `bias`, `transfer_codes`).
   - `~30 µs` fused top-16 `k_dsp_refine_walk` head walk using precomputed `TG = lm_head.bf16 @ (norm.weight * injection.writes.5.weight)` (`[154880, 512]` BF16, `158.6 MB`).
   - Auto-loads `dspine2.bin` (`DSPINE2` or `DSPINE3`, `592.2 MB`) from the same directory as `dflash.r<R>.pack`. If `dspine2.bin` is absent, `g6m4` falls back cleanly to standard `DFlash2` with zero config changes.
2. **Unconditional GB10 Verify Cost Curve (`engine/scheduler-rs/src/planner.rs`):**
   - Applies the measured saturated GB10 piecewise-linear verify curve (`41.0 + 4.9*m` for `m <= 8`, `80.2 + 1.9*(m - 8)` for `m > 8`) unconditionally for GLM-5.3 across C2–C8 shared waterfill batches.
3. **100% Lossless Runtime Knobs ([`.env.dspine2.example`](../.env.dspine2.example)):**
   - Added to `EXTRA_ENV`: `GR8_DFL_BODY_I4=1`, `GR8_DFL_VERIFY_CAP=0.05`, `GR8_ATTN_POSIDX=1`, `GR8_ATTN_CTX3_SP=128`, `GR8_MTP_L2PF_US=100`, `GR8_PF_QP_WIRE_E=4`, `GR8_PF_TILE=128` (keeping `GR8_L2PF_GBPS=240`, `GR8_FABRIC_TC=106`, `MTP=3`).
   - **Screened & rejected:** `MTP=4` (unsupported with `--dflash-manifest`; max 3), `GR8_L2PF_GBPS=260` (over-paces DRAM, regressed C1), `GR8_S2_TAIL_FIRST=1` (added C2 stream-1 TTFT jitter), `GR8_DFL_VERIFY_CAP=0.15` (over-trimmed DSpine2 draft chains on Prose & Code).

### Measured Results: `gr8:v1.8.0-dspine2` (`GLM-5.3-DSpine2` Step 1,100) vs `gr8 v1.8.0` DFlash2
All measurements on 4× DGX Spark (TP=4, 200GbE switch, `bit280`, FP8 KV only, exact target verification, 0 RoCE drops):

| Workload | DFlash2 `v1.8.0` | DSpine2 v1 (no `refine()`) | **DSpine2 v2 (`refine()` + GB10 + Tuned)** | Gain |
|---|---:|---:|---:|---:|
| **C1 Coding (AVL tree, 256 tok)** | `84.46 tok/s` (`6.27`/rd) | `89.37 tok/s` | **`95.43 tok/s`** (`82.78` E2E, `6.55`/rd) | **+13.0%** vs DFlash2 |
| **C1 Coding (LRU cache, 256 tok)** | — | `79.64 tok/s` | **`91.70 tok/s`** | **+15.1%** from `refine()` |
| **C1 Math + Code (256 tok)** | — | — | **`99.76 tok/s`** (burst **`293.25 tok/s`**) | — |
| **C1 Structured JSON (256 tok)** | — | — | **`88.46 tok/s`** | — |
| **C1 Prose (256 tok)** | — | — | **`41.32–43.94 tok/s`** | Kept long drafts (`VERIFY_CAP=0.05`) |
| **C2 Concurrent (`2 × 256 tok`)** | `97.89` dec / `80.67` E2E | — | **`102.09` dec / `83.68` E2E** | **+4.3%** vs DFlash2 |
| **C4 Concurrent (`4 × 256 tok`)** | — | `108.13` E2E | **`114.10` E2E** (`28.52`/stream) | **+5.5%** vs v1 |
| **C8 Concurrent (`8 × 256 tok`)** | — | `151.04` E2E | **`154.25` E2E** (`19.28`/stream, `338.75` sum dec) | **+2.1%** vs v1 |
| **PP 6.3K (`pt=6267`, cold)** | `1450.9 tok/s` (`4.32s`) | — | **`1706.9 tok/s`** (`3.67s` TTFT) | **+17.6%** vs DFlash2 |
| **PP 14K (`pt=14050`, cold)** | `1736.4 tok/s` (`8.09s`) | — | **`1850.8 tok/s`** (`7.59s` TTFT) | **+6.6%** vs DFlash2 |

### Setup & Toggle (DSpine2 ↔ DFlash2)
```bash
# 1. Build TP=4 engine from fork branch v1.8.0-dspine2
git clone -b v1.8.0-dspine2 https://github.com/1890peachypeachy/gr8.git
cd gr8 && docker build --target engine --build-arg GR8_WIDTHS=4 -t gr8:v1.8.0-dspine2 .
# (Or copy the built g6m4 binary into your existing v1.8.0 / attic base image as gr8:v1.8.0-dspine2)

# 2. Pack GLM-5.3-DSpine2 (backs up existing DFlash2 tp4/ to tp4.dflash2.bak automatically)
./scripts/pack_dspine2.sh \
  --dspine-dir /path/to/GLM-5.3-DSpine2 \
  --gr8-cache  /var/tmp/gr8/cache \
  --image      gr8:v1.8.0-dspine2

# 3. Sync the resulting tp4/ directory (dflash.r{0..3}.{pack,manifest.json}, dspine2.bin, rank{0..3}.COMPLETE)
#    to the other 3 Sparks, copy .env.dspine2.example -> .env (fill in PEERS/IPS/IPS2), and restart ./glm53.

# To revert to standard DFlash2 at any time:
./scripts/pack_dspine2.sh --restore --gr8-cache /var/tmp/gr8/cache
```

---

## Option B: DFlash2 Lossless Concurrency Hill-Climb (`v1.8.0-tc-pld`)

1. **Engine Fork ([`1890peachypeachy/gr8` `v1.8.0-tc-pld`](https://github.com/1890peachypeachy/gr8/tree/v1.8.0-tc-pld)):**
   - `GR8_FABRIC_TC`: sets RoCEv2 QP `traffic_class` (`106` for DSCP-mapped PFC/ECN lossless RoCE) in `engine/comms/fabric.cpp`.
   - **In-Context Prompt-Lookup Drafting (PLD, `n >= 4`)** in `engine/scheduler-rs/src/planner.rs`: zero-allocation deterministic suffix matching over each session's last 32K tokens with online per-session acceptance calibration (`pld_ok`/`pld_tot`).
   - **PLD-Gated Piecewise Waterfill (`kwaterfill_pld`):** preserves stock `44 + 7*m` pricing on non-PLD rounds while unlocking `K=6..7` chains when active `pld_n >= 4` matches are present.
2. **Cluster Tuning ([`.env.optimized.example`](../.env.optimized.example), 100% FP8 KV):**
   - `MTP=3`, `SHARE_LIMIT=32768`, `QP_EARLY=2`, `PF_ISGRT_RG=32`, `PF_SELX_CTX=32769`, `ATTN_CTX3=4`, `ATTN_SEL2=32`, `NGRAM=ngram.tab`, `GR8_DTR_PF_COPY=1`, `GR8_K1_TLBW=64`, `GR8_L2PF_GBPS=240`, `GR8_DFL_HEAD2=1`, `GR8_K1_SPLIT=4-32:/4`, `GR8_L2PF_WAVE=16`, `GR8_L2PF_US=50,50,150,50`.
   - `conc_lookup.sh` updated so custom `*v1.8.0*` / `*dispram*` builds retain native `DISPRAM=1`.

### Measured Results (`v1.8.0-tc-pld`, DFlash2, Strictly Lossless FP8 KV)

Full progression log: [`results.md`](results.md).

| Workload | Stock v1.8.0 Baseline (`B0`) | Phase 2A (`w2a_k1_l2`) | Final (`w2e_pld_auto` / PLD+NGRAM) | Change |
|---|---:|---:|---:|---:|
| **C4 Realistic Agentic (`code_edit` / `tool_json` / `rag_doc` / `multi_turn`)** | — | `151.48 tok/s` | **`171.75 tok/s`** (`code_edit: 63.08`) | **+13.4%** vs Phase 2A (**+40.3%** `code_edit`) |
| **`agent4` T2 (`4 x 31.2K` warm C4 decode)** | `56.83 tok/s` (`14.05`/s) | `87.36 tok/s` (`21.08`/s) | **`87.44 tok/s`** (`21.88`/s) | **+53.9% agg** vs `B0` |
| **`agent4` T1 (`4 x 30.8K` cold TTFT)** | `74.47s` | `65.51s` | **`66.35s`** | **-10.9%** vs `B0` |
| **`mix4` (`3 x 16.5K` decode + `24.8K` cold prefill)** | `26.84 tok/s` / `51.00s` | `35.95 tok/s` / `48.49s` | **`34.96 tok/s` (`12.62`/s)** / **`47.65s`** | **+30.3% dec**, **-6.6% pf TTFT** vs `B0` |
| **`pf8` (`~8.2K` cold prefill)** | `1080.3 tok/s` (`7.59s`) | `1597.7 tok/s` (`5.14s`) | **`1609.9 tok/s`** (`5.10s`) | **+49.0%** vs `B0` |
| **`pf32` (`~32.5K` cold prefill)** | `1338.1 tok/s` (`24.32s`) | `1870.4 tok/s` (`17.40s`) | **`1851.3 tok/s`** (`17.58s`) | **+38.4%** vs `B0` |
| **Short `C1` / `C4` / `C8`** | `41.27 / 111.28 / 168.49` | `44.95 / 119.44 / 173.76` | `41.88 / 110.09 / 166.47` (`21.20` med) | Check `.env.optimized.example` notes |

### Reproducing `ngram.tab` & Running Benchmarks

```bash
# 1. Generate calibrated ngram.tab (4,022 entries) against a running server and sync to all 4 boxes
python3 tools/ngram/capture.py --url http://127.0.0.1:8100 --prompts tools/ngram/data/prompts.json --out traces.jsonl --max-tokens 512 --top 8 --effort low
python3 tools/ngram/capture.py --url http://127.0.0.1:8100 --prompts tools/ngram/data/prompts_tool2.json --out traces.jsonl --max-tokens 512 --top 8 --effort low
python3 tools/ngram/ngram.py export traces.jsonl --out ngram.tab

# 2. Run benchmarks
python3 benchmarks/bench_gr8.py --label my_run --url http://127.0.0.1:8100/v1/chat/completions
python3 benchmarks/bench_agentic.py --label my_agentic --url http://127.0.0.1:8100/v1/chat/completions
```
