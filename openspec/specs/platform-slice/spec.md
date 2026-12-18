# platform-slice Specification

## Purpose
TBD - created by archiving change m1-vertical-slice. Update Purpose after archive.
## Requirements
### Requirement: 端到端走通
平台 SHALL 讓一份上傳的 pptx 經六個階段成為已發佈的 chunk set，並可由問答 agent 經 access layer 查詢與引用。

#### Scenario: 測試 1 在真實系統上通過
- **WHEN** 以 `KMP_DRIVER=kmp_platform.driver:make` 執行 `pytest -m m1`
- **THEN** 測試 1 通過：每筆引用的項目都在 audit 的已讀紀錄中、帶 1 到 10 之間的頁碼、可由 `trace` 追回本次上傳的來源，且命中率不低於門檻

#### Scenario: 尚未實作的操作
- **WHEN** 測試呼叫 M1 未實作的 Driver 方法
- **THEN** driver 丟出 `NotImplementedError`，訊息指出該方法屬於哪個里程碑

### Requirement: 階段由 plugin 執行
Pipeline SHALL 依 manifest 的 `stage` 與 `input_types` 分派 plugin，只把 `Draft` 以外的欄位（`id`、`lineage`、`acl`、`version`、`state`）交由框架填寫，並依 A1 第 1.1、1.2 節計算 id 與指紋。

#### Scenario: Plugin 只交回 Draft
- **WHEN** 一個階段的 plugin 回傳 `StageResult`
- **THEN** 框架為每個 `Draft` 產生 record，`lineage.inputs_fp` 是這次全部輸入的 id 清單的雜湊，`acl` 承襲來源的 classification 與 owner
- **AND** id 清單存在 project 的 `input_sets` 表，同一次執行的輸出共用一列（D195）

#### Scenario: 讀取實際輸入集合
- **WHEN** 讀一筆 record 的實際輸入集合（D87）
- **THEN** `storage.input_ids` 回傳交給 plugin 的 id 清單
- **AND** D195 之前的 record 直接帶 `lineage.inputs` 清單，不遷移，照樣讀得到

#### Scenario: 無 plugin 認領的 type
- **WHEN** Cluster 或 Synthesize 階段沒有 plugin 認領某個 type
- **THEN** 該 record 原樣通過，不產生新 id

### Requirement: Locator 到頁
Extract plugin SHALL 為每個節點附上指向來源版本與頁碼的 locator；框架 SHALL 把 locator 沿 lineage 帶到 chunk 與 envelope。

#### Scenario: 圖片承載的內容
- **WHEN** 投影片上的資訊只存在於圖片中
- **THEN** Extract plugin 經 `ctx.model.call` 取得圖片的文字描述，產生帶該頁 locator 的節點

### Requirement: Access layer 是唯一的讀取路徑
`query` 與 `trace` SHALL 在每次請求時查詢成員資格與 grant，回傳 A1 第 7.1 節的 envelope，並寫入 audit。Agent 只能經 `ctx.knowledge` 取得知識。

#### Scenario: 有 grant 的查詢
- **WHEN** 調取 project 的成員或 agent 查詢已 grant 的 artifact
- **THEN** 回傳帶 `item_id`、`classification`、`locators` 的項目，audit 新增一筆含這些 `item_id` 的紀錄

#### Scenario: 沒有 grant
- **WHEN** 呼叫者所在的調取 project 沒有該 artifact 的 grant
- **THEN** 不回傳任何項目

### Requirement: 儲存依 project 分開
平台 SHALL 讓每個資料管理 project 的 record、來源檔與 asset、已發佈的 chunk set 各自位於該 project 專屬的位置；control plane 的資料另放一處。

#### Scenario: 兩個 project
- **WHEN** 建立兩個資料管理 project 並各上傳一份文件
- **THEN** 兩者的內容位於不同的資料庫 schema、不同的 bucket、不同的 collection

### Requirement: Model 呼叫經 gateway
平台與 agent 的所有 model 呼叫 SHALL 經 `kmp_platform.gateway` 送往 LiteLLM，並記錄呼叫方的 project 與 model 名稱。Gateway 的位址與 key SHALL 由環境變數提供。

#### Scenario: 未設定 gateway
- **WHEN** 未設定 gateway 的位址或 key 就啟動 driver
- **THEN** 啟動失敗，訊息指出缺少哪個環境變數

#### Scenario: Plugin 未宣告的 model
- **WHEN** plugin 呼叫 manifest 的 `models` 沒有列出的 model
- **THEN** 呼叫被拒絕

### Requirement: 輸出帶 classification 與出處
Agent runtime SHALL 記錄一次執行的已讀集合，為每筆輸出加註已讀集合中最高的 classification，並拒絕引用不在已讀集合中的項目。

#### Scenario: 引用未讀過的項目
- **WHEN** agent 以不在已讀集合中的 `item_id` 呼叫 `ctx.emit`
- **THEN** 丟出 `BoundaryError`，該筆輸出不送出

