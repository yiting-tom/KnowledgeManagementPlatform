# project-profile Specification

## Purpose
TBD - created by archiving change extract-components. Update Purpose after archive.
## Requirements
### Requirement: 預設與覆蓋
每個 plugin SHALL 附一份預設設定。資料管理 project 的設定 SHALL 只記錄它覆蓋的項目；生效的設定為預設與覆蓋逐鍵合併的結果，並 SHALL 通過該 plugin 的 `config_schema`。

#### Scenario: 只改一個類型的提示詞
- **WHEN** project 只覆蓋圖片描述中 `chart` 類型的提示詞
- **THEN** 其他類型與其他 plugin 使用預設值

### Requirement: 可改與不可改的項目
Project 的管理者 SHALL 能修改：提示詞、圖片類型清單、門檻、選用部件的開關、使用的 model。類型清單 MUST 保留 `other`。Model MUST 是該 plugin 的 manifest 所列者。輸出格式與檢查 MUST NOT 能由設定改變。

#### Scenario: 移除 other
- **WHEN** 覆蓋後的類型清單沒有 `other`
- **THEN** 設定被拒絕，訊息指出原因

#### Scenario: 提示詞用到不存在的變數
- **WHEN** 提示詞樣板含 plugin 未宣告的變數
- **THEN** 設定被拒絕，訊息列出該變數與可用的變數

### Requirement: 版本與稽核
每次修改設定 SHALL 產生新版本並寫入稽核紀錄（誰、何時、哪些項目）。Project SHALL 能退回先前的版本。每筆 record 的 producer SHALL 記錄產生它的生效設定的雜湊。

#### Scenario: 退回
- **WHEN** project 退回上一版設定
- **THEN** 生效的設定與上一版相同，並產生一筆新的稽核紀錄

### Requirement: 預設更新時的行為
平台更新預設後，project 沒有覆蓋的項目 SHALL 使用新的預設。Project 覆蓋過、且其依據的預設已改變的項目 SHALL 維持 project 的值，並可由查詢列出。

#### Scenario: 覆蓋基於舊預設
- **WHEN** project 覆蓋了某提示詞，之後平台更新該提示詞的預設
- **THEN** 生效的仍是 project 的版本，且狀態查詢列出這個項目

### Requirement: 試跑
平台 SHALL 提供試跑：以候選設定對指定文件執行受影響的 plugin 而不提交，回傳每個 plugin 新增、消失與改變的 record 數量與 id。試跑 MUST NOT 改變現行輸出與生效的設定。

#### Scenario: 試跑不影響現行輸出
- **WHEN** 以修改過的提示詞試跑一份文件
- **THEN** 回傳差異摘要，該 project 的現行 record 與待處理清單不變

