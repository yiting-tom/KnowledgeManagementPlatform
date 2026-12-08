## ADDED Requirements

### Requirement: 表格辨識經 gateway
Plugin SHALL 只能經 `ctx.ocr.table` 取得表格辨識的結果。Gateway SHALL 對它套用與 `ctx.ocr.read` 相同的規則：拒絕 manifest 的 `models` 未列出的引擎、每次呼叫記入紀錄、結果依（引擎、影像內容）快取。

#### Scenario: 未宣告的引擎
- **WHEN** plugin 以 manifest 未列出的引擎呼叫 `ctx.ocr.table`
- **THEN** 呼叫被拒絕，不對外送出

#### Scenario: 回傳形狀
- **WHEN** 對一張表格的圖片呼叫 `ctx.ocr.table`
- **THEN** 回傳表格的清單，每張表有列數、欄數、表頭列數與儲存格；每格有位置、文字、跨列跨欄數

#### Scenario: 同一張圖片第二次呼叫
- **WHEN** 以相同的引擎與影像再呼叫一次
- **THEN** 結果來自快取，辨識服務沒有收到請求
