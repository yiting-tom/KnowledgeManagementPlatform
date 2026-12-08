## Why

貼圖表格辨識（D143）由 docling 的版面模型框出表格範圍，再交給 TableFormer。在網頁與系統畫面的截圖上，版面模型常把表格上方的導覽列、篩選條件、工具列一起框進來：`sample-02` 第 2 頁的 FDC 網頁截圖，表格範圍的上緣在圖高 0.134，表頭「Time」那列卻在 0.27，TableFormer 把導覽列與「Tool: … | Range: …」當成表格的頭 2 列，還產生一格跨 5 欄的合併格。多出來的列不只污染表格，也打亂了欄的判定：合成樣本中有的表因此整欄錯位（「Lot Tool Step」被併成一格）。這張圖只有列之間的細橫線，現有的格線對齊幫不上忙。先前因為只有一張樣本而沒有處理；這次先擴充樣本，再找一般性的規則。

## What Changes

- 新增合成樣本產生器 `samples/gen_table_shots.py`：13 張有已知答案的表格截圖（網頁／系統畫面的導覽列、工具列、篩選列、標題與註腳、側欄與資訊卡、無框線、只有橫線、論文式、兩張表、深色主題、KPI 卡片、兩層表頭），輸出到 `samples/table-shots/`。
- 新增 conformance 腳本 `tests/conformance/table_shots.py`：直接呼叫 OCR 服務的 `/table`，逐格比對，報告多出的列、欄與表。
- OCR 服務的 `/table` 在版面模型框出範圍後，檢查範圍邊緣的文字列是否延續表格的欄位結構與列距；不延續的列（以及更外側的內容）排除在範圍外，把範圍外塗成底色後再辨識一次。
- 只有一欄的「表格」不回傳。
- 表格引擎的名稱改為 `docling-tableformer-2.155.0-trim1`，gateway 對舊名稱的快取不會被拿到；`core.extract.table_image` 的設定與 manifest 跟著改，升版。

## Capabilities

### New Capabilities

（無）

### Modified Capabilities

- `extract-table-image`: 新增需求：表格的範圍不含表格以外的內容；只有一欄的辨識結果不算表格；後處理改變時引擎名稱跟著改。（此 capability 由尚未歸檔的 `recognize-table-images` 新增，這裡以 ADDED 補上新的需求。）

## Impact

- `deploy/ocr/server.py`：`/table` 多一個裁切的步驟與第二次辨識（只有範圍需要裁切時才跑），表格引擎名稱改變。`/ocr` 不變。
- `plugins/extract_table_image/`：`defaults.yaml` 的 `engine`、`manifest.yaml` 的 `models` 與版本。
- 新增 `samples/gen_table_shots.py`、`samples/table-shots/`、`tests/conformance/table_shots.py`、`tests/test_table_region.py`。
- `design-notes.html` 記 D149。
- 需要裁切的截圖多一次 docling 的辨識（CPU 數秒）。
