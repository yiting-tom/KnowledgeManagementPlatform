## Why

Extract 目前只收 pptx。公司文件有大量 PDF（規格、報告、掃描的表單），上傳後 `core.extract.render` 與 `core.extract.pptx` 都把它當 pptx 讀而失敗，整份文件停在 Extract。Extract 的輸出已分成跨格式共用層與格式專屬層（D128–D138），下游只讀共用層，所以加入 PDF 只需要一個 PDF 的解析 plugin，加上「哪個 plugin 處理哪種來源」的最小機制。PDF 沒有段落、表格、閱讀順序這些結構，要靠版面模型推斷；`<OCR_HOST>` 上已有 docling 2.155（版面模型 heron、TableFormer、RapidOCR），`/table` 已在用它（D143）。

## What Changes

- OCR 服務新增文件解析：`POST /document`，送入單頁 PDF，以 docling 回傳該頁的元素（標題、段落、清單、圖說、註腳、頁首頁尾、表格、圖片），依閱讀順序，位置正規化到 0–1；表格與 `/table` 同一個形狀（含格線與每格底色）。沒有文字層的頁改走 docling 內建的 OCR，回傳 `ocr: true`。
- Gateway 新增 `ctx.ocr.document`，與 `ctx.ocr.read`、`ctx.ocr.table` 同一套規則：引擎須列在 manifest、每次呼叫記錄、結果依（引擎、內容）快取。
- 新增 Extract plugin `core.extract.pdf`（確定性）：讀來源 PDF，自己用 pypdfium2 轉頁面影像、切單頁、裁圖片，經 `ctx.ocr.document` 取得每頁的元素，產出共用層的 `page_image`、`container`、`text`、`table`、`picture`。不產出格式專屬 type。
- Manifest 新增選填欄位 `formats`（來源副檔名）：有宣告的 plugin 只處理這些格式的來源，其他文件對它而言沒有輸入、不執行。`core.extract.render`、`core.extract.pptx` 宣告 `["pptx"]`，`core.extract.pdf` 宣告 `["pdf"]`。沒有宣告的 plugin 照舊處理所有來源。
- PDF 的陷阱樣本 `samples/sample-pdf-01.pdf`（附掃描版與答案），由 `samples/gen_pdf01.py` 產生。

## Capabilities

### New Capabilities
- `extract-pdf`: PDF 的解析：產出與 pptx 相同的共用層紀錄、文字層與掃描頁的處理、讀不到的內容留下紀錄。

### Modified Capabilities
- `stage-components`: plugin 可宣告處理的來源格式。
- `gateway-services`: 新增 `ctx.ocr.document`。
- `extract-conformance`: 陷阱樣本加上 PDF。

## Impact

- `deploy/ocr/server.py`：加 `/document`；`/table` 取格線與底色的程式抽成兩者共用。服務多載入一份 docling 的 PDF pipeline（實測常駐記憶體約 1.4–2.7 GB）。
- `packages/kmp-sdk`（`OcrHandle.document`、`Manifest.formats`）、`packages/kmp-platform`（gateway 的 `document`、pipeline 的 context 與依格式過濾輸入）。
- 新增 `plugins/extract_pdf/`；`plugins/extract_render`、`plugins/extract_pptx` 的 manifest 各加一行 `formats`。
- `spec/A1-contract-and-interfaces.md`：5.1 manifest 的 `formats`、5.2 `ctx.ocr.document`、1.3 locator 的 `kind: page`；`README.md` 的 Extract 部件表；`design-notes.html` 記 D153。
- 下游 plugin 不改。PDF 的頁沒有 `shape:` 開頭的 anchor，`core.extract.blocks` 與 `core.extract.marks` 對它們不產出（版面關係與標記交給整頁解讀）；文字沒有顏色與粗體等格式，`core.extract.highlight` 只看得到儲存格底色。
- 不在範圍內：跨頁表格的合併、標題層級的推斷、PDF 的註解（comment）與表單欄位、向量繪製的標記、加密的 PDF、docx 等其他格式。
