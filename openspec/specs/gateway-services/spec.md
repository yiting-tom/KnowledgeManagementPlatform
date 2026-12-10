# gateway-services Specification

## Purpose
TBD - created by archiving change extract-components. Update Purpose after archive.
## Requirements
### Requirement: OCR 經 gateway
Plugin SHALL 只能經 `ctx.ocr.read` 取得 OCR 結果。Gateway SHALL 拒絕 manifest 的 `models` 未列出的引擎，並把每次呼叫記入與 model 呼叫相同的紀錄（project、引擎）。OCR 的位址由設定 `KMP_OCR_URL` 提供；缺少時 SHALL 以指出變數名稱的訊息失敗。

#### Scenario: 未宣告的引擎
- **WHEN** plugin 以 manifest 未列出的引擎呼叫 `ctx.ocr.read`
- **THEN** 呼叫被拒絕，不對外送出

#### Scenario: 回傳形狀
- **WHEN** 對一張含文字的圖片呼叫 `ctx.ocr.read`
- **THEN** 回傳文字行的清單，每行有文字、bbox 與信心值

### Requirement: 呼叫結果快取
Gateway SHALL 對同一資料管理 project、同一 model 或引擎、相同輸入與選項的呼叫回傳上次的結果，不對外送出，並在紀錄中標示為快取命中。快取 MUST NOT 跨 project 共用。

#### Scenario: 相同呼叫只送出一次
- **WHEN** 同一 project 內以相同的 model、訊息與選項呼叫兩次
- **THEN** 只有第一次對外送出，兩次回傳相同

#### Scenario: 不同 project 不共用
- **WHEN** 兩個 project 各以相同輸入呼叫一次
- **THEN** 兩次都對外送出

### Requirement: 強制重跑
Plugin SHALL 能以 `cache=False` 讓單次呼叫不讀快取並以新結果覆寫快取。操作者 SHALL 能指定一個 plugin 與處理單位，使其下一次執行不讀快取。

#### Scenario: 操作者強制重跑
- **WHEN** 操作者對某份文件的圖片描述 plugin 要求強制重跑
- **THEN** 該次執行的每個 model 呼叫都對外送出，結果寫回快取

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

