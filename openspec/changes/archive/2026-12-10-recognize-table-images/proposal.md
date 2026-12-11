## Why

貼圖的表格現在由視覺 model 轉成 JSON（D140 第 4 點）。一張表一次 model 呼叫，大表格會被 `max_tokens` 截斷，model 也會抄錯字；底色另外用影像取樣，格線數目和 model 回答的列欄數對不上時就整張不取。表格結構辨識是有專用模型的問題：結構由 TableFormer 判定，文字由 OCR 讀出，框線與底色由 OpenCV 從影像取得，整個過程不需要生成式 model，較快，文字也不會被改寫。`<OCR_HOST>` 的 `~/ke-docling` 已有 docling 2.155、TableFormer 與版面模型，不需要另外下載。

## What Changes

- OCR 服務新增表格辨識：`POST /table`，以 docling（版面模型找出表格、TableFormer 判定結構、RapidOCR 讀字）取得列、欄、合併儲存格、表頭與每格文字；以 OpenCV 取得格線位置與每格底色。
- Gateway 新增 `ctx.ocr.table`，與 `ctx.ocr.read` 用同一套規則：引擎須列在 manifest、每次呼叫記錄、結果快取。
- 新增 Extract plugin `core.extract.table_image`（確定性）：讀被分類為表格的圖片，產出 `core/node.table`，`origin` 為 `ocr`。
- **BREAKING** `core.extract.figure` 不再轉表格：移除 `table_types`、`table_max_tokens` 兩個設定與相關程式。表格圖片的文字描述仍由它產生。
- 貼圖表格的 `origin` 由 `model` 改為 `ocr`。

## Capabilities

### New Capabilities
- `extract-table-image`: 圖片中的表格由辨識引擎還原成 `core/node.table`，以及它的核對規則。

### Modified Capabilities
- `extract-pptx`: 「貼圖的表格」改由辨識引擎產出，`origin` 為 `ocr`。
- `gateway-services`: 新增 `ctx.ocr.table`。

## Impact

- `deploy/ocr/`：`server.py` 加 `/table`；`start.sh` 改用 `~/ke-docling/wheels` 建環境（多出 docling、torch CPU、opencv），模型由 `~/ke-docling/models` 讀取。OCR 引擎名稱不變，既有的 OCR 快取仍有效。
- `packages/kmp-sdk`（`OcrHandle.table`）、`packages/kmp-platform`（gateway、pipeline 的 context）。
- 新增 `plugins/extract_table_image/`；`plugins/extract_figure/` 刪去約 40 行。
- `spec/A1-contract-and-interfaces.md`：第 2 節表格的來源說明、第 5 節 `ctx.ocr.table`；`design-notes.html` 記 D143（取代 D140 第 4 點）。
- 每張表格圖片少一次視覺 model 呼叫；OCR 服務的記憶體用量增加（torch 與兩個模型）。
- 不在範圍內：PDF 頁面上的表格（PDF 的解析 plugin 尚未存在）、圖片分類改用 docling 的分類器。
