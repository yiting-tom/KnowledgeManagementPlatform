## 1. 契約

- [x] 1.1 `kmp.types`：`emphasis` 的新欄位與條件必填；A1 第 2 節補上說明
- [x] 1.2 `sample-03` 加一頁：有圖例的色碼表格、沒有圖例但標題點明意義的標示、純裝飾的色塊；`expected` 與題目各加對應的項目

## 2. 裁決 plugin

- [x] 2.1 `plugins/extract_highlight`：收集儲存格底色、文字區段的顏色與螢光標示、標記；依（對象, 標示方式, 顏色）分組，`signal` 由程式產生
- [x] 2.2 一頁一次只含文字的呼叫，回覆以 JSON Schema 限定（每組：`legend` / `context` / `decorative` / `unknown`）
- [x] 2.3 程式核對 `evidence` 與 `meaning` 的數字、代號；重問一次；`highlight_unresolved`
- [x] 2.4 單元測試（假的 model 回覆）：圖例、上下文、裝飾、編造的 `evidence`、12 格併成一筆

## 3. 下游

- [x] 3.1 `kmp.reading` 寫出意義；`context` 用推測的語氣
- [x] 3.2 `densify_facts` 表格逐列帶意義
- [x] 3.3 `extract_figure`、`extract_page` 的提示詞變數 `highlights`；`extract_page` 不重複已裁決的標示
- [x] 3.4 `extract_figure_type`：`classifier.max_tokens`、`classifier.reasoning`

## 4. 驗證與文件

- [x] 4.1 假系統的完整測試通過，含關閉此步驟的情況
- [x] 4.2 實際系統：conformance 通過；列出 `sample-02`、`sample-03` 每一筆裁決與 `basis` 的比例，交需求方檢視
- [x] 4.3 實際系統只跑 Extract，逐筆核對 `core.extract.highlight` 的輸出與合成樣本產生器裡的已知答案（哪些格被標示、意義、依據是圖例或上下文）；列出正確筆數、漏掉與多出的筆數（使用者 2026-12-07：逐階段檢驗，不跑端到端問答）
- [x] 4.4 更新 `README.md`、`docs/architecture/README.md`、`design-notes.html`（D145 的狀態）
