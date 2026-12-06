#!/usr/bin/env bash
# Pack GLM-5.3-DSpine2 (0xSero / Tencent YouTu Lab) into gr8's TP=4 drafter cache slot
# alongside dspine2.bin (DSPINE3: 6-layer AdjacentInjection + precomputed refine() TG).
#
# Usage:
#   # Pack & install DSpine2 (backs up existing DFlash2 tp4/ to tp4.dflash2.bak):
#   ./scripts/pack_dspine2.sh \
#     --dspine-dir /var/tmp/models/GLM-5.3-DSpine2 \
#     --gr8-cache  /var/tmp/gr8/cache \
#     --image      gr8:v1.8.0-dspine2
#
#   # Restore original DFlash2 drafter from backup:
#   ./scripts/pack_dspine2.sh --restore --gr8-cache /var/tmp/gr8/cache
#
# After packing on rank 0, rsync the resulting tp4/ directory to ranks 1..3 (or run on each rank).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DSPINE_DIR=""
GR8_CACHE="/var/tmp/gr8/cache"
GR8_IMAGE="gr8:v1.8.0-dspine2"
DRAFTER_SUBDIR="hf/incoai--GLM-5.3-DFlash2/425aa615ce320caac34400208b30808c8f14f76c"
DRAFTER_REF="incoai/GLM-5.3-DFlash2@425aa615ce320caac34400208b30808c8f14f76c"
MODEL_SUBDIR="hf/kindlingai--glm-5.3-exlr8-k2-k3-k4/9e25c28a2e8808d8b2599d780521fd6af24e7558"
PYTHON_BIN="${PYTHON_BIN:-python3}"
RESTORE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dspine-dir)  DSPINE_DIR="$2"; shift 2 ;;
    --gr8-cache)   GR8_CACHE="$2"; shift 2 ;;
    --image)       GR8_IMAGE="$2"; shift 2 ;;
    --python)      PYTHON_BIN="$2"; shift 2 ;;
    --restore)     RESTORE=1; shift ;;
    -h|--help)
      sed -n '2,18p' "$0"
      exit 0
      ;;
    *) echo "Unknown arg: $1" >&2; exit 2 ;;
  esac
done

TP4_DIR="${GR8_CACHE}/${DRAFTER_SUBDIR}/tp4"
BAK_DIR="${GR8_CACHE}/${DRAFTER_SUBDIR}/tp4.dflash2.bak"

if [[ "$RESTORE" -eq 1 ]]; then
  if [[ ! -d "$BAK_DIR" ]]; then
    echo "ERROR: Backup directory not found: $BAK_DIR" >&2
    exit 1
  fi
  rm -rf "$TP4_DIR"
  cp -a "$BAK_DIR" "$TP4_DIR"
  echo "Restored original DFlash2 drafter from $BAK_DIR -> $TP4_DIR"
  exit 0
fi

if [[ -z "$DSPINE_DIR" || ! -f "$DSPINE_DIR/model.safetensors" ]]; then
  echo "ERROR: --dspine-dir must point to a directory containing GLM-5.3-DSpine2 model.safetensors" >&2
  exit 1
fi

VOCAB_ST="${GR8_CACHE}/${MODEL_SUBDIR}/dense/exlr8-vocab.safetensors"
if [[ ! -f "$VOCAB_ST" ]]; then
  echo "ERROR: Could not find $VOCAB_ST (run ./fetch first)" >&2
  exit 1
fi

# 1. Back up existing DFlash2 tp4/ if present and not yet backed up
if [[ -d "$TP4_DIR" && ! -d "$BAK_DIR" ]]; then
  echo "Backing up original DFlash2 tp4/ -> $BAK_DIR"
  cp -a "$TP4_DIR" "$BAK_DIR"
fi
mkdir -p "$TP4_DIR"

# 2. Pack the 6-layer DSpine2 transformer weights via g6load dflash2 inside the gr8 container
echo "Packing 6-layer transformer weights for TP=4 via g6load dflash2..."
docker run --rm \
  -v "${DSPINE_DIR}:/src:ro" \
  -v "${TP4_DIR}:/out" \
  --entrypoint /opt/gr8/bin/g6load \
  "$GR8_IMAGE" \
  dflash2 /src /out --tp 4

# 3. Build dspine2.bin (DSPINE3: AdjacentInjection + precomputed refine() TG) and update rank*.COMPLETE
echo "Building dspine2.bin (DSPINE3) and updating rank{0..3}.COMPLETE..."
"$PYTHON_BIN" "${SCRIPT_DIR}/pack_dspine2.py" \
  --dspine-dir "$DSPINE_DIR" \
  --vocab-safetensors "$VOCAB_ST" \
  --tp4-dir "$TP4_DIR" \
  --drafter-ref "$DRAFTER_REF" \
  --tp 4

echo ""
echo "Done! Installed DSpine2 into: $TP4_DIR"
echo "Sync $TP4_DIR to the other 3 Sparks (ranks 1..3), set GR8_IMAGE=$GR8_IMAGE, and restart ./glm53."
