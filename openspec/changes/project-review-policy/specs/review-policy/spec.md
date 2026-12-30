## ADDED Requirements

### Requirement: 每個 project 一個審核政策
平台 SHALL 讓每個資料管理 project 設定審核政策，值是 `none` 或 `all`，預設是 `none`。平台 SHALL 記錄誰在何時改了政策。切換政策 SHALL NOT 讓任何單位重跑，也 SHALL NOT 改變已發佈的版本。

#### Scenario: 沒有設定
- **WHEN** project 沒有設定過政策
- **THEN** 沒有人看過的內容可以發佈，和之前相同

#### Scenario: 改 plugin 的設定
- **WHEN** 政策是 `all`，之後有人改了 plugin 的設定
- **THEN** 政策仍是 `all`

### Requirement: 政策是 all 時的發佈
政策是 `all` 而要發佈的項目中有任何一筆不是 `human-reviewed` 時，`publish` 與 `publish_parts` SHALL 拒絕整次發佈。訊息 SHALL 列出數量、檔案、頁與下一步。平台自己產生而沒有上游紀錄的項目 SHALL NOT 擋住發佈。

#### Scenario: 只看過一部分
- **WHEN** 三筆內容中有一筆沒有人看過
- **THEN** 平台拒絕發佈，已發佈的版本不變

#### Scenario: 檔案換新版
- **WHEN** 新版多了一行，其他行的決定都已沿用
- **THEN** 平台拒絕發佈，直到有人看過新的那一行

#### Scenario: 處理報告
- **WHEN** 其他項目都有人看過，成品含處理報告
- **THEN** 平台可以發佈

### Requirement: 列出還沒看過的紀錄
平台 SHALL 提供查詢，列出成品用到而還沒有人看過的紀錄，每筆附檔案與頁。每一條路 SHALL 只列最靠近成品而且可以提交決定的一筆。列出的全部核准之後，政策是 `all` 時 SHALL 可以發佈。

#### Scenario: 只看一部分部件
- **WHEN** 呼叫者指定部件
- **THEN** 只列出那些部件用到的紀錄

#### Scenario: 知識
- **WHEN** 成品只用到一筆 model 寫的知識，它依據的事實與原文都沒有人看過
- **THEN** 只列出這筆知識。人核准它之後可以發佈

#### Scenario: 用 model 的 Compose
- **WHEN** 項目由 model 直接寫出，而這種紀錄不能提交決定
- **THEN** 平台拒絕發佈，訊息列出 plugin、原因與改法

### Requirement: 批次提交
平台 SHALL 支援一次提交很多筆決定。每筆 SHALL 檢查 `fingerprint`。不合格的 SHALL NOT 寫入，並 SHALL 列在回覆。

#### Scenario: 其中一筆的內容已經改變
- **WHEN** 三筆中有一筆的 `fingerprint` 和現行紀錄不同
- **THEN** 平台寫入另外兩筆，並列出那一筆的原因
