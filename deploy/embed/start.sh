#!/usr/bin/env bash
# 在內部主機 <OCR_HOST> 上啟動 embedding 服務（重複執行會先停掉舊的）。放在 ~/kmp-embed/ 下執行。
# <OCR_HOST> 沒有對外網路：
#   套件從本機的 wheel 目錄安裝（onnxruntime 等在 ~/kmp-ocr/wheels，tokenizers 等在 $KMP_EMBED_WHEELS）。
#   模型檔放在 bge-m3/（tokenizer.json、model.onnx、model.onnx_data），由筆電執行 fetch.sh 讓跳板主機下載後推過來（先設 KMP_JUMP_HOST、KMP_REMOTE_USER、KMP_OCR_HOST）：
#     B=https://huggingface.co/BAAI/bge-m3/resolve/main/onnx
#     for f in tokenizer.json model.onnx model.onnx_data; do deploy/embed/fetch.sh $B/$f /home/<USER>/kmp-embed/bge-m3/$f; done
set -euo pipefail
cd "$(dirname "$0")"
UV=${UV:-$HOME/.local/bin/uv}
W=${KMP_EMBED_WHEELS:-$HOME/ke-docling/wheels}
[ -d .venv ] || { "$UV" venv --python 3.12 .venv && "$UV" pip install -p .venv --no-index --find-links "$HOME/kmp-ocr/wheels" --find-links "$W" onnxruntime==1.24.3 tokenizers numpy; }
pkill -f "$PWD/server.py" || true
nohup .venv/bin/python "$PWD/server.py" "${KMP_EMBED_PORT:-8766}" > server.log 2>&1 &
echo "started, log: $PWD/server.log"
