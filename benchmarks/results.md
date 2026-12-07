# glm53-gr8 Lossless Hill-Climbing Log (gr8 v1.8.0 + DISPRAM + TC=106, FP8 KV only)

Baseline hashes: `["2452984f72ef", "ebe244c8264d", "1771334978a7", "17a7853c51ca"]`

| Label | Config | C1 (t/s) | C4 agg (per) | C8 agg (per) | PF8 (t/s / TTFT) | PF32 (t/s / TTFT) | Agent4 T1 (cached / TTFT / agg) | Agent4 T2 (TTFT / agg) | Mix4 (dec_per / dec3_agg / pf_ttft) | MemAvail (GiB) | Exact & Vision | RoCE Drops | Keep? |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| baseline_v180 (B0) | stock .env (MTP=2, SHARE_LIMIT=16384) | 41.27 | 111.28 (27.36) | 168.49 (20.84) | 1080.3 / 7.59s | 1338.1 / 24.32s | 0 / 74.47s / 52.18 | 3.13s / 56.83 | 9.56 / 26.84 / 51.00s | 10.99 | exact 4/4, vis=True | 0 | BASELINE |
| w1a_mtp3 | MTP=3 | 44.64 | 113.55 (29.10) | 169.03 (21.00) | 1655.5 / 4.96s | 1814.9 / 17.93s | 0 / 67.94s / 36.01 | 3.17s / 56.37 | 10.01 / 27.38 / 49.38s | 9.21 | exact 1/4, vis=True | 0 | PENDING |
| w1a_wf_tune | MTP=3 WF_MARGIN=0 DFL_HEAD2=1 | 45.51 | 107.39 (26.51) | 166.74 (20.84) | 1640.5 / 5.00s | 1878.3 / 17.33s | 0 / 68.31s / 35.67 | 3.27s / 57.35 | 10.15 / 28.04 / 51.12s | 9.18 | exact 1/4, vis=True | 0 | DROP (c4 -5.4%) |
| w1b_share32k | MTP=3 SHARE_LIMIT=32768 KV_SHARE_PAGES=1 TAIL_FIRST=1 | 42.81 | 110.24 (27.55) | 161.50 (19.96) | 1641.2 / 4.99s | 1871.8 / 17.37s | 9 / 65.03s / 50.18 | 2.54s / 84.79 | 10.20 / 31.53 / 48.83s | 8.61 | exact 1/4, vis=True | 0 | KEEP/CHECK |
| w1b_share32k_only | MTP=3 SHARE_LIMIT=32768 | 43.34 | 110.67 (27.03) | 165.79 (21.19) | 1628.7 / 5.04s | 1861.6 / 17.48s | 0 / 67.18s / 48.68 | 3.00s / 85.59 | 12.39 / 35.29 / 49.36s | 8.58 | exact 1/4, vis=True | 0 | KEEP (W1B winner) |
| w1c_prefill | W1B + QP_EARLY=2 ISGRT_RG=32 SELX=32769 DTR_PF_COPY=1 | 40.79 | 113.88 (28.28) | 168.34 (21.09) | 1666.5 / 4.92s | 1872.1 / 17.38s | 0 / 65.91s / 48.74 | 3.05s / 87.20 | 12.23 / 33.81 / 48.35s | 6.74 | exact 1/4, vis=True | 0 | KEEP (W1C1) |
| w1c_mix | W1C1 + PF_TILE=128 DECODE_PF=2048 ROUNDS=4 | 44.39 | 109.16 (27.33) | 161.95 (20.09) | 1641.9 / 5.00s | 1876.4 / 17.34s | 0 / 73.30s / 58.63 | 3.24s / 85.77 | 10.79 / 31.35 / 57.27s | 6.34 | exact 1/4, vis=True | 0 | DROP (mix4 -7%) |
| w1d_dec_mem | W1C1 + CTX3=4 SEL2=32 K1_TLBW=64 L2PF=240 DFL_HEAD2=1 | 46.88 | 114.80 (28.38) | 174.50 (21.98) | 1644.3 / 4.99s | 1873.7 / 17.37s | 0 / 66.38s / 52.21 | 3.06s / 87.92 | 12.94 / 36.12 / 48.65s | 6.75 | exact 1/4, vis=True | 0 | KEEP (W1D1 BEST) |
| w1d_p11 | W1D1 + ATTN_P11=1 | 46.28 | 108.64 (26.50) | 158.89 (19.73) | 1669.3 / 4.91s | 1874.6 / 17.36s | 0 / 66.31s / 45.09 | 3.07s / 79.02 | 12.96 / 36.12 / 48.63s | 6.72 | exact 1/4, vis=True | 0 | DROP (c8 -8.9%, a4t2 -10%) |
| w2a_pf_tune | P1 + QP_ROLL=4 PF_TR_BM=8 BLAS_ROWS=2048 | 45.22 | 111.39 (28.81) | 170.75 (21.13) | 1563.5 / 5.25s | 1765.1 / 18.44s | 0 / 68.49s / 50.07 | 3.07s / 85.81 | 12.29 / 36.46 / 49.73s | 6.55 | exact 1/4, vis=True | 0 | DROP (pf32 -5.8%) |
| w2a_k1_l2 | P1 + K1_SPLIT=4-32:/4 L2PF_WAVE=16 US=50,50,150,50 | 44.95 | 119.44 (30.30) | 173.76 (21.51) | 1597.7 / 5.14s | 1870.4 / 17.40s | 0 / 65.51s / 49.84 | 3.10s / 87.36 | 12.62 / 35.95 / 48.49s | 6.80 | exact 1/4, vis=True | 0 | KEEP (W2A BEST) |
| w2b_ngram | W2A + NGRAM=ngram.tab | 42.82 | 113.80 (28.08) | 172.27 (21.70) | 1690.8 / 4.85s | 1871.3 / 17.39s | 0 / 64.90s / 50.49 | 3.13s / 95.03 | 12.48 / 35.44 / 47.40s | 6.76 | exact 1/4, vis=True | 0 | CHECK |
| w2c_pld_wf | W2B + g6m4-opt (PLD + flat_moe) | 41.99 | 110.32 (27.63) | 169.42 (21.51) | 1651.1 / 4.97s | 1875.8 / 17.35s | 0 / 65.24s / 49.72 | 3.02s / 83.64 | 13.26 / 37.62 / 47.76s | 6.53 | exact 1/4, vis=True | 0 | CHECK |
| w2d_pld4 | W2B + g6m4-opt (PLD n>=4 + stock WF) | 47.38 | 111.52 (27.45) | 167.07 (20.93) | 1658.5 / 4.95s | 1871.7 / 17.39s | 0 / 66.22s / 49.34 | 3.05s / 85.86 | 13.25 / 36.06 / 48.64s | 6.47 | exact 1/4, vis=True | 0 | CHECK |
| w2e_pld_auto | W2B + g6m4-opt (PLD n>=4 gated WF) | 41.88 | 110.09 (27.29) | 166.47 (21.20) | 1609.9 / 5.10s | 1851.3 / 17.58s | 0 / 66.35s / 50.04 | 3.14s / 87.44 | 12.62 / 34.96 / 47.65s | 6.80 | exact 1/4, vis=True | 0 | WIN |

---

## Phase 3: DSpine2 Drafter + Lossless C1–C8 & Prefill Hill-Climb (`gr8:v1.8.0-dspine2`, 2026-12-06)

Credits: **Tencent YouTu Lab** (DSpine / DSpine2 architecture) and **0xSero** (`0xSero/dspine-trainer`, `GLM-5.3-DSpine2` Step 1,100 checkpoint).

| Label | Config | C1 Code AVL (t/s) | C1 Code LRU (t/s) | C1 Math+Code / JSON / Prose (t/s) | C2 agg dec / E2E | C4 agg E2E (per) | C8 agg E2E (per) | PP 6.3K (t/s / TTFT) | PP 14K (t/s / TTFT) | Keep? |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `dflash2_v180` | `v1.8.0-tc-pld` + DFlash2 | 84.46 (6.27/rd) | — | — | 97.89 / 80.67 | — | — | 1450.9 / 4.32s | 1736.4 / 8.09s | BASELINE |
| `dspine2_v1` | DSpine2 6L `AdjacentInjection` (no `refine()`) + lossless knobs | 89.37 | 79.64 | — | — | 108.13 (27.03) | 151.04 (18.88) | — | — | INTERMEDIATE |
| **`dspine2_v2_final`** | **DSpine2 6L + `refine()` TG + GB10 verify curve + `VERIFY_CAP=0.05` + `PF_QP_WIRE_E=4` + `PF_TILE=128`** | **95.43** (82.78 E2E, 6.55/rd) | **91.70** | **99.76** (burst **293.25**) / **88.46** / **41.32–43.94** | **102.09 / 83.68** | **114.10 (28.52)** | **154.25 (19.28)** | **1706.9 / 3.67s** | **1850.8 / 7.59s** | **SUPERSEDED** |
| **`dspine2_v3_hashpld_48k`** | **+ O(1) 128K+ hash-indexed PLD + 8-slot KV rings + DSel 4% recovery + `SHARE_LIMIT=49152` (`PF_SELX_CTX=49153`)** | **94.04** (84.11 E2E) | — | **C1 43K (`pt=42,993`): 66.83 dec / 1848.9 PP** | **94.39 / 80.39** (`C2 16K`: **58.06 dec**) | **139.30 (34.83, 164.03 sum dec)** | **189.11 (23.64, 247.66 sum dec)** | **1744.4** (`pt=9599`) | **1848.9** (`pt=42993`, `23.25s`) | **SUPERSEDED** |
| **`dspine2_v4_e4m3_idx`** | **+ PR #709 `GR8_DEC_IDX_E4M3=1` + PR #702 SSE keepalives + PR #649 `tool_choice` stop + 72.8K agent `ngram.tab`** | **95.25** (84.73 E2E) | — | **C1 88K (`pt=87,851`): 56.93 dec / 1783.6 PP** (`43K`: 57.91 dec / 1854.5 PP) | — | **131.09** (163.87 sum dec) | **191.36 (23.92, 243.22 sum dec)** | — | **1854.5** (`43K`) / **1783.6** (`88K`, `49.26s`) | **WIN (LIVE)** |

