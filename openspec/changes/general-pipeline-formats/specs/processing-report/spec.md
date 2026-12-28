## ADDED Requirements

### Requirement: 每個來源的處理報告
平台 SHALL 提供唯讀的處理報告，為每個來源列出狀態：`complete`、`partial`、`failed`、`unclaimed`、`skipped_duplicate`、`rejected_format`。報告 SHALL 列出頁數、事實數、各級 check 的數量與代碼，以及 `dead` 的處理單位。產生報告 MUST NOT 改變 `plan()` 的回傳值，MUST NOT 寫入資料庫。

#### Scenario: 失敗與成功並存
- **WHEN** 一個 project 有一份正常的 md 與一份加密的 PDF
- **THEN** 報告中 md 是 `complete`，PDF 是 `failed` 並帶 `encrypted`

### Requirement: 沒有 plugin 認領的來源
一個 active 的來源，Extract 沒有輸出、沒有失敗的執行、也沒有待處理或等待的 Extract 時，報告 SHALL 為它記 warning `source_unclaimed`，狀態 SHALL 是 `unclaimed`。

#### Scenario: 沒有 plugin 的副檔名
- **WHEN** 一個 pipeline 直接上傳一份 docx，沒有 plugin 宣告 docx
- **THEN** 報告列出這份 docx，狀態是 `unclaimed`，有 `source_unclaimed`

### Requirement: 近似重複只記錄
兩個來源的 Extract 文字 5-gram Jaccard 不低於 `near_duplicate` 時，報告 SHALL 記 info `near_duplicate_of`，帶對方的來源與相似度。兩份來源 SHALL 都照常處理。

#### Scenario: 只差一個數字的新舊版本
- **WHEN** 兩份 txt 只差一個數字
- **THEN** 兩份都產生事實，報告有 `near_duplicate_of`

### Requirement: 報告列出 Cluster 對各檔內容的警告
Cluster 階段的 check 級別是 warning 或 error、而且 target 是某個有效來源的 record 時，報告 SHALL 在那個來源的 `notes` 依 plugin 與代碼列出筆數。說明 SHALL 取自 manifest 的 `check_notes`，SHALL NOT 含 check 的 `detail`。它 SHALL NOT 改變來源的狀態，也 SHALL NOT 擋住新版取代舊版。target 對不到有效的來源時，報告 SHALL NOT 列出它。

#### Scenario: 一個檔有歸類失敗的事實
- **WHEN** 一個檔有 2 筆事實歸類失敗，另一個檔沒有
- **THEN** 第一個檔有一筆 warning `unit_not_grouped`，寫出 2 筆，狀態是 `complete`，第二個檔沒有

#### Scenario: 重跑後歸類成功
- **WHEN** Cluster 重跑，那些事實都歸類成功
- **THEN** 報告沒有這個 warning

### Requirement: 處理報告進 artifact
部件的 composer 是 `core.platform.report` 時，發佈 SHALL 以處理報告產生兩筆 `core/file@0`：`processing-report.md` 與 `processing-report.json`。報告 item 的 classification SHALL 是全部 active 來源中最高的一級。`<project>/okf-knowledge` SHALL 包含 files part `report`。

#### Scenario: Agent 讀到缺少的內容
- **WHEN** Agent 以 MCP 讀 `<project>/okf-knowledge` 的 `report`
- **THEN** 它看到每個來源的狀態與沒有進入知識的原因代碼
