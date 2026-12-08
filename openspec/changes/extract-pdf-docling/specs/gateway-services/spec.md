## ADDED Requirements

### Requirement: 文件解析經 gateway
Plugin SHALL 只能經 `ctx.ocr.document` 取得文件解析的結果。Gateway SHALL 對它套用與 `ctx.ocr.read` 相同的規則：拒絕 manifest 的 `models` 未列出的引擎、每次呼叫記入紀錄、結果依（引擎、內容、端點）快取。一次呼叫處理一頁。

#### Scenario: 未宣告的引擎
- **WHEN** plugin 以 manifest 未列出的引擎呼叫 `ctx.ocr.document`
- **THEN** 呼叫被拒絕，不對外送出

#### Scenario: 回傳形狀
- **WHEN** 對一個單頁 PDF 呼叫 `ctx.ocr.document`
- **THEN** 回傳該頁的寬高、是否以 OCR 讀出，以及依閱讀順序的元素清單；每個元素有種類、位置（0–1）、文字或表格內容

#### Scenario: 同一頁第二次呼叫
- **WHEN** 以相同的引擎與相同的單頁 PDF 再呼叫一次
- **THEN** 結果來自快取，服務沒有收到請求
