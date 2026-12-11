## 1. 樣本與量測

- [x] 1.1 `samples/gen_table_shots.py`：13 張有答案的合成截圖（導覽列、工具列、篩選列、標題與註腳、側欄與資訊卡、無框線、只有橫線、論文式、兩張表、深色主題、KPI 卡片、兩層表頭），輸出到 `samples/table-shots/`
- [x] 1.2 `tests/conformance/table_shots.py`：直接呼叫 `/table`，逐格比對，報告多出的列、欄、表與範圍上下緣的差
- [x] 1.3 量測改動前的服務（8765），記下哪幾張有多出的列欄，決定設計第 2 點用哪個訊號

## 2. 服務

- [x] 2.1 `deploy/ocr/server.py` 的 `trim`：文字列的欄位對齊與列距，只用 numpy
- [x] 2.2 `/table` 需要切時範圍外塗成底色、再辨識一次；只有一欄的不回傳（引擎名稱的 `-trim1` 留到 3.3 與 plugin 一起改）
- [x] 2.3 `tests/test_table_region.py`：以合成截圖與 `sample-02` 第 2 頁驗證切的位置，原本正確的不動

## 3. 試驗與部署

- [x] 3.1 `<OCR_HOST>` 的 `~/kmp-trim-trial/`、port 8798 試驗：合成樣本 282/335 → 330/335（多出的列 7→0、欄 2→0、表 1→0）；`table_images` 四張表 121/122 → 120/122：sample-02 第 2 頁由 10x7（位移 2 列、跨 5 欄合併格）變成 8x7（位移 0、無合併格），但第二次辨識時 docling 的 OCR 把兩格「— (idle)」都讀成「(dil」（原本只錯一格）。同一張圖在 /ocr 讀得正確，是 docling 內部 OCR 的既有問題。使用者同意接受 120/122 後部署；試驗目錄與 8798 已清除
- [x] 3.2 `core.extract.table_image` 的 `engine` 與 manifest 的 `models` 改為新名稱，升版 0.2.0
- [x] 3.3 `server.py` 的 `TABLE_ENGINE` 加 `-trim1`；備份並更新 `~/kmp-ocr/server.py`，重啟 8765；確認 `/ocr` 對同一張圖回傳不變、`/table` 正常；刪除 `~/kmp-trim-trial/`

## 4. 驗證

- [x] 4.1 假系統的測試（`test_table_region`、`test_plugins`、`test_platform`、`test_sdk`）通過；`openspec validate trim-table-region --strict`（`test_sdk` 的 `test_context_handles_match_a1` 因他人新增的 `map` handle 失敗，與本變更無關）；正式服務上 `table_images` 120/122、`table_shots` 330/335
