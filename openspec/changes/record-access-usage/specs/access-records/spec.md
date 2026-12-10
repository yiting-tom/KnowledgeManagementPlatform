## ADDED Requirements

### Requirement: 取用紀錄容器
平台 SHALL 有一個與 access layer 並列、專門記錄取用狀況的容器，用途為取用的用量與未來分析（D174，需求方原話：「要增加一個container 類似access layer位置 但專門記錄access狀況 以供access用量與未來分析」）。紀錄 SHALL 存在 PostgreSQL（需求方原話：「RDB」），位置為 schema `access_log` 的表 `records`（D175，已確認），只追加。Access layer MUST NOT 另寫 `control.audit`（D174 的解讀，需求方 2026-12-09 已確認）。

#### Scenario: 取用只記一份
- **WHEN** 有 grant 的呼叫者以 `{"text", "top_k"}` 呼叫 `query` 一次
- **THEN** `access_log.records` 新增一列，`control.audit` 沒有新增

### Requirement: 每筆紀錄的欄位
Access layer 的每次 `query`、`trace` 呼叫（日後含 `discover` 與 `query.<op>`）SHALL 寫一筆紀錄，含：時間、principal、access_project、on_behalf_of、操作、請求的 artifact 參照、解析到的 artifact 名稱、版本、成品部件名與部件型別（每個實際查到的部件一項；D178 之後，提案）、請求本身（含查詢文字與條件值）、status、回傳項目的 `item_id`（查到不只一個部件時每筆帶 artifact 與部件名；提案，Q7）、回傳筆數、回應位元組數、耗時。紀錄 MUST NOT 另設等級分布欄位（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant；移除這個欄位是 D177 的解讀，待確認）。被拒、`not_found` 與錯誤的呼叫 MUST 同樣記錄。紀錄 MUST NOT 含回傳項目的內容（D175，已確認）。

#### Scenario: 成功的查詢
- **WHEN** 呼叫者以 `{"text": "O-ring", "top_k": 5}` 查詢並得到 3 筆 C 級項目
- **THEN** 紀錄的 `request` 為該請求、`item_count` 為 3、`items` 為 3 個 `item_id`、`resolved` 含解析到的版本、部件名 `chunks` 與型別 `retrieval`，紀錄中沒有任何項目的 `content`

#### Scenario: 一次查多個部件
- **WHEN** 呼叫者對一個有兩個檢索索引部件的 artifact 不帶 `part` 查詢，兩個部件各回傳項目
- **THEN** `resolved` 有兩項，`items` 的每一筆帶 artifact、部件名與 `item_id`

#### Scenario: 被拒的呼叫
- **WHEN** 沒有 grant 的調取 project 查詢一個已上 catalog 的 artifact
- **THEN** 紀錄的 status 為 `no_grant`、`items` 為空、`item_count` 為 0、`resolved` 為空，`request` 仍記下查詢文字

### Requirement: 寫入失敗時的行為
紀錄 SHALL 在回傳之前同步寫入。寫入失敗時該次呼叫 SHALL 失敗、不回傳項目（與現行 audit 相同；D175，已確認）。

#### Scenario: 紀錄寫不進去
- **WHEN** 以 monkeypatch 讓寫入紀錄丟出例外後呼叫 `query`
- **THEN** 呼叫丟出例外，沒有回傳任何項目
