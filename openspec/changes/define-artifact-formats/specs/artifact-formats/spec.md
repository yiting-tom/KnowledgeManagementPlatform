## ADDED Requirements

### Requirement: 四種部件型別與服務
平台 SHALL 提供四種成品部件（`part`）的型別：`retrieval`（Milvus）、`rdb`（PostgreSQL）、`files`（MinIO）、`graph`（PostgreSQL）。平台 MUST NOT 為任何型別引入第四個儲存服務，graph MUST NOT 依賴 PostgreSQL 的擴充套件。（D162 已確認；D178 改稱部件型別，已確認。）

#### Scenario: 宣告不存在的型別
- **WHEN** 以 `type: "vector"` 宣告一個部件
- **THEN** 宣告被拒絕，`control.artifact_parts` 不變

### Requirement: Artifact 是成品部件的組合
一個 artifact SHALL 由資料負責人宣告的一個以上成品部件組成，每個部件屬四種型別之一；同一個 artifact 內同一型別 SHALL 可以有多個部件，各有名稱（D178 第 (1) 點，已確認）。平台 MUST NOT 定義成品樣板（D178 第 (4) 點，已確認）。宣告 SHALL 為 `artifact.define(project, name, parts=[{name, type, composer, label?}…])`；部件名 SHALL 符合 `^[a-z][a-z0-9_]{0,23}$` 且在 artifact 內唯一；一個 artifact 的部件 MAY 來自不同 composer；宣告的變更 SHALL 自下次發佈生效，每個版本 SHALL 記自己的部件清單；沒有資料的部件 SHALL 可以發佈。`<project>/chunks` SHALL 視為已宣告、只有一個部件 `chunks`（`retrieval`、`core.compose.chunks`）的 artifact。（宣告的形狀、部件名規則、不同 composer、宣告的變更、空部件、`<project>/chunks` 的過渡為提案，待需求方確認：Q13、Q15、Q16、Q17、Q18。）

#### Scenario: 同一型別的兩個部件
- **WHEN** 宣告一個 artifact，含兩個 `retrieval` 部件 `passages` 與 `communities`
- **THEN** 宣告成功，發佈後兩個部件各有一個位置

#### Scenario: 部件名重複
- **WHEN** 一個 artifact 的兩個部件都名為 `passages`
- **THEN** 宣告被拒絕，`control.artifact_parts` 不變

#### Scenario: 既有的切塊集只有一個部件
- **WHEN** 一個只安裝內建 plugin、從未宣告任何 artifact 的 project 發佈
- **THEN** 只產生 `<project>/chunks` 的新版本，含一個部件 `chunks`，型別為 `retrieval`，查詢結果的內容與本 change 之前相同

#### Scenario: 移除部件自下次發佈生效
- **WHEN** 一個含兩個部件的 artifact 發佈後，宣告改為只有一個部件，再發佈一次
- **THEN** 新版本只有一個部件；以 `name@<第一版>` 鎖定的取用方仍看到兩個部件

### Requirement: 內容由 Compose plugin 以容器的 record type 交出
四種型別的內容 SHALL 由 Compose plugin 以現有的 `StageResult` 回傳下列 record type 交出：`core/chunk@0`（`retrieval`）、`core/row@0`（`rdb`）、`core/file@0`（`files`）、`core/graph.node@0` 與 `core/graph.edge@0`（`graph`）。框架 SHALL 依 `kmp.types` 的 schema 驗證這些 type，不符者不提交並記 error `payload_schema`。平台 SHALL 在發佈時把 record 寫進部件的容器；plugin MUST NOT 需要連任何儲存。服務型 plugin 經 `POST /run` 回傳的 record SHALL 以同樣方式處理。payload 最上層的 `part`、`refs` 與 `core/chunk@0`、`core/row@0` 的 `key` SHALL 為平台保留鍵；除此之外平台 MUST NOT 規定 `values`、`props` 與 `core/chunk@0` 中 `text` 以外各鍵的內容。（保留鍵為提案，待需求方確認：Q6、Q8。）

#### Scenario: 行程內與服務型的 composer 交出相同的 graph
- **WHEN** 同一個測試用 graph composer 一次以行程內 plugin、一次以服務型 plugin 執行，並各自發佈
- **THEN** 兩個版本的 `nodes`、`edges` 的列（不含 `rid`）相同

#### Scenario: 表名不合規
- **WHEN** 一筆 `core/row@0` 的 `table` 為 `Items; drop`
- **THEN** 該筆不提交，處理單位的檢查結果有 `payload_schema`

### Requirement: 紀錄對到部件
一個部件 SHALL 取其 composer 現行、`active`、屬於該型別之 record type 的紀錄；部件宣告了 `label` 時 SHALL 只取 payload 的 `part` 等於該標籤的紀錄，沒有 `label` 時 SHALL 只取不帶 `part` 的紀錄。同一個 artifact 內兩個部件的（composer、型別、`label`）MUST NOT 相同，宣告時拒絕。不同 artifact 的部件 MAY 選到同一批紀錄。（本 requirement 為提案，待需求方確認：Q6、Q7。）

#### Scenario: 以標籤分開兩個檢索索引部件
- **WHEN** 同一個 composer 輸出不帶 `part` 的段落與帶 `part: "summaries"` 的摘要，artifact 宣告 `passages`（無 `label`）與 `summaries`（`label: "summaries"`）
- **THEN** 發佈後 `passages` 只含段落、`summaries` 只含摘要

#### Scenario: 兩個 artifact 共用紀錄
- **WHEN** 兩個 artifact 各宣告一個同 composer、同型別、無 `label` 的部件，一起發佈
- **THEN** 兩個部件的 `rid` 集合相同

### Requirement: 容器的發佈時驗證
發佈 SHALL 在寫入前檢查跨 record 的條件，不符時拒絕整次發佈並列出違反者：`rdb` 同一部件同一表同一欄的非 null 值 JSON 型別須相同；`files` 的 `path` 在同一個部件版本內不得重複，`asset` 須存在；`graph` 每條邊的 `from`、`to` 須有同一個部件內同 `key` 的節點。同一個 `key` 有多筆節點 record 時 SHALL 各自成列，平台 MUST NOT 合併。

#### Scenario: 懸空的邊
- **WHEN** 一條 `core/graph.edge@0` 的 `to` 沒有任何節點使用
- **THEN** 發佈被拒絕，錯誤列出該邊的 record id，所有 artifact 的 `current` 不變

#### Scenario: 欄位型別不一致
- **WHEN** 同一表的 `qty` 欄一筆是整數、一筆是字串
- **THEN** 發佈被拒絕，錯誤指出部件、表名、欄名與兩種型別

### Requirement: 部件間引用的發佈時檢查
成品部件之間 SHALL 可以互相引用；發佈時平台 MUST 在寫入任何位置之前檢查每個引用的目標存在，任一個不存在時 SHALL 拒絕整次發佈、列出違反的引用，且 MUST NOT 建立任何位置或移動任何 `current`（D178 第 (3) 點，已確認）。引用 SHALL 寫在紀錄 payload 最上層的 `refs`：`[{part, key}…]`；鍵 SHALL 為關係圖節點的 `key`、表格列的 `key`、檔案的 `path`、段落的 `key`；關係圖的邊 MUST NOT 帶 `refs`。「存在」SHALL 指：`part` 是同一個 artifact 這次宣告中的部件，且該部件本次要發佈的紀錄中至少一筆的鍵等於 `key`。引用 MUST NOT 跨 artifact。（表示法、鍵、「存在」的條件與不得跨 artifact 為提案，待需求方確認：Q8、Q10。）

#### Scenario: 懸空的引用
- **WHEN** 一筆摘要的 `refs` 指向 `entities` 部件中不存在的鍵 `tool:T-99`
- **THEN** 發佈被拒絕，錯誤列出來源部件、該筆的 record id、目標部件 `entities` 與鍵 `tool:T-99`，沒有建立任何位置，所有 `current` 不變

#### Scenario: 引用不在宣告中的部件
- **WHEN** 一筆紀錄的 `refs` 的 `part` 是另一個 artifact 的部件名，而本 artifact 沒有這個部件
- **THEN** 發佈被拒絕，錯誤列出該引用

#### Scenario: 引用全部存在
- **WHEN** 每個引用的目標部件本次要發佈的紀錄中都有該鍵
- **THEN** 發佈成功，每個部件各有一個新位置，各部件中帶引用的資料保留其 `refs`

### Requirement: 必備欄位
每種型別的每一筆資料 SHALL 帶平台填寫的 `rid`、`classification`、`review`、`state`、`locators`、`lineage`、`lineage_ids`，plugin MUST NOT 能設定這些欄位；另 SHALL 帶取自 payload 的 `key` 與 `refs`（提案，Q8）。`classification` 只原樣記下發佈時 record 的值，平台 MUST NOT 依它做任何控制（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）。`lineage_ids` SHALL 含 `rid`、沿 support 走到的全部上游 record id 與全部來源版本 id。PostgreSQL 的兩種型別 SHALL 把必備欄位放在部件版本 schema 的 `items` 表；Milvus SHALL 放在 entity 上，但 `lineage` 除外：`lineage` SHALL 放在與 collection 同名的 PostgreSQL schema 的 `lineage` 表（D194，需求方 2026-12-18 同意）；檔案目錄 SHALL 放在 `index.json`。Milvus 的一筆超過儲存上限時（`meta` 超過 65,536 位元組、`lineage_ids` 超過 4,096 個、`rid`、`key` 或 `lineage_ids` 的元素超過 512 位元組），平台 SHALL 在寫入前拒絕整次寫入，錯誤 SHALL 說出哪一筆、哪個上限與實際大小，且 MUST NOT 留下位置（D194）。

#### Scenario: 每筆都追得回來源
- **WHEN** `sample-02.pptx` 跑完 pipeline 並發佈一個含四種型別部件的 artifact
- **THEN** 四個部件的容器中每一筆資料的 `lineage_ids` 都含該檔的來源版本 id，且 `rid` 是該 project 中存在的 record

#### Scenario: 上游很多的一筆仍可發佈（D194）
- **WHEN** 檢索索引的一筆有 2,000 筆上游紀錄與 2,000 個來源
- **THEN** 發佈成功，`trace` 回傳的 lineage 與發佈時相同

#### Scenario: 超過儲存上限的一筆在寫入前被拒（D194）
- **WHEN** 檢索索引的一筆的 `meta` 是 65,537 位元組
- **THEN** 寫入被拒，錯誤說出該筆的 `rid`、上限 65,536 與實際大小 65,537，且沒有建立 collection 或 schema

### Requirement: 撤回的套用條件
每種容器 SHALL 能以「`lineage_ids` 與已撤回 id 的集合是否有交集」一個條件排除受撤回影響的資料，對所有未清除的版本（含已鎖定者）與全部部件成立。回傳的 `classification` SHALL 為發佈時記下的值，MUST NOT 依來源目前值重算（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）。撤回的判斷 MUST 依據發佈時記下的 lineage，MUST NOT 依 Compose record 的 `inputs`。撤回 MUST NOT 改寫引用方的 `refs`；目標看不到的引用在取用時拿掉（提案，Q9，見 `access-four-formats`）。

#### Scenario: 撤回一份來源只影響依據它的資料
- **WHEN** 同一個 project 有 `sample-01.pptx` 與 `sample-02.pptx`，發佈後把 `sample-02` 的來源版本寫成 `tombstoned`
- **THEN** 以該條件過濾後，每個部件中依據 `sample-02` 的資料全部被排除，依據 `sample-01` 的資料全部保留，包含鎖定舊版的查詢

#### Scenario: 來源的 classification 改變不影響已發佈的值
- **WHEN** 發佈後把一份來源的 classification 由 C 改為 B
- **THEN** 依據它的資料仍回傳發佈時的值 C，回傳與否不受影響

### Requirement: 安全性撤回的實際刪除
`artifact.erase(project, ids)` SHALL 從該 project 每個未清除版本的全部部件刪除 `lineage_ids` 與 `ids` 有交集的資料，含 Milvus 的 entity、PostgreSQL 的 `items` 與資料表的列、MinIO 的物件，並改寫 `index.json`。

#### Scenario: 刪除後的容器不含內容
- **WHEN** 對一份來源執行 `erase`
- **THEN** 每個部件的所有版本中都查不到 `lineage_ids` 含該來源的資料，`index.json` 不再列出對應的路徑

### Requirement: 同一快照的一起發佈
一個 artifact version SHALL 包含該 artifact 的全部部件，全部取同一個快照，並在同一個交易內移動 `current`。`artifact.publish(project)` SHALL 把該 project 宣告的全部 artifact 從同一個快照一起發佈（跨 artifact 的部分為提案，待需求方確認：Q5）。有待處理的（plugin, 處理單位）時 SHALL 拒絕發佈。寫入完成後快照與開始時不同時 SHALL 刪除這次建立的全部位置並作廢。每個 artifact version SHALL 記 `snapshot`；每個部件版本 SHALL 記型別、`location`、`composer`、`cfg`（逐部件記 composer 與 `cfg` 為提案，Q15）；快照的 `(id, rev)` SHALL 存在 `dp_<key>.snapshots`。

#### Scenario: 一個 artifact 的部件共用快照
- **WHEN** 一個含四種型別部件的 artifact 發佈一次
- **THEN** 四個部件屬於同一個 version、同一個 `snapshot`，`artifact.check` 通過，每筆資料的 `lineage.records` 的 `(id, rev)` 都在該快照中

#### Scenario: 同一 project 的 artifact 一起發佈
- **WHEN** 一個宣告了兩個 artifact 的 project 發佈一次
- **THEN** 兩個新版本的 `snapshot` 相同，兩者的 `current` 在同一個交易內移動

#### Scenario: 還有待處理的單位
- **WHEN** 上傳 `sample-02-v2.pptx` 後尚未執行 pipeline 就發佈
- **THEN** 發佈被拒絕，錯誤列出待處理的單位，沒有任何位置被建立

#### Scenario: 發佈期間有提交
- **WHEN** 寫入容器之後、移動 `current` 之前，有一個處理單位提交了新的輸出
- **THEN** 這次建立的全部部件位置都刪除，各 `current` 不變

### Requirement: 命名與隔離
每個部件版本 SHALL 有自己的位置，以資料管理 project 的 key 開頭：Milvus collection 與 PostgreSQL schema 為 `dp_<key>_<h>`，MinIO 為 bucket `dp-<key>` 下的 `artifacts/<h>/`，其中 `<h>` 為 `sha1(<artifact 名稱>@<version>/<部件名>)` 前 10 碼（提案，Q17）。Access layer SHALL 只經 `control.artifact_part_versions.location` 找到位置。消費端 MUST NOT 直接連線三個服務。

#### Scenario: 兩個 project 的位置不重疊
- **WHEN** 兩個 project 各發佈一個含四種型別部件的 artifact
- **THEN** 每個位置的名稱都以各自 project 的 key 開頭，沒有任何位置同時含兩個 project 的 `rid`

#### Scenario: 同一版本的兩個部件位置不同
- **WHEN** 一個 artifact 的兩個 `retrieval` 部件一起發佈
- **THEN** 兩者是不同的 collection，`<h>` 分別由各自的部件名算出

### Requirement: 舊版清除
`artifact.purge(name, version)` SHALL 刪除該版本全部部件的位置並記 `purged_at`，MUST 拒絕清除 `current`。已清除的版本對有 grant 的呼叫者 SHALL 回 `purged`。

#### Scenario: 清除舊版
- **WHEN** 一個含兩個部件的 artifact 發佈兩次後清除第一個版本
- **THEN** 該版本每個部件的 collection、schema 或前綴都不存在，`name@<第一個版本>` 的查詢回 `purged`，跟隨 `current` 的查詢不受影響

#### Scenario: 不能清除現行版本
- **WHEN** 對 `current` 呼叫 `purge`
- **THEN** 被拒絕，位置仍在
