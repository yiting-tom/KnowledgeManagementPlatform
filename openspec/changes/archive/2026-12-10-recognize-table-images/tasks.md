## 1. 辨識服務

- [x] 1.1 在 `<OCR_HOST>` 用 `~/ke-docling` 的環境試跑 docling：輸入 `sample-03` 的表格截圖，確認版面模型認得出表格、TableFormer 的列欄與合併儲存格正確；記下落空的情況與每張耗時，決定設計第 2 點走哪一條路
- [x] 1.2 `deploy/ocr/server.py` 加 `POST /table`：docling 延後載入，回傳設計第 5 點的形狀
- [x] 1.3 OpenCV 取格線與每格底色；儲存格範圍向格線對齊；沒有框線時用引擎的範圍
- [x] 1.4 `start.sh` 改由 `~/ke-docling/wheels` 建環境、模型讀 `~/ke-docling/models`；重啟後確認 `/ocr` 的回傳與之前相同

## 2. Gateway 與 SDK

- [x] 2.1 `OcrHandle.table`、gateway 的 `table`（核准清單、紀錄、快取）、pipeline 的 context；假系統提供對應的假回覆
- [x] 2.2 A1 第 5 節補上 `ctx.ocr.table`，第 2 節表格的來源說明改為辨識引擎

## 3. Plugin

- [x] 3.1 `plugins/extract_table_image`：讀圖片、類型、OCR，一張表一筆 `core/node.table`（`origin: ocr`），`support.within` 帶表格在圖片中的範圍；底色經 `kmp.tables.keep_fills`
- [x] 3.2 核對：`table_ocr_not_covered`、`table_not_read`
- [x] 3.3 `plugins/extract_figure` 移除轉表格（`TABLE_FORMAT`、`_fills`、`table_types`、`table_max_tokens`），升版
- [x] 3.4 單元測試：合併儲存格、兩張表、遺漏的 OCR 行、沒有表格

## 4. 驗證與文件

- [x] 4.1 假系統的完整測試通過；conformance 的 `run_sample03` 在實際系統通過
- [x] 4.2 以實際系統只跑 Extract，逐表核對 `core.extract.table_image` 的輸出（列數、欄數、合併儲存格、每格文字、底色）與 `samples/` 產生器裡的已知內容；與改動前 VLM 轉出的表格逐格比較，列出每張表的正確格數／總格數與每張耗時
- [x] 4.3 更新 `README.md`、`docs/architecture/README.md`、`design-notes.html`（D143 的狀態）
