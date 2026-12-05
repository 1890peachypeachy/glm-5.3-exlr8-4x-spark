# Lossless Concurrency Hill-Climb on 4x DGX Spark (`gr8 v1.8.0` + `v1.8.0-tc-pld`)

This fork builds on [`bertholomus/glm-5.3-exlr8-4x-spark`](https://github.com/bertholomus/glm-5.3-exlr8-4x-spark) (`v3.4`), [`kindlingai/gr8`](https://github.com/kindlingai/gr8) (`v1.8.0`), and [`incoai/GLM-5.3-DFlash2`](https://huggingface.co/incoai/GLM-5.3-DFlash2) to optimize **strictly lossless (FP8 KV only)** multi-agent concurrency and prefill throughput on a 4-node 200GbE DGX Spark TP=4 cluster.

## Credits & Attribution

- **Upstream 4x DGX Spark Recipe:** [`bertholomus/glm-5.3-exlr8-4x-spark`](https://github.com/bertholomus/glm-5.3-exlr8-4x-spark) (MIT) — cluster orchestration, `CONC` memory-floor sweeps, `spark-attic` integration, and methodology.
- **Inference Engine & Quantization:** [`kindlingai/gr8`](https://github.com/kindlingai/gr8) (MIT), [`kindlingai/glm-5.3-exlr8-k2-k3-k4`](https://huggingface.co/kindlingai/glm-5.3-exlr8-k2-k3-k4), and `glm-5.3-vision-beta` by KindlingAI.
- **DFlash2 Speculative Drafter:** [`incoai/GLM-5.3-DFlash2`](https://huggingface.co/incoai/GLM-5.3-DFlash2) by IncoAI (**CC BY-NC-ND 4.0** — weights are **not** redistributed; each node downloads and converts its own rank slice).
- **SSD KV Store:** Chuck (`@ck2084`, `@chuck-ads` / `@adapt-ai-systems`, KindlingAI) (`gr8` `#484/#498/#500/#501`).

## Key Additions in This Fork

1. **Engine Fork ([`1890peachypeachy/gr8` `v1.8.0-tc-pld`](https://github.com/1890peachypeachy/gr8/tree/v1.8.0-tc-pld)):**
   - `GR8_FABRIC_TC`: sets RoCEv2 QP `traffic_class` (e.g. `106` for DSCP-mapped PFC/ECN lossless RoCE) in `engine/comms/fabric.cpp`.
   - **In-Context Prompt-Lookup Drafting (PLD, `n >= 4`)** in `engine/scheduler-rs/src/planner.rs`: zero-allocation deterministic suffix matching over each session's last 32K tokens with online per-session acceptance calibration (`pld_ok`/`pld_tot`) across both shared `S2_SHARED_WATERFILL` rounds (up to `K=7`) and solo `ngram_pick`.
   - **PLD-Gated Piecewise Waterfill (`kwaterfill_pld`):** preserves stock `44 + 7*m` pricing on non-PLD rounds while unlocking `K=6..7` chains when active `pld_n >= 4` matches are present (`41 + 4.9*m` for `m <= 8`, `80.2 + 1.9*(m - 8)` for `m > 8`).
2. **Cluster Tuning (`.env.optimized.example`, 100% FP8 KV):**
   - `MTP=3`, `SHARE_LIMIT=32768` (keeps `<= 32K` multi-agent sessions on fast replicated attention instead of RoCE CP collectives), `QP_EARLY=2`, `PF_ISGRT_RG=32`, `PF_SELX_CTX=32769`, `ATTN_CTX3=4`, `ATTN_SEL2=32`, `NGRAM=ngram.tab`, `GR8_DTR_PF_COPY=1`, `GR8_K1_TLBW=64`, `GR8_L2PF_GBPS=240`, `GR8_DFL_HEAD2=1`, `GR8_K1_SPLIT=4-32:/4`, `GR8_L2PF_WAVE=16`, `GR8_L2PF_US=50,50,150,50`.
   - `conc_lookup.sh` updated so custom `*v1.8.0*` / `*dispram*` builds retain native `DISPRAM=1`.

## Measured Results (4x DGX Spark, 200GbE Switch, Strictly Lossless FP8 KV)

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

All final checks passed with **+0 RoCE discards/sequence errors**, **red/blue vision PNG check OK**, **96,932-token CP needle recall OK**, and **6.77–7.17 GiB `MemAvailable`** across all 4 nodes.

## Reproducing Engine & `ngram.tab`

```bash
# 1. Build TP=4 engine from fork branch v1.8.0-tc-pld
git clone -b v1.8.0-tc-pld https://github.com/1890peachypeachy/gr8.git
cd gr8 && docker build --target engine --build-arg GR8_WIDTHS=4 -t gr8:v1.8.0-tc-pld-engine .
# Or layer g6m4 onto your existing v1.8.0 / attic base image, then use .env.optimized.example

# 2. Generate calibrated ngram.tab (4,022 entries) against a running server and sync to all 4 boxes
python3 tools/ngram/capture.py --url http://127.0.0.1:8100 --prompts tools/ngram/data/prompts.json --out traces.jsonl --max-tokens 512 --top 8 --effort low
python3 tools/ngram/capture.py --url http://127.0.0.1:8100 --prompts tools/ngram/data/prompts_tool2.json --out traces.jsonl --max-tokens 512 --top 8 --effort low
python3 tools/ngram/ngram.py export traces.jsonl --out ngram.tab

# 3. Run benchmarks
python3 benchmarks/bench_gr8.py --label my_run --url http://127.0.0.1:8100/v1/chat/completions
python3 benchmarks/bench_agentic.py --label my_agentic --url http://127.0.0.1:8100/v1/chat/completions
```
