#!/usr/bin/env python3
"""Build dspine2.bin (DSPINE3) and rank{0..3}.COMPLETE stamps for gr8:v1.8.0-dspine2.

Binary layout (DSPINE3\\0, ~592.2 MB, all tensors raw BF16 little-endian):
  1. Magic: b"DSPINE3\\0" (8 bytes)
  2. injection.readouts.{0..5}.weight  [6 x 1024 x 6144]
  3. injection.writes.{0..5}.weight    [6 x 6144 x 512]
  4. injection.predecessor_gate.weight [512 x 1024]
  5. injection.receiver_gate.weight    [512 x 1024]
  6. injection.message.weight          [512 x 1024]
  7. injection.bias                    [512]
  8. transfer_codes                    [154880 x 1024]
  9. TG = lm_head.bf16 @ (norm.weight[:, None] * injection.writes.5.weight) [154880 x 512]

Credits:
  - DSpine / DSpine2 architecture: Tencent YouTu Lab
  - GLM-5.3-DSpine2 weights & trainer: 0xSero (https://github.com/0xSero/dspine-trainer)
  - gr8 engine: KindlingAI (https://github.com/kindlingai/gr8)
"""

import argparse
import json
import os
import struct
import time
import numpy as np


def open_safetensors(path: str):
    f = open(path, "rb")
    hdr_len = struct.unpack("<Q", f.read(8))[0]
    header = json.loads(f.read(hdr_len))
    data_off = 8 + hdr_len
    return f, header, data_off


def read_raw(f, header, data_off: int, name: str) -> bytes:
    if name not in header:
        raise KeyError(f"Tensor {name!r} not found in safetensors header")
    info = header[name]
    s, e = info["data_offsets"]
    f.seek(data_off + s)
    return f.read(e - s)


def bf16_bytes_to_f32(raw: bytes, shape) -> np.ndarray:
    u16 = np.frombuffer(raw, dtype=np.uint16)
    u32 = u16.astype(np.uint32) << 16
    return u32.view(np.float32).reshape(shape)


def f32_to_bf16_bytes(arr: np.ndarray) -> bytes:
    u32 = np.ascontiguousarray(arr, dtype=np.float32).view(np.uint32)
    # Round-to-nearest-even to BF16
    lsb = (u32 >> 16) & 1
    rounded = u32 + 0x7FFF + lsb
    return (rounded >> 16).astype(np.uint16).tobytes()


def build_dspine2_bin(dspine_safetensors: str, vocab_safetensors: str, out_path: str, chunk_rows: int = 8192):
    t0 = time.time()
    df, dh, doff = open_safetensors(dspine_safetensors)
    vf, vh, voff = open_safetensors(vocab_safetensors)

    ordered_keys = (
        [f"injection.readouts.{j}.weight" for j in range(6)]
        + [f"injection.writes.{j}.weight" for j in range(6)]
        + [
            "injection.predecessor_gate.weight",
            "injection.receiver_gate.weight",
            "injection.message.weight",
            "injection.bias",
            "transfer_codes",
        ]
    )

    tmp_path = out_path + ".tmp"
    with open(tmp_path, "wb") as out:
        out.write(b"DSPINE3\x00")
        for k in ordered_keys:
            raw = read_raw(df, dh, doff, k)
            out.write(raw)

        # Precompute TG = lm_head.bf16 @ (norm.weight[:, None] * injection.writes.5.weight)
        norm_w = bf16_bytes_to_f32(read_raw(df, dh, doff, "norm.weight"), (6144,))
        w5 = bf16_bytes_to_f32(read_raw(df, dh, doff, "injection.writes.5.weight"), (6144, 512))
        nw5 = np.ascontiguousarray(norm_w[:, None] * w5, dtype=np.float32)  # [6144, 512]

        lm_info = vh["lm_head.bf16"]
        vocab, hid = lm_info["shape"]
        assert hid == 6144, f"Expected lm_head hid=6144, got {hid}"
        lm_start = voff + lm_info["data_offsets"][0]

        for r0 in range(0, vocab, chunk_rows):
            r1 = min(vocab, r0 + chunk_rows)
            vf.seek(lm_start + r0 * hid * 2)
            raw_chunk = vf.read((r1 - r0) * hid * 2)
            lm_chunk = bf16_bytes_to_f32(raw_chunk, (r1 - r0, hid))
            tg_chunk = lm_chunk @ nw5  # [chunk, 512]
            out.write(f32_to_bf16_bytes(tg_chunk))

    df.close()
    vf.close()
    os.replace(tmp_path, out_path)
    sz = os.path.getsize(out_path)
    print(f"Wrote {out_path} ({sz / 1e6:.2f} MB) in {time.time() - t0:.2f}s")


def write_complete_stamps(tp4_dir: str, drafter_ref: str, tp: int = 4):
    for r in range(tp):
        man = f"dflash.r{r}.manifest.json"
        pack = f"dflash.r{r}.pack"
        man_p = os.path.join(tp4_dir, man)
        pack_p = os.path.join(tp4_dir, pack)
        if not (os.path.exists(man_p) and os.path.exists(pack_p)):
            raise FileNotFoundError(f"Missing {man_p} or {pack_p}; run g6load dflash2 first")
        stamp = {
            "drafter": drafter_ref,
            "files": {
                man: os.path.getsize(man_p),
                pack: os.path.getsize(pack_p),
            },
            "rank": r,
        }
        stamp_p = os.path.join(tp4_dir, f"rank{r}.COMPLETE")
        with open(stamp_p, "w") as f:
            json.dump(stamp, f, indent=1)
            f.write("\n")
        print(f"Updated {stamp_p}: pack={stamp['files'][pack]} B, manifest={stamp['files'][man]} B")


def main():
    ap = argparse.ArgumentParser(description="Build dspine2.bin (DSPINE3) and rank*.COMPLETE stamps for gr8")
    ap.add_argument("--dspine-dir", required=True, help="Directory containing GLM-5.3-DSpine2 model.safetensors")
    ap.add_argument("--vocab-safetensors", required=True, help="Path to GLM-5.3 EXLR8 dense/exlr8-vocab.safetensors")
    ap.add_argument("--tp4-dir", required=True, help="Target gr8 drafter tp4/ directory")
    ap.add_argument(
        "--drafter-ref",
        default="incoai/GLM-5.3-DFlash2@425aa615ce320caac34400208b30808c8f14f76c",
        help="Drafter ref written into rank{0..3}.COMPLETE so gr8 does not re-pack DFlash2",
    )
    ap.add_argument("--tp", type=int, default=4, help="Tensor-parallel world size (default: 4)")
    ap.add_argument("--skip-stamps", action="store_true", help="Only write dspine2.bin; skip rank*.COMPLETE")
    args = ap.parse_args()

    dspine_st = os.path.join(args.dspine_dir, "model.safetensors")
    out_bin = os.path.join(args.tp4_dir, "dspine2.bin")
    build_dspine2_bin(dspine_st, args.vocab_safetensors, out_bin)
    if not args.skip_stamps:
        write_complete_stamps(args.tp4_dir, args.drafter_ref, args.tp)


if __name__ == "__main__":
    main()
