## ADDED Requirements

### Requirement: 審核紀錄是獨立的疊加層
平台 SHALL 把審核紀錄存放在與 record 分開、只能新增的儲存中，每個資料管理 project 各自一份。審核 SHALL NOT 改動被審核的 record。每筆紀錄 SHALL 帶對象的 id 與指紋、動作、審核者、時間與理由。

#### Scenario: 修正不改動原 record
- **WHEN** 審核者修正一筆單元
- **THEN** 原 record 的 payload 與指紋不變，多出一筆審核紀錄

#### Scenario: 審核紀錄不能被改寫
- **WHEN** 同一筆 record 先後被審核兩次
- **THEN** 兩筆紀錄都留著，以較新的一筆為準

### Requirement: 下游讀 reviewed view
Synthesize、Compose 與發佈 SHALL 讀取 reviewed view：被修正的 record 以修正後的 payload 出現，被退回的 record 不出現。每筆 record SHALL 帶審核狀態：有核准或修正的為 `human-reviewed`，沒有審核紀錄且帶 warning 的為 `flagged`，其餘為 `auto-passed`。修正的值 SHALL 先以該 type 的 schema 驗證，不合格的不接受。

#### Scenario: 修正流到發佈的內容
- **WHEN** 審核者修正一筆單元的文字後定稿
- **THEN** 查詢得到修正後的文字，該項目的 `review` 為 `human-reviewed`

#### Scenario: 退回的內容不發佈
- **WHEN** 審核者退回一筆單元後定稿
- **THEN** 定稿的 artifact 沒有以它為依據的項目

#### Scenario: 不合格的修正
- **WHEN** 提交的修正值不符合該 type 的 schema
- **THEN** 提交被拒絕，沒有寫入審核紀錄

### Requirement: 審核在重跑與改版後仍然有效
Pipeline 重跑或來源改版後，指紋相同的 record SHALL 自動沿用既有的審核紀錄。指紋改變的 SHALL 列為待重新確認，在確認前已審核的內容 SHALL 維持有效。

#### Scenario: 來源改版，該頁沒有變動
- **WHEN** 修正第 3 頁的一筆單元並定稿，再上傳只改了第 10 頁的取代版、重跑、定稿
- **THEN** 查詢第 3 頁得到修正後的內容，審核狀態為 `human-reviewed`

#### Scenario: 被修正的內容上游變了
- **WHEN** 已修正的單元所依據的頁在新版有變動
- **THEN** 該筆審核列為待重新確認，定稿的內容仍是先前修正過的版本

### Requirement: 審核者是調取 project 的角色
提交審核 SHALL 要求呼叫者是某個調取 project 中角色為 `reviewer` 的成員，且該調取 project 對該 artifact 有審核用的 grant。讀取候選版本與提交審核 SHALL 只能經 access layer，每次呼叫 SHALL 寫入 audit。

#### Scenario: 一般成員不能審核
- **WHEN** 調取 project 的一般成員提交審核
- **THEN** 提交被拒絕，audit 記下這次嘗試

#### Scenario: 沒有審核 grant
- **WHEN** 一個只有一般 grant 的調取 project 的 `reviewer` 要列出候選版本
- **THEN** 得到的結果與該版本不存在時相同

#### Scenario: 審核有紀錄
- **WHEN** 審核者修正一筆單元
- **THEN** audit 有一筆紀錄，含審核者、調取 project、動作與對象

### Requirement: 審核政策
資料管理 project SHALL 可以設定 `review_policy` 為 `none` 或 `all`，預設為 `none`。為 `all` 時，定稿的 artifact SHALL 只包含 `human-reviewed` 的項目。

#### Scenario: 必須全審
- **WHEN** `review_policy` 為 `all`，候選版本有 10 個項目，其中 4 個已核准
- **THEN** 定稿的 artifact 有 4 個項目，定稿的結果回報其餘 6 個的狀態

#### Scenario: 預設政策
- **WHEN** 沒有設定 `review_policy`，也沒有任何審核紀錄
- **THEN** 定稿的 artifact 與改動前的內容相同，項目的 `review` 為 `auto-passed`
