## Context

第 5 節定義了 artifact 的意義：`artifact = f(知識快照, 格式)`，格式 = 消費端如何取用；不論格式都須可追溯、可重建、帶 acl 與審核狀態、有版本、可撤回、單向。5.1 規定 `artifact version = (knowledge snapshot, composer@version, cfg)`、發佈即移動 `current`、收緊立即及於所有版本（D79、D83）。6.1 規定 Compose 止於格式化輸出，載入 serving store 屬 access layer（D46）。

現況（`docs/data-model/data-model.md`）：

- 只有一種格式。`core.compose.chunks`（`unit_of_work: project`）把每個 Densify 單元變成一筆 `core/chunk@0`（`{text, unit}`，沒有 schema），`artifact.publish` 讀 Compose 的現行、`active` 的 chunk，建一個 Milvus collection `dp_<key>_<sha1(name@version) 前 10 碼>`：`id`、`text`（`chinese` analyzer，BM25 函式產生 `sparse`）、選填的 `dense`、`meta`（envelope 與 lineage）。`control.artifact_versions` 只存 `name`、`version`、`collection`、`at`、`embed_model`。
- Compose 的輸入只有上一個有 plugin 的階段的輸出（`pipeline._inputs`），目前是 Densify 的 `core/unit.page@0` 與 `core/unit.fact@0`。內建 plugin 沒有任何一個產生表、檔案或圖的內容；Cluster、Synthesize 沒有 plugin。
- 撤回沒有實作：`state` 只寫 `active`，`withdraw` 屬 M3。A1 1.6 第 2 點規定撤回沿 `inputs` 向下游傳播。
- 審核沒有實作：envelope 的 `review` 一律 `auto-passed`（`review-before-publish` 提案中）。
- Access layer 只實作 `query`（切塊集的 `{"text", "top_k"}`）與 `trace`；A1 7.3 第 2 點寫「`request` 的內容依 artifact 格式而定」，只定義了切塊集。

需求方的決定：四種格式只落在 MinIO、PostgreSQL、Milvus（D162）；四種格式由 agent 取用資料的方式定義；消費端一律經 access layer（D163）；四種格式的內容都由 data owner 的 Compose 決定，平台提供儲存（D164）。

外部行為的依據（2026-12-09 查官方文件）：

- Milvus 2.5 起內建全文檢索：`VARCHAR` 欄位 `enable_analyzer=True`，以 `FunctionType.BM25` 函式產生 `SPARSE_FLOAT_VECTOR`，索引 `SPARSE_INVERTED_INDEX`、metric `BM25`；可與稠密向量做混合檢索；稀疏欄位不能放在 `output_fields`。內建 `chinese` analyzer 為 jieba 斷詞加 `cnalphanumonly` 過濾。Repo 用 `milvusdb/milvus:v2.6.27`、`pymilvus` 3.0.4，`artifact.py` 已照此建立。
- Milvus 的過濾式支援 `ARRAY_CONTAINS_ANY(欄位, [值…])`，可用於 query 與 search。能否以 `not` 否定、能否用在 `hybrid_search` 的 `AnnSearchRequest`，文件沒寫，**不確定**，列為任務 2.1 的檢驗。
- Milvus 的刪除是邏輯刪除，實體資料在背景 compaction 時才清掉（官方部落格，2022，針對 2.0；目前版本的細節**未確認**）。
- PostgreSQL 14 起有 `WITH RECURSIVE … CYCLE` 與 `SEARCH`；repo 用 `postgres:16`。識別字上限 63 bytes，超過會被截斷而不是報錯。
- MinIO：開了 versioning 的 bucket，不指定版本的刪除只加 delete marker，指定版本才永久刪除；repo 建 bucket 時沒有開 versioning。另：MinIO 社群版 2025-12 進入維護模式、2025-10 起不再發布官方映像（第三方來源），`deploy/compose.yaml` 用 `minio/minio:latest`，記在 Risks。

## Goals / Non-Goals

**Goals:**
- 四種格式用同一個形狀：平台定義容器、record type、必備欄位與驗證；內容由 Compose plugin 決定。
- 每一筆資料都能回指上游、帶審核狀態，撤回能在每種容器內以同一個條件排除。
- 同一次發佈的各格式來自同一個知識快照，並在機制上檢查。
- 補上 control plane 缺的 `snapshot`、`composer`、`cfg`。

**Non-Goals:**
- 平台定義任何格式的內容；RDB 與檔案系統的內建預設 composer（見 3）。
- Access layer 的 RDB、檔案系統、graph 操作與 Discover 的實作（D166 已確認，另立 change）。
- `withdraw` 本身（M3）；保留期限的自動清除與鎖定者通知；handling rules（D101；D177 之後不再有依等級的處理規則）。

## Decisions

### 1. 四種格式、服務與 agent 的取用操作（D162 已確認）

格式由 agent 取用資料的方式定義（需求方原話「是的 我是從agent調用資料的方式定義出這4種資料格式的」）。每種格式對應 access layer 的一種 Query（第 6 節的五個抽象操作之一；A1 7.3 的 `query(artifacts, request)` 依格式解讀 `request`），也是 agent template 第 4 項 access client 要包裝成 tool 的對象（第 7 節 Phase 1 的 MCP tool 定義）。（2026-12-09：agent template 與第 7 節改由另一個團隊開發，不在本平台範圍，D173；工具定義由誰做待確認。）

| 格式 | 取用方式 | 服務 | Access layer 的操作 | 現況 |
|---|---|---|---|---|
| `retrieval` 檢索索引 | 相似度與關鍵字檢索 | Milvus | `query`，`{"text", "top_k"}` | 有（`access.query`、A1 7.3 第 2 點） |
| `rdb` | 下條件查詢 | PostgreSQL | 依欄位篩選、聚合 | **缺**：A1 只定義切塊集的 `request` |
| `files` 檔案系統 | 逐層瀏覽閱讀 | MinIO | 列目錄、讀檔 | **缺**：第 6 節 Serving 寫「OKF → 瀏覽與閱讀」，A1 與程式都沒有 |
| `graph` | 沿關係遍歷 | PostgreSQL | 依種類與屬性找節點、沿邊遍歷 | **缺**：第 6 節 Serving 寫「Graph → 遍歷」，A1 與程式都沒有 |

另兩個缺口：內容由 data owner 自訂之後，agent 要先知道一個 artifact 的形狀（有哪些表與欄位、哪些節點與邊的種類、目錄結構）才能下查詢，這是 Discover 的工作，A1 7.3 只有簽名；第 7 節 Phase 1 的 MCP tool 定義尚未寫，四種操作各需一個 tool（D173 後是否由本平台交付待確認）。本 change 只定義容器端讓這些操作可以安全實作的條件（4、5、D166），不設計操作本身。

Graph 放 PostgreSQL：Milvus 與 MinIO 都不能表達節點與邊並遍歷。選項：(a) 另起圖資料庫；(b) PostgreSQL 的圖擴充套件；(c) 一般的表加 `WITH RECURSIVE`。選 (c)：(a) 違反 D162；(b) 多一個跟著 PostgreSQL 升版的元件，而取用只開固定操作（D166），用不到圖查詢語言。代價：多跳查詢的效能不如圖資料庫，以遍歷深度上限控制。

### 2. 同一個形狀：Compose plugin 交出容器的 record，平台寫入（D164 已確認；寫入方式由設計者決定）

沿用現有契約：Compose plugin（行程內或 `host-plugin-services` 的服務型）照常回傳 `StageResult`，輸出容器的 record type；框架照常配發 id、算 lineage、acl、version、驗證 schema 並提交；發佈時平台把 record 寫進容器。與現在 `compose_chunks` 的 chunk 由平台發佈到 Milvus 相同。Plugin 不連任何儲存（A1 5.2 本來就禁止）。服務型 plugin 經 `POST /run` 回傳的 `StageResult` 走同一條路，不需要新的協定。

| 容器 | record type | payload（平台規定的部分） | 自訂的部分 |
|---|---|---|---|
| `retrieval` | `core/chunk@0` | `text`（必填字串） | 其他鍵，原樣成為 envelope 的 `content` |
| `rdb` | `core/row@0` | `table`（識別字）、`values`（物件） | 表名、欄名、值 |
| `files` | `core/file@0` | `path`（相對路徑）、`media_type`；`text` 或 `asset` 二擇一 | 路徑與內容 |
| `graph` | `core/graph.node@0` | `key`、`kind`（必填字串）、`props`（選填物件） | 種類、屬性、key 的命名 |
| | `core/graph.edge@0` | `from`、`to`（節點的 `key`）、`kind`、`props` | 同上 |

選項：(a) plugin 回傳 record、平台寫入；(b) 平台給 plugin 一個可寫的儲存 handle。選 (a)：(b) 違反 A1 5.2 的無副作用與 D46，且寫進去的東西沒有 id、lineage、acl，撤回與追溯都做不到；服務型 plugin 也要因此連回平台（`host-plugin-services` 刻意避免）。

各容器的驗證（不符的 record 不提交，記 error `payload_schema`；跨 record 的條件在發佈時檢查，不符則拒絕發佈並列出）：

- **共通**：payload 頂層不得有位置鍵（`kmp.types.POSITION_KEYS`，與其他共用 type 相同）。自訂部分（`values`、`props`、`content` 的其他鍵）不檢查：位置寫進去會使插頁後的審核對不回（A1 1.2 第 2 點），後果由 data owner 承擔。
- **rdb**：`table` 與 `values` 的鍵須符合 `^[a-z][a-z0-9_]{0,47}$`，`table` 不得為 `items`、欄名不得為 `rid`。發佈時同一個表的同一欄，所有非 null 值的 JSON 型別須相同（字串 → `text`、整數 → `bigint`、其他數字 → `double precision`、布林 → `boolean`、物件或陣列 → `jsonb`），否則拒絕發佈。表與欄由 record 推得，不另外宣告：manifest 是 A1 的契約，加欄位要走 spec 變更。
- **files**：`path` 為以 `/` 分隔的相對路徑，每段不得為空、`.`、`..`，不得以 `/` 開頭，總長 ≤ 512；同一個版本內不得重複（發佈時檢查）。`index.json` 保留給平台。`asset` 須是該 project 已存在的 `assets/<sha256>`。
- **graph**：發佈時每條邊的 `from`、`to` 都要有同 `key` 的節點。同一個 `key` 可以有多筆節點 record（例如兩份文件各自提到同一台機台），各自一列、各自帶 lineage；平台不合併 `props`。

用 `key` 而不是 record id 連邊：id 是提交時才由框架配發（A1 1.1 第 1 點），plugin 在同一次回傳中無法引用自己其他輸出的 id。

### 3. 內建預設（設計者決定）

`core.compose.chunks` 不變，是檢索索引的內建預設；它的輸出 `{text, unit}` 已符合 `core/chunk@0`。RDB、檔案系統、graph 不提供內建 composer。

選項：(a) 為 RDB（文件、單元、頁的表）與檔案系統（一頁一個 Markdown 加索引）各寫一個內建預設 composer；(b) 不寫。選 (b)，較簡單：以目前 Compose 讀得到的 record（頁單元與原子事實），這兩種預設的內容與切塊集幾乎相同，不提供新的取用價值；真正有用的內容（文件中的表格、依主題的目錄）需要 Compose 目前讀不到的資料（儲存格在 Extract、主題在尚未實作的 Cluster）。驗收用 `tests/plugins/` 下的小 plugin。

### 4. 必備欄位（四種容器共通）

每一筆（Milvus 的 entity、PostgreSQL 的列、`index.json` 的項目）帶：

| 欄位 | 內容 |
|---|---|
| `rid` | 產生這筆資料的 record 的 id |
| `classification` | 發佈時該 record 的 `acl.classification`，原樣記下；暫定保留為資料負責人自填的標籤，平台不解讀（D177 解讀，待確認；另一選項是整個移除）。實作現況：程式仍計算，待後續移除或改為純標籤 |
| `review` | 發佈時的審核狀態（目前固定 `auto-passed`） |
| `state` | 發佈時的 `state`（`active`、`stale`） |
| `locators` | 該 record 的 `lineage.locators` |
| `lineage` | `{records: [{id, type, rev}], sources: [{source, locator}]}`，與現在的 `meta.lineage` 相同（D109） |
| `lineage_ids` | 字串陣列：`rid`、沿 support 走到的全部上游 record id、全部來源版本 id |
| `retained` | 選填，同 envelope（D136） |

位置：PostgreSQL 的兩種容器放在每個版本 schema 的 `items` 表，資料表以 `rid` 關聯；Milvus 放在 entity 上（`meta` 之外加一個 `lineage_ids` 陣列欄位）；檔案系統放在 `index.json`。這些欄位全由平台填，plugin 無法設定，所以不論內容怎麼定，每一筆資料都可回指上游、帶審核狀態、可撤回。

`lineage_ids` 讓 access layer 只要知道「已撤回的 id」，就能在每種服務內以一個條件排除受影響的資料，不必沿 lineage 回到資料管理端，也不必知道內容的結構。

### 5. 撤回：一律經 access layer（D163 已確認）

需求方原話「一律經過存取層」。查詢時 access layer：

1. 取該 project 已撤回的 id：`dp_<key>.records` 中每個 id 最新的 rev 為 `tombstoned` 者（隱藏集合）。
2. 在容器內排除 `lineage_ids` 與隱藏集合有交集的資料：PostgreSQL `not (lineage_ids && 隱藏集合)`（透過 `items`）；Milvus 過濾式 `not ARRAY_CONTAINS_ANY(lineage_ids, […])`；檔案系統在讀 `index.json` 後於程式中排除。
3. ~~回傳的 `classification` 取發佈時的值與 `lineage.sources` 各來源版本目前的 classification 中最高者（只升不降，D79）。~~ 已移除（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）：回傳發佈時記下的值，不重算。

依據是發佈時記下的 lineage，不是 A1 1.6 第 2 點的「沿 `inputs` 傳播」：`unit_of_work: project` 的 Compose，每筆輸出的 `inputs` 是整個 project，沿 `inputs` 傳播會使撤回一份文件就撤回整個 artifact（與 design-notes 第 12 節第 12 點的 classification 問題同源；該問題因 D177 不再有後果）。

被放棄的選項（消費端直接連服務）的後果記在 D163：權限要在三個服務各做一份，且表達不了「部分內容已撤回」；撤回要改寫每個版本的實體資料才生效，Milvus 還要等 compaction；audit、不洩漏存在性、審核狀態過濾都沒有地方做；D116 已知同一個資料庫帳號讀得到全部 schema。

**安全性撤回另需實際刪除**：A1 1.6 規定安全性撤回須清除 payload，發佈出去的副本同樣含內容。`artifact.erase(project, ids)` 對該 project 每個未清除的版本刪掉 `lineage_ids` 與 `ids` 有交集的資料（Milvus 以過濾式刪除、PostgreSQL 刪 `items` 與資料表的列、MinIO 刪物件並改寫 `index.json`）。這是「版本不可變」唯一的例外，與 A1 1.5 第 1 點的例外相同。

### 6. 取用只開固定操作（D166 已確認）

需求方於 2026-12-09 看過下列建議後回覆，原話：「好 下一步」。所以三者皆採 (a)：RDB 結構化查詢、檔案系統列目錄與讀檔、graph 查找與有深度上限的遍歷；檢索維持 `{text, top_k}`。

內容由 data owner 自訂之後，access layer 不知道內容的意義，但知道容器的結構：表與欄位是平台自己建的、節點與邊的表是固定的、檔案在 `index.json`。撤回、審核狀態靠第 4 節的必備欄位強制；權限靠 grant（D177 之後不再有等級）。剩下的問題是：消費端能送什麼查詢。

**RDB**：

| 選項 | 後果 |
|---|---|
| (a) 結構化查詢：`{table, select, where: [[欄, 運算子, 值]…], group_by, aggregate, order_by, limit}`，名稱以版本 schema 的實際欄位驗證、值一律以參數帶入，平台在聚合**之前**加上撤回與審核狀態的過濾 | 撤回在聚合前生效；聚合結果的參與列可在同一個查詢中得知（供出處）；表達力有限（無 join、無子查詢） |
| (b) 任意唯讀 SQL，以 row-level security 與每次請求的設定套用過濾 | 表達力最大；回傳結果無從得知是哪些列參與，出處只能指向全部可見列；資源濫用與錯誤訊息的旁路要另外防；RLS 的做法尚未查證 |
| (c) 只回傳整列，由 agent 自己篩選聚合 | 最簡單；資料量大時不可行，且超出 agent 需要的內容也被交付 |

建議 (a)，先不含 join；需要時以 data owner 在 Compose 就寫好的寬表代替。

**檔案系統**：(a) `list(prefix)` 與 `read(path)` 兩個操作，目錄由可見的路徑推得，看不到的檔案連路徑都不出現；(b) 發給消費端 MinIO 的預簽名網址。建議 (a)：(b) 的網址在到期前不受撤回與 grant 撤銷影響，audit 也只記到發網址的那一刻。已知限制：可見檔案的內容裡若提到被撤回的檔名，平台無法得知。

**Graph**：(a) `match`（依 `kind` 與 `props` 包含查找）與 `traverse`（起點、方向、邊的種類、深度上限），遞迴中排除隱藏的邊與節點列，不會經過已撤回的元素走到別處；(b) 任意圖查詢語言。建議 (a)：(b) 需要擴充套件（違反 1），且與 RDB (b) 同樣算不出結果的參與者（出處）。

**檢索索引**：維持現有的 `{text, top_k}`，撤回在 Milvus 的過濾式中套用。

### 7. 一個 artifact 一種格式；一次發佈帶齊（D165 已確認）

需求方於 2026-12-09 看過下列建議後回覆，原話：「好 下一步」。所以採 (b)。

第 5 節 `artifact = f(知識快照, 格式)`、A1 第 6 節的 artifact version 只有一個 `composer`、grant 的對象是 artifact（D52、D83）：都假設一個 artifact 一種格式，沒有行不通的地方，不改。

新增宣告：`artifact.define(project, name, *, format, composer)`，記在 `control.artifacts`；`name` 為 `<project>/<自訂>`。`<project>/chunks` 視為已宣告（`retrieval`、`core.compose.chunks`），維持 A1 6 第 3 點。一個 composer 可以同時輸出多種容器的 record，各宣告一個 artifact；發佈時取該 composer 輸出中屬於該格式的 type。

選項：(a) 各 artifact 各自發佈；(b) 一次發佈把該 project 宣告過的全部 artifact 從同一個快照一起發佈，`current` 在同一個交易內移動。建議 (b)：(a) 之下各格式的 `current` 可以來自不同快照，同時跟隨兩種格式的消費端會看到互相矛盾的內容（第 5 節）。代價：一種格式寫入失敗，整次不生效。

### 8. 快照與一致性（設計者決定）

**快照**：資料管理 project 在某一時點全部現行 record 的 `(id, rev)` 集合。快照 id = `s_` 加上排序後 `id@rev` 的 sha256 前 16 碼，內容存在 `dp_<key>.snapshots(snapshot, id, rev)`。只存 id 與 rev：舊 rev 本來就保留（A1 1.5），憑它就能重建。審核實作後，快照另需記審核紀錄的位置，由 `review-before-publish` 補上。

**發佈**（`artifact.publish(project)`）：

1. `pipeline.pending(project)` 不為空時拒絕，回報待處理的（plugin, 處理單位）。全部 `ok` 表示每個 composer 的輸入指紋都等於目前的上游。
2. 算快照 S1。
3. 對每個宣告的 artifact，讀其 composer 現行、`active`、屬於該格式的 record，做發佈時的驗證（2），寫進新的位置。
4. 再算快照 S2；S2 ≠ S1 時刪掉這次建的全部位置，整次作廢。
5. 同一個 PostgreSQL 交易內寫入各 artifact 的 version（`location`、`snapshot`、`composer`、`cfg`）並移動 `current`。

**檢查**：`artifact.check(version_refs)` 確認各版本的 `snapshot` 相同，且每筆資料的 `lineage.records` 的 `(id, rev)` 都在快照中。內容由 data owner 決定，平台不解讀，所以只能保證各格式「取材自同一個快照」；不同格式在語意上是否矛盾（例如 graph 的屬性與 chunk 的文字），由 data owner 負責。

選項：發佈期間鎖住提交／事後比對。選事後比對：不需要新的鎖；代價是碰上提交時要重做一次。

### 9. 命名與隔離（沿用現有規則）

`<key>` 為資料管理 project 名稱的 sha1 前 12 碼，`<h>` 為 `sha1(<artifact 名稱>@<version>)` 前 10 碼（現有 collection 的規則）。

| | Milvus | PostgreSQL | MinIO |
|---|---|---|---|
| project | collection 名稱前綴 `dp_<key>_` | 工作區 schema `dp_<key>`（既有） | bucket `dp-<key>`（既有） |
| artifact version | collection `dp_<key>_<h>`（既有） | schema `dp_<key>_<h>`；RDB 的表 `t_<table>`，graph 的表 `nodes`、`edges`，兩者都有 `items` | 前綴 `artifacts/<h>/`，內含 `index.json` 與各 `path` |

名稱在 63 bytes 內（schema 26 字元、表名最長 50）。所有位置以 project 的 key 開頭，D73 照舊。`control.artifact_versions.location` 存完整位置；access layer 只經它找資料。檔案系統的 `asset` 在發佈時複製到版本前綴下，使版本可獨立清除。

### 10. Control plane 的變更

| 表 | 變更 |
|---|---|
| `control.artifacts` | 加 `format`（`retrieval`、`rdb`、`files`、`graph`）、`composer`；既有列補 `retrieval`、`core.compose.chunks` |
| `control.artifact_versions` | `collection` 改名 `location`；加 `snapshot`、`composer`（`{plugin, plugin_version}`）、`cfg`（發佈時該 composer 生效的設定）、`purged_at` |
| `dp_<key>.snapshots` | 新表：`snapshot`、`id`、`rev`，主鍵 `(snapshot, id)` |

補上 `docs/data-model/data-model.md` 第 13 節第 10 點。`embed_model` 保留，只對 `retrieval` 有值。

### 11. 舊版的保留與清除

`artifact.purge(name, version)`：拒絕清除 `current`；刪除該版本的位置（Milvus `drop_collection`、PostgreSQL `drop schema … cascade`、MinIO 刪除前綴下的物件），記 `purged_at`。已清除的版本對有 grant 的呼叫者回 `purged`，與「不存在」區分。保留期限與「有人鎖定時先通知」（5.1）先不做：平台目前不知道誰鎖定了哪個版本。快照的列在沒有未清除的版本引用時一併刪除。

### 12. 與 `host-plugin-services` 的相容性

回傳路徑相容：容器 record 就是 `StageResult.outputs` 的 `Draft`，服務型 plugin 不需要改協定。需要注意的三點：

- `unit_of_work: project` 的 Compose，`POST /run` 的請求帶整個 project 的 reviewed view（加上 `prev`，即上次的全部輸出），大小與 project 成正比；該 change 原本只量過 document 單位，已在它的 design 第 1 節與 Risks 註明，並加了 tasks 3.5 量 project 單位的請求大小；本 change 的任務 5.4 也記下該次請求的大小。不設計新機制，量到太大時由該 change 改成分段或回呼。
- ~~D158 的等級上限以處理單位的請求中最高者判斷，project 單位的 Compose 只要有一份高於上限的文件就整個不送出~~：因 D177 不再是問題，`host-plugin-services` 已移除等級上限。現在服務型 composer 收到整個 project 的內容，送不送只看該 project 是否啟用這個服務（規劃者建議由資料負責人在啟用時決定，待確認，見 `design-notes.html` 第 12 節「D177 後續：送往服務與外部 model 的把關」）。
- `core/` namespace 保留給平台（A1 第 2 節），服務型 plugin 輸出 `core/row@0` 等是「使用」core type，不是註冊，與 `compose_chunks` 輸出 `core/chunk@0` 相同，不衝突。

## Risks / Trade-offs

- [Milvus 的刪除要等 compaction 才實際清除，安全性撤回後資料仍在磁碟上一段時間] → 任務 6.2 量測；必要時對受影響的版本從快照重建 collection 並丟掉舊的。
- [`lineage_ids` 隨上游元素數成長；Milvus 陣列欄位有容量上限] → 任務 2.1 量 `sample-02` 的最大值；超過時改存來源版本 id 加 Densify 單元 id。
- [每次查詢多讀一次隱藏集合] → 每個 project 一個查詢，集合通常很小。
- [事後比對在 pipeline 持續提交時會一直作廢] → 發佈由 Dagster 安排在 pipeline 空閒時。（2026-12-09 架構審查加註：這句與 D113「發佈是 project 的明確動作、不自動觸發」不一致，`run-on-dagster` 也沒有發佈；建議刪去、改為「發佈維持人工觸發，作廢時回報並由人重試」，待需求方決定，見 `design-notes.html` 第 12 節「架構審查（2026-12-09）」 第 10 項。）
- [內容自訂，agent 無法事先知道形狀] → 依賴 Discover（缺口，見 1）。
- [原列：`unit_of_work: project` 的 classification 取整個 project 的最高者] → 因 D177 不再是問題：classification 不再用於任何控制，四種容器只原樣記下。
- [沒有等級之後，一個 artifact 只能整體授權] → 同一個 project 內有不同開放範圍的內容時，規劃者建議由 data owner 拆成不同 artifact（不同的 Compose 輸出）、各自簽核 grant；待需求方確認，見 `design-notes.html` 第 12 節「D177 後續：同一 project 內不同開放範圍」。
- [RDB 的欄型別由值推得，data owner 換了值的型別會使發佈失敗] → 錯誤訊息指出表、欄與兩種型別；這是刻意的，比靜默轉型安全。
- [MinIO 社群版已停止發布官方映像] → 與本設計無關，影響部署；另行決定映像來源。
- [發佈跨三個儲存，不是原子的（2026-12-09 架構審查）] 現行 `artifact.publish` 先建 Milvus collection 並寫入，才開 PostgreSQL 交易寫版本；行程在中間死掉時留下沒有任何紀錄指向的 collection，安全性撤回（`artifact.erase` 依 `artifact_versions` 找版本）清不到它。本設計多了 PostgreSQL schema 與 MinIO 前綴，同樣的問題擴大到三個儲存；第 8 節「快照不同就刪掉這次建的位置」只處理行程還活著的情況。→ 建議：寫入任何位置前先在 `control.publish_attempts` 登記（版本、位置、時間），成功後標完成；另有清理函式刪掉逾時未完成者的位置。待需求方決定，見 `design-notes.html` 第 12 節「架構審查（2026-12-09）」 第 4 項。
- [同時發佈撞號（2026-12-09 架構審查）] 版本號是「已有版本數加 1」，兩次同時發佈算出同一個號，後者在寫版本時主鍵衝突，留下已建好的位置。→ 與上一項一起處理（登記時取號）。

## Migration Plan

1. 加欄位與表；既有 `artifacts` 補 `retrieval`、`core.compose.chunks`；既有版本的 `snapshot`、`composer`、`cfg` 留空（發佈時沒有記，無法補）。
2. `collection` 改名 `location`，`artifact.resolve`、`access`、`trace` 改讀 `location`。
3. 既有 collection 沒有 `lineage_ids`：撤回過濾對它們改在程式中排除，或重新發佈。

回復：刪除新增的欄位與表、把 `location` 改回 `collection`；新格式的位置以 `purge` 清掉。

## Open Questions

- Milvus 的 `not ARRAY_CONTAINS_ANY` 能否用於 `hybrid_search`（任務 2.1）。
- 撤回沿 `lineage_ids` 過濾（D163）之後，A1 1.6 第 2 點「沿 `inputs` 向下游傳播」對 pipeline 內的 record 是否改為沿 support、以 project 為單位的階段改為「標為待重跑」：見 `design-notes.html` 第 12 節「架構審查（2026-12-09）」 第 1 項。
- 安全性撤回要清的內容副本清單（`call_cache`、MinIO 來源與 assets、舊 rev、失敗發佈留下的位置、`access_log.request`、備份、已送進外部服務的副本）：見同一節第 5 項。
- Discover 要回傳多少形狀資訊（表與欄、節點與邊的種類、目錄），以及四種操作的 MCP tool 定義：屬 access layer 與 agent 標準化 Phase 1，另立 change（`access-four-formats`；agent 標準化已隨 D173 劃出範圍，工具定義由誰做待確認）。
