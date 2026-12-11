#!/usr/bin/env bash
# 在內部主機 <OCR_HOST> 上啟動 OCR 服務（重複執行會先停掉舊的）。放在 ~/kmp-ocr/ 下執行。
# <OCR_HOST> 沒有對外網路，套件只能從本機的 wheel 目錄安裝：
#   $KMP_OCR_WHEELS      該機已有的 wheel 目錄（<OCR_HOST> 上是 ~/ke-docling/wheels：docling、torch CPU、opencv、rapidocr 與其相依套件）
#   wheels/              由跳板主機下載後推過來（onnxruntime、flatbuffers、protobuf 的 linux x86_64 cp312 wheel）
# 模型：RapidOCR（PP-OCRv6 small）包在它的 wheel 裡；版面模型與 TableFormer 由 server.py 從 ~/ke-docling/models 讀取 [D143]。
set -euo pipefail
cd "$(dirname "$0")"
UV=${UV:-$HOME/.local/bin/uv}
[ -d .venv ] || "$UV" venv --python 3.12 .venv
"$UV" pip install -q -p .venv --no-index --find-links wheels --find-links "${KMP_OCR_WHEELS:-$HOME/ke-docling/wheels}" \
  rapidocr==3.10.0 onnxruntime==1.24.3 docling==2.155.0 opencv-python-headless  # 已裝好時不重裝
pkill -f "$PWD/server.py" || true
nohup .venv/bin/python "$PWD/server.py" "${KMP_OCR_PORT:-8765}" > server.log 2>&1 &
echo "started, log: $PWD/server.log"
