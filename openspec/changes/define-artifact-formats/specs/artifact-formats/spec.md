## ADDED Requirements

### Requirement: 四種格式與服務
平台 SHALL 提供四種 artifact 格式：`retrieval`（Milvus）、`rdb`（PostgreSQL）、`files`（MinIO）、`graph`（PostgreSQL）。平台 MUST NOT 為任何格式引入第四個儲存服務，graph MUST NOT 依賴 PostgreSQL 的擴充套件。一個 artifact SHALL 恰屬一種格式；`artifact.define(project, name, format, composer)` SHALL 記下格式與產生內容的 Compose plugin。`<project>/chunks` SHALL 視為已宣告的 `retrieval` artifact，composer 為 `core.compose.chunks`。

#### Scenario: 宣告不存在的格式
- **WHEN** 以 `format: "vector"` 宣告一個 artifact
- **THEN** 宣告被拒絕，`control.artifacts` 不變

#### Scenario: 既有的切塊集
- **WHEN** 一個只安裝內建 plugin、從未宣告任何 artifact 的 project 發佈
- **THEN** 只產生 `<project>/chunks` 的新版本，格式為 `retrieval`，查詢結果的形狀與本 change 之前相同

### Requirement: 內容由 Compose plugin 以容器的 record type 交出
四種格式的內容 SHALL 由 Compose plugin 以現有的 `StageResult` 回傳下列 record type 交出：`core/chunk@0`（`retrieval`）、`core/row@0`（`rdb`）、`core/file@0`（`files`）、`core/graph.node@0` 與 `core/graph.edge@0`（`graph`）。框架 SHALL 依 `kmp.types` 的 schema 驗證這些 type，不符者不提交並記 error `payload_schema`。平台 SHALL 在發佈時把 record 寫進容器；plugin MUST NOT 需要連任何儲存。服務型 plugin 經 `POST /run` 回傳的 record SHALL 以同樣方式處理。平台 MUST NOT 規定 `values`、`props` 與 `core/chunk@0` 中 `text` 以外各鍵的內容。

#### Scenario: 行程內與服務型的 composer 交出相同的 graph
- **WHEN** 同一個測試用 graph composer 一次以行程內 plugin、一次以服務型 plugin 執行，並各自發佈
- **THEN** 兩個版本的 `nodes`、`edges` 的列（不含 `rid`）相同

#### Scenario: RDB 的名稱不合規
- **WHEN** 一筆 `core/row@0` 的 `table` 為 `Items; drop`
- **THEN** 該筆不提交，處理單位的檢查結果有 `payload_schema`

### Requirement: 容器的發佈時驗證
發佈 SHALL 在寫入前檢查跨 record 的條件，不符時拒絕整次發佈並列出違反者：`rdb` 同一表同一欄的非 null 值 JSON 型別須相同；`files` 的 `path` 在同一個版本內不得重複，`asset` 須存在；`graph` 每條邊的 `from`、`to` 須有同 `key` 的節點。同一個 `key` 有多筆節點 record 時 SHALL 各自成列，平台 MUST NOT 合併。

#### Scenario: 懸空的邊
- **WHEN** 一條 `core/graph.edge@0` 的 `to` 沒有任何節點使用
- **THEN** 發佈被拒絕，錯誤列出該邊的 record id，所有 artifact 的 `current` 不變

#### Scenario: 欄位型別不一致
- **WHEN** 同一表的 `qty` 欄一筆是整數、一筆是字串
- **THEN** 發佈被拒絕，錯誤指出表名、欄名與兩種型別

### Requirement: 必備欄位
每種格式的每一筆資料 SHALL 帶平台填寫的 `rid`、`classification`、`review`、`state`、`locators`、`lineage`、`lineage_ids`，plugin MUST NOT 能設定這些欄位。`classification` 只原樣記下發佈時 record 的值，平台 MUST NOT 依它做任何控制（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）。`lineage_ids` SHALL 含 `rid`、沿 support 走到的全部上游 record id 與全部來源版本 id。PostgreSQL 的兩種格式 SHALL 把必備欄位放在版本 schema 的 `items` 表；Milvus SHALL 放在 entity 上；檔案系統 SHALL 放在 `index.json`。

#### Scenario: 每筆都追得回來源
- **WHEN** `sample-02.pptx` 跑完 pipeline 並以四種格式發佈
- **THEN** 四種容器中每一筆資料的 `lineage_ids` 都含該檔的來源版本 id，且 `rid` 是該 project 中存在的 record

### Requirement: 撤回的套用條件
每種容器 SHALL 能以「`lineage_ids` 與已撤回 id 的集合是否有交集」一個條件排除受撤回影響的資料，對所有未清除的版本（含已鎖定者）成立。回傳的 `classification` SHALL 為發佈時記下的值，MUST NOT 依來源目前值重算（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）。撤回的判斷 MUST 依據發佈時記下的 lineage，MUST NOT 依 Compose record 的 `inputs`。

#### Scenario: 撤回一份來源只影響依據它的資料
- **WHEN** 同一個 project 有 `sample-01.pptx` 與 `sample-02.pptx`，發佈後把 `sample-02` 的來源版本寫成 `tombstoned`
- **THEN** 以該條件過濾後，四種容器中依據 `sample-02` 的資料全部被排除，依據 `sample-01` 的資料全部保留，包含鎖定舊版的查詢

#### Scenario: 來源的 classification 改變不影響已發佈的值
- **WHEN** 發佈後把一份來源的 classification 由 C 改為 B
- **THEN** 依據它的資料仍回傳發佈時的值 C，回傳與否不受影響

### Requirement: 安全性撤回的實際刪除
`artifact.erase(project, ids)` SHALL 從該 project 每個未清除的版本刪除 `lineage_ids` 與 `ids` 有交集的資料，含 Milvus 的 entity、PostgreSQL 的 `items` 與資料表的列、MinIO 的物件，並改寫 `index.json`。

#### Scenario: 刪除後的容器不含內容
- **WHEN** 對一份來源執行 `erase`
- **THEN** 四種容器的所有版本中都查不到 `lineage_ids` 含該來源的資料，`index.json` 不再列出對應的路徑

### Requirement: 同一快照的一起發佈
`artifact.publish(project)` SHALL 把該 project 宣告的全部 artifact 從同一個快照發佈，並在同一個交易內移動各自的 `current`。有待處理的（plugin, 處理單位）時 SHALL 拒絕發佈。寫入完成後快照與開始時不同時 SHALL 刪除這次建立的全部位置並作廢。每個 artifact version SHALL 記 `location`、`snapshot`、`composer`、`cfg`；快照的 `(id, rev)` SHALL 存在 `dp_<key>.snapshots`。

#### Scenario: 一起發佈的版本共用快照
- **WHEN** 一個宣告了四種格式的 project 發佈一次
- **THEN** 四個新版本的 `snapshot` 相同，`artifact.check` 通過，每筆資料的 `lineage.records` 的 `(id, rev)` 都在該快照中

#### Scenario: 還有待處理的單位
- **WHEN** 上傳 `sample-02-v2.pptx` 後尚未執行 pipeline 就發佈
- **THEN** 發佈被拒絕，錯誤列出待處理的單位，沒有任何位置被建立

#### Scenario: 發佈期間有提交
- **WHEN** 寫入容器之後、移動 `current` 之前，有一個處理單位提交了新的輸出
- **THEN** 這次建立的位置全部刪除，各 `current` 不變

### Requirement: 命名與隔離
各格式的位置 SHALL 以資料管理 project 的 key 開頭：Milvus collection 與 PostgreSQL schema 為 `dp_<key>_<h>`，MinIO 為 bucket `dp-<key>` 下的 `artifacts/<h>/`，其中 `<h>` 為 `sha1(<artifact 名稱>@<version>)` 前 10 碼。Access layer SHALL 只經 `control.artifact_versions.location` 找到位置。消費端 MUST NOT 直接連線三個服務。

#### Scenario: 兩個 project 的位置不重疊
- **WHEN** 兩個 project 各發佈四種格式
- **THEN** 每個位置的名稱都以各自 project 的 key 開頭，沒有任何位置同時含兩個 project 的 `rid`

### Requirement: 舊版清除
`artifact.purge(name, version)` SHALL 刪除該版本的位置並記 `purged_at`，MUST 拒絕清除 `current`。已清除的版本對有 grant 的呼叫者 SHALL 回 `purged`。

#### Scenario: 清除舊版
- **WHEN** 發佈兩次後清除第一個版本
- **THEN** 該版本的 collection、schema、前綴都不存在，`name@<第一個版本>` 的查詢回 `purged`，跟隨 `current` 的查詢不受影響

#### Scenario: 不能清除現行版本
- **WHEN** 對 `current` 呼叫 `purge`
- **THEN** 被拒絕，位置仍在
