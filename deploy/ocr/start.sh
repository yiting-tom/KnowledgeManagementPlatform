#!/usr/bin/env bash
# 在 81.x 上啟動 OCR 服務（重複執行會先停掉舊的）。放在 ~/kmp-ocr/ 下執行。
# 81.x 沒有對外網路，套件只能從本機的 wheel 目錄安裝：
#   wheels/              由 mac 下載後推過來（onnxruntime、flatbuffers、protobuf 的 linux x86_64 cp312 wheel）
#   $KMP_OCR_WHEELS      該機已有的 wheel 目錄（81.18 是 ~/ke-docling/wheels，含 rapidocr 與其相依套件）
# RapidOCR 的模型檔（PP-OCRv6 small）已包在它的 wheel 裡，不需要另外下載。
set -euo pipefail
cd "$(dirname "$0")"
UV=${UV:-$HOME/.local/bin/uv}
[ -d .venv ] || { "$UV" venv --python 3.12 .venv && "$UV" pip install -p .venv --no-index --find-links wheels --find-links "${KMP_OCR_WHEELS:-$HOME/ke-docling/wheels}" rapidocr==3.10.0 onnxruntime==1.24.3; }
pkill -f "$PWD/server.py" || true
nohup .venv/bin/python "$PWD/server.py" "${KMP_OCR_PORT:-8765}" > server.log 2>&1 &
echo "started, log: $PWD/server.log"
