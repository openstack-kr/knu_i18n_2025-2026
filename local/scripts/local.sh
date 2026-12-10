#!/bin/bash
set -e

CONFIG_FILE=${1:-"config.yaml"}
echo "[local.sh] Using config: $CONFIG_FILE"
echo

read_config() {
  PYTHONPATH="./src${PYTHONPATH:+:$PYTHONPATH}" python - "$CONFIG_FILE" "$1" <<'PY'
import sys
from utils import load_config

cfg = load_config(sys.argv[1])
values = {
    "model": cfg["llm"]["model"],
    "language": cfg["languages"][0],
    "target_file": cfg["target_file"],
}
print(values[sys.argv[2]])
PY
}

# Validate settings before pulling a model or creating output files.
LANG=$(read_config language)
TARGET_FILE=$(read_config target_file)
MODEL=$(read_config model)

# 1) make sure the model is available in local ollama
if command -v ollama >/dev/null 2>&1; then
  echo "[local.sh] pulling model: $MODEL ..."
  # if the model already exists, this is a quick no-op
  ollama pull $MODEL || echo "[local.sh] warning: could not pull model (ollama daemon running?)"
else
  echo "[local.sh] warning: ollama is not installed or not in PATH. skipping model pull."
fi

TRANS_PO="./data/target/${LANG}/${TARGET_FILE}"

if [ ! -f "$TRANS_PO" ]; then
  echo "[local.sh] ERROR: Target PO not found: $TRANS_PO"
  exit 1
fi

echo "=== [1/2] Extracting untranslated strings into a .pot file ==="
python src/filter_pot.py --config "$CONFIG_FILE"
echo

echo "=== [2/2] Translate .pot file ==="
python src/translate.py --config "$CONFIG_FILE"
echo

echo "[local.sh] Completed successfully!"
