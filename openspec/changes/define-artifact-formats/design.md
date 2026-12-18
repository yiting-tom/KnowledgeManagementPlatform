## Context

> **2026-12-10 範圍變更（D178）**：需求方決定四種格式是 artifact 的**基本型別**，一個 artifact 由若干**成品部件**（契約與程式寫 `part`；「部件」一詞在 Extract 另有意義，見 Q19）組成，例如 GraphRAG ＝ 關係圖＋表格＋檢索索引。原話：「那跟我想像的不一樣 我原本想把這4個當成artifact meta types 所有artifacts都是這四種的組合 例如graphrag 就會有graph+table+embedding index」。本設計依此改寫，主要在第 2、4、5、7–11 節與新增的第 13 節。
>
> 狀態分三種，各節以此標示：
> - **已確認、未實作**：方向本身與 D178 第 (1)–(4) 點（需求方 2026-12-10，原話：「好 都按照你的建議」）：(1) 一個 artifact 內同一型別可以有多個部件，各有名稱；(2) grant 只到 artifact，不到部件，要給不同對象不同範圍就拆成不同 artifact；(3) 部件之間可以互相引用，發佈時由平台檢查引用存在，不合格整次不上架；(4) 不做成品樣板，資料負責人直接宣告部件清單。
> - **提案，待需求方確認**：D178 的待確認點 Q5–Q19（`docs/archive/composite-artifact-impact.md` 第 5 節；`design-notes.html` 第 12 節「D178 的待確認點」）與依它們寫出的細節。下文以「（Qn）」標出所依據的問題，寫的是規劃者的建議。
> - 其餘決定的既有狀態不變（D162–D166 已確認；D167 的各項細節仍為提案）。
>
> 文件中「格式」一詞凡指 artifact 本身的，現在都指「部件的型別」；識別字沿用 `retrieval`、`rdb`、`files`、`graph`。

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
- 四種部件型別用同一個形狀：平台定義容器、record type、必備欄位與驗證；內容由 Compose plugin 決定。
- 一個 artifact 由資料負責人宣告的若干部件組成；部件之間的引用在發佈時由平台檢查（D178，已確認）。
- 每一筆資料都能回指上游、帶審核狀態，撤回能在每種容器內以同一個條件排除。
- 同一個 artifact 的全部部件來自同一個知識快照，並在機制上檢查。
- 補上 control plane 缺的 `snapshot`、`composer`、`cfg`（逐部件記）。

**Non-Goals:**
- 成品樣板（graphrag、一般 RAG 這類具名組合；D178 第 (4) 點，已確認不做）。
- 平台定義任何型別的內容；RDB 與檔案系統的內建預設 composer（見 3）。
- Access layer 的 RDB、檔案系統、graph 操作與 Discover 的實作（D166 已確認，另立 change）。
- `withdraw` 本身（M3）；保留期限的自動清除與鎖定者通知；handling rules（D101；D177 之後不再有依等級的處理規則）。

## Decisions

### 1. 四種部件型別、服務與 agent 的取用操作（D162 已確認；D178 改稱部件型別）

下表原以「格式」稱呼；D178 之後是成品部件的型別，每種型別對應的服務與取用方式不變。一個 artifact 可以含多種型別的部件，取用時請求要指定部件（`access-four-formats`）。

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
| `retrieval` | `core/chunk@0` | `text`（必填字串）；`key`（選填字串，提案，Q8） | 其他鍵，原樣成為 envelope 的 `content` |
| `rdb` | `core/row@0` | `table`（識別字）、`values`（物件）；`key`（選填字串，提案，Q8） | 表名、欄名、值 |
| `files` | `core/file@0` | `path`（相對路徑）、`media_type`；`text` 或 `asset` 二擇一 | 路徑與內容 |
| `graph` | `core/graph.node@0` | `key`、`kind`（必填字串）、`props`（選填物件） | 種類、屬性、key 的命名 |
| | `core/graph.edge@0` | `from`、`to`（節點的 `key`）、`kind`、`props` | 同上 |

選項：(a) plugin 回傳 record、平台寫入；(b) 平台給 plugin 一個可寫的儲存 handle。選 (a)：(b) 違反 A1 5.2 的無副作用與 D46，且寫進去的東西沒有 id、lineage、acl，撤回與追溯都做不到；服務型 plugin 也要因此連回平台（`host-plugin-services` 刻意避免）。

**平台保留鍵（提案，Q6、Q8）**：四種型別的 payload 最上層另有兩個平台保留、選填的鍵：

- `part`（字串）：部件標籤，用於把紀錄對到宣告了同一標籤的部件（見下）。
- `refs`（陣列）：部件間引用，`[{"part": <部件名>, "key": <鍵>}…]`（第 13 節）。`core/graph.edge@0` 不帶 `refs`：邊本身就是部件內的引用。

保留 `part`、`refs`、`key` 會改變「`core/chunk@0` 中 `text` 以外的鍵自訂」的範圍；目前唯一的輸出 `{text, unit}` 不受影響，`core/chunk@0` 為 alpha。另一個做法是放在 record 層（`Draft` 加欄位），要改 A1 5.3 的回傳介面與服務型 plugin 的協定，成本較高，不採用。

**紀錄怎麼對到部件（提案，Q6、Q7）**：同一型別可以有多個部件（D178 第 (1) 點，已確認）之後，record type 不足以決定寫進哪個部件。一個部件取「其 composer 現行、`active`、屬於該型別的 record type 的紀錄」：

| 型別 | 紀錄類型 |
|---|---|
| `retrieval` | `core/chunk@0` |
| `rdb` | `core/row@0` |
| `files` | `core/file@0` |
| `graph` | `core/graph.node@0`、`core/graph.edge@0` |

部件宣告了 `label` 時，只取 payload 的 `part` 等於該標籤的紀錄；沒有 `label` 時，只取不帶 `part` 的紀錄。同一個 artifact 內兩個部件的（composer、型別、`label`）不得相同，宣告時拒絕。不同 artifact 的部件可以選到同一批紀錄（Q7，用於拆範圍，見第 7 節）。選項：(a) 上述做法；(b) 紀錄一律帶 `part`；(c) 一個 composer 對一種型別只能餵一個部件。建議 (a)：既有的 `core.compose.chunks` 不用改；(b) 要改所有 composer；(c) 同一個 composer 輸出兩種用途的檢索索引時要拆成兩個 plugin。

各容器的驗證（不符的 record 不提交，記 error `payload_schema`；跨 record 的條件在發佈時檢查，不符則拒絕發佈並列出）：

- **共通**：payload 頂層不得有位置鍵（`kmp.types.POSITION_KEYS`，與其他共用 type 相同）。自訂部分（`values`、`props`、`content` 的其他鍵）不檢查：位置寫進去會使插頁後的審核對不回（A1 1.2 第 2 點），後果由 data owner 承擔。
- **rdb**：`table` 與 `values` 的鍵須符合 `^[a-z][a-z0-9_]{0,47}$`，`table` 不得為 `items`、欄名不得為 `rid`。發佈時同一個表的同一欄，所有非 null 值的 JSON 型別須相同（字串 → `text`、整數 → `bigint`、其他數字 → `double precision`、布林 → `boolean`、物件或陣列 → `jsonb`），否則拒絕發佈。表與欄由 record 推得，不另外宣告：manifest 是 A1 的契約，加欄位要走 spec 變更。
- **files**：`path` 為以 `/` 分隔的相對路徑，每段不得為空、`.`、`..`，不得以 `/` 開頭，總長 ≤ 512；同一個版本內不得重複（發佈時檢查）。`index.json` 保留給平台。`asset` 須是該 project 已存在的 `assets/<sha256>`。
- **graph**：發佈時每條邊的 `from`、`to` 都要有同一個部件內同 `key` 的節點。同一個 `key` 可以有多筆節點 record（例如兩份文件各自提到同一台機台），各自一列、各自帶 lineage；平台不合併 `props`。
- **部件間引用**（D178 第 (3) 點，已確認；表示法為提案）：發佈時檢查，見第 13 節。
- **保留鍵**（提案）：`part` 須為字串；`refs` 須為 `{part, key}` 物件的陣列，`part` 符合部件名規則（第 7 節），`key` 為非空字串；`key` 須為非空字串。不符者記 `payload_schema`。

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
| `lineage` | `{records: [{id, type, rev}], sources: [{source, locator}]}`，與 D194 之前的 `meta.lineage` 相同（D109） |
| `lineage_ids` | 字串陣列：`rid`、沿 support 走到的全部上游 record id、全部來源版本 id |
| `retained` | 選填，同 envelope（D136） |
| `key` | 被引用時的鍵（提案，Q8）：表格列與段落為 payload 的選填 `key`；關係圖節點沿用 `nodes.key`；檔案目錄以 `path` 為鍵，不另設 |
| `refs` | 該筆的部件間引用（提案，Q8），原樣取自 payload；沒有時為空 |

位置：PostgreSQL 的兩種容器放在每個部件版本 schema 的 `items` 表，資料表以 `rid` 關聯，`items` 加 `key`（`text`）與 `refs`（`jsonb`）兩欄，不加部件欄（每個部件自己一個 schema，第 9 節）；Milvus 放在 entity 上（`meta` 之外加一個 `lineage_ids` 陣列欄位與選填的純量欄 `key`，`refs` 放在 `meta`；2026-12-18 D194：`lineage` 不放在 `meta`，改放在與 collection 同名的 PostgreSQL schema 的 `lineage` 表，因為 Milvus 的 JSON 欄位最多 65,536 位元組）；檔案系統放在 `index.json`，每項加選填的 `refs`。這些欄位全由平台填，plugin 無法設定，所以不論內容怎麼定，每一筆資料都可回指上游、帶審核狀態、可撤回。

`lineage_ids` 讓 access layer 只要知道「已撤回的 id」，就能在每種服務內以一個條件排除受影響的資料，不必沿 lineage 回到資料管理端，也不必知道內容的結構。

### 5. 撤回：一律經 access layer（D163 已確認）

需求方原話「一律經過存取層」。查詢時 access layer：

1. 取該 project 已撤回的 id：`dp_<key>.records` 中每個 id 最新的 rev 為 `tombstoned` 者（隱藏集合）。
2. 在容器內排除 `lineage_ids` 與隱藏集合有交集的資料：PostgreSQL `not (lineage_ids && 隱藏集合)`（透過 `items`）；Milvus 過濾式 `not ARRAY_CONTAINS_ANY(lineage_ids, […])`；檔案系統在讀 `index.json` 後於程式中排除。
3. ~~回傳的 `classification` 取發佈時的值與 `lineage.sources` 各來源版本目前的 classification 中最高者（只升不降，D79）。~~ 已移除（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）：回傳發佈時記下的值，不重算。

4. 引用的過濾（提案，Q9）：回傳一筆資料時，`refs` 中目標在該部件已全部看不到的引用拿掉，與關係圖的邊相同（`access-four-formats` design 2：一條邊只在另一端看得到時才回傳），不透露被撤回的鍵。撤回不改寫任何版本，引用方照常回傳。

依據是發佈時記下的 lineage，不是 A1 1.6 第 2 點的「沿 `inputs` 傳播」：`unit_of_work: project` 的 Compose，每筆輸出的 `inputs` 是整個 project，沿 `inputs` 傳播會使撤回一份文件就撤回整個 artifact（與 design-notes 第 12 節第 12 點的 classification 問題同源；該問題因 D177 不再有後果）。

被放棄的選項（消費端直接連服務）的後果記在 D163：權限要在三個服務各做一份，且表達不了「部分內容已撤回」；撤回要改寫每個版本的實體資料才生效，Milvus 還要等 compaction；audit、不洩漏存在性、審核狀態過濾都沒有地方做；D116 已知同一個資料庫帳號讀得到全部 schema。

**安全性撤回另需實際刪除**：A1 1.6 規定安全性撤回須清除 payload，發佈出去的副本同樣含內容。`artifact.erase(project, ids)` 對該 project 每個未清除的版本刪掉 `lineage_ids` 與 `ids` 有交集的資料（Milvus 以過濾式刪除、PostgreSQL 刪 `items` 與資料表的列、MinIO 刪物件並改寫 `index.json`）。這是「版本不可變」唯一的例外，與 A1 1.5 第 1 點的例外相同。刪除及於版本的全部部件；指向被刪資料的引用不改寫引用方，取用時依上面第 4 步過濾。

### 6. 取用只開固定操作（D166 已確認）

需求方於 2026-12-09 看過下列建議後回覆，原話：「好 下一步」。所以三者皆採 (a)：RDB 結構化查詢、檔案系統列目錄與讀檔、graph 查找與有深度上限的遍歷；檢索維持 `{text, top_k}`。

（D178 之後，下列各操作都作用在一個指定的部件上，請求以 `part` 指定，見 `access-four-formats`。）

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

### 7. Artifact 是成品部件的組合；一次發佈帶齊（D178 已確認方向與第 (1)–(4) 點；細節為提案）

> 2026-12-10：本節原為「一個 artifact 一種格式；一次發佈帶齊」（D165，需求方 2026-12-09 確認，原話：「好 下一步」）。「一個 artifact 一種格式」已由 D178 取代；「一次發佈帶齊、同一快照」的機制沿用到部件，跨 artifact 的部分改列待確認（Q5，見下）。

**模型（已確認、未實作）**：四種型別（`retrieval`、`rdb`、`files`、`graph`）是成品部件的基本型別；一個 artifact 由若干部件組成，每個部件屬一種型別；同一型別可以有多個部件，各有名稱（D178 第 (1) 點）。平台不認識「graphrag」這類組合的名稱（第 (4) 點），取用方以 `describe` 得知部件與形狀（`access-four-formats`）。第 5 節 `artifact = f(知識快照, 格式)` 改為 `artifact = f(知識快照, {部件: (型別, composer)})`。

**宣告（提案，Q6、Q13、Q15、Q17）**：

```python
artifact.define("demo-fab", "demo-fab/graphrag", parts=[
    {"name": "entities",    "type": "graph",     "composer": "demo.compose.graph"},
    {"name": "attributes",  "type": "rdb",       "composer": "demo.compose.graph"},
    {"name": "passages",    "type": "retrieval", "composer": "core.compose.chunks"},
    {"name": "communities", "type": "retrieval", "composer": "demo.compose.graph", "label": "communities"},
])
```

- 名稱沿用 `<project>/<自訂>`。
- 部件：`name` 符合 `^[a-z][a-z0-9_]{0,23}$`、artifact 內唯一（Q17）；`type` 為四種之一；`composer` 為已安裝的 Compose plugin；`label` 選填，符合部件名同一規則。紀錄怎麼對到部件見第 2 節（Q6）。
- 一個 artifact 的部件可來自不同 composer（Q15），所以版本要逐部件記 composer 與 `cfg`（第 10 節；D83 的 `artifact version = (snapshot, composer@version, cfg)` 改為 `(snapshot, {部件: (composer@version, cfg)})`）。
- 部件清單至少一個部件；再次呼叫 `define` 覆寫現行宣告。新增、移除、改名部件都自下次發佈生效；每個版本記自己的部件清單（第 10 節），鎖定舊版的取用方看到舊清單；改型別視為移除再新增（Q13）。
- 沒有任何資料的部件可以發佈，取用時 `describe` 回 0（Q16）；被引用的部件為空時引用檢查自然不過。
- `<project>/chunks` 視為已宣告、只有一個部件 `chunks`（`retrieval`、`core.compose.chunks`，無 `label`）的 artifact，維持 A1 6 第 3 點（Q18）。

例子（內容全為虛構）：

| 部件 | 型別 | composer | 內容 |
|---|---|---|---|
| `entities` | `graph` | `demo.compose.graph`（資料負責人的服務） | 機台、零件、製程等實體與它們的關係 |
| `attributes` | `rdb` | `demo.compose.graph` | 實體的屬性表，例如 `tools` |
| `passages` | `retrieval` | `core.compose.chunks`（內建） | 原文段落 |
| `communities` | `retrieval` | `demo.compose.graph` | 每個實體群組的摘要；與 `passages` 同型別，所以帶 `label`，紀錄以 `part: "communities"` 標出 |

**Grant 與拆範圍（已確認）**：grant 仍是 `(調取 project, artifact)`，涵蓋該 artifact 的全部部件與全部版本，不到部件（D178 第 (2) 點）。要給不同對象不同範圍就拆成不同 artifact，例如公開版只含 `passages`、完整版含四個部件；同一批紀錄可被兩個 artifact 各自宣告的部件選到（Q7，提案）。原本「一個成品＝一個 Compose × 一種格式，同一個 Compose 無法產生兩個同格式、內容範圍不同的成品」的限制，改由部件的 `label` 解決：Compose 以不同標籤輸出，兩個 artifact 各選各的。

**一起發佈**：一個版本包含 artifact 的全部部件，全部取同一個快照、在同一個交易內換版——這沿用 D165 已確認的機制，不論 Q5 怎麼答都成立。跨 artifact：

- 選項：(i) 保留 D165：一次發佈把同一 project 宣告的全部 artifact 從同一個快照一起發佈，各 `current` 在同一個交易內移動；(ii) 各 artifact 各自發佈，只保證 artifact 內同一快照。
- 建議 (i)（提案，Q5）：拆範圍（Q7）時兩個 artifact 共用紀錄，(ii) 會讓同時看兩者的取用方看到不同時點的內容。代價：任一個 artifact 的任一個部件寫入失敗或引用檢查不過，整個 project 這次都不換版。下文第 8 節依 (i) 寫；若改 (ii)，`artifact.publish(project, name)` 一次只發佈一個 artifact，其餘步驟不變。

### 8. 快照與一致性（設計者決定；D178 之後逐部件寫入、加引用檢查）

**快照**：資料管理 project 在某一時點全部現行 record 的 `(id, rev)` 集合。快照 id = `s_` 加上排序後 `id@rev` 的 sha256 前 16 碼，內容存在 `dp_<key>.snapshots(snapshot, id, rev)`。只存 id 與 rev：舊 rev 本來就保留（A1 1.5），憑它就能重建。審核實作後，快照另需記審核紀錄的位置，由 `review-before-publish` 補上。

**發佈**（`artifact.publish(project)`，依第 7 節 Q5 的建議 (i)）：

1. `pipeline.pending(project)` 不為空時拒絕，回報待處理的（plugin, 處理單位）。全部 `ok` 表示每個 composer 的輸入指紋都等於目前的上游。
2. 算快照 S1。
3. 對每個宣告的 artifact 的每個部件，依第 2 節的規則選出紀錄，做發佈時的驗證（2）與引用檢查（13）。只看紀錄、不建任何位置；任一不合格就整次拒絕並列出違反者。
4. 逐部件寫進新的位置（第 9 節）。
5. 再算快照 S2；S2 ≠ S1 時刪掉這次建的全部位置，整次作廢。
6. 同一個 PostgreSQL 交易內寫入各 artifact 的 version（`snapshot`）與各部件版本（`location`、`composer`、`cfg`、`embed_model`），並移動 `current`。

**檢查**：`artifact.check(version_refs)` 確認各版本的 `snapshot` 相同，且每個部件中每筆資料的 `lineage.records` 的 `(id, rev)` 都在快照中。內容由 data owner 決定，平台不解讀，所以只能保證各部件「取材自同一個快照」、被引用的鍵存在（13）；不同部件在語意上是否矛盾（例如關係圖的屬性與段落的文字），由 data owner 負責。

選項：發佈期間鎖住提交／事後比對。選事後比對：不需要新的鎖；代價是碰上提交時要重做一次。引用檢查放在寫入之前（第 3 步），不合格時不建任何位置，不增加清理的負擔；但一次要建的位置隨部件數增加，發佈失敗的清理（Risks）更必要。

### 9. 命名與隔離（沿用現有規則，以部件為單位；提案，Q17）

`<key>` 為資料管理 project 名稱的 sha1 前 12 碼。**每個部件版本一個位置**，`<h>` 為 `sha1(<artifact 名稱>@<version>/<部件名>)` 前 10 碼（原為 `sha1(<artifact 名稱>@<version>)`，長度不變）。位置內部的切法沿用原本各型別的規則。

| | Milvus | PostgreSQL | MinIO |
|---|---|---|---|
| project | collection 名稱前綴 `dp_<key>_` | 工作區 schema `dp_<key>`（既有） | bucket `dp-<key>`（既有） |
| 部件版本 | 檢索索引：collection `dp_<key>_<h>` | 表格：schema `dp_<key>_<h>`，表 `items` 加 `t_<table>`；關係圖：schema `dp_<key>_<h>`，表 `items`、`nodes`、`edges` | 檔案目錄：前綴 `artifacts/<h>/`，內含 `index.json` 與各 `path` |

名稱在 63 bytes 內（schema 26 字元、表名最長 50）。所有位置以 project 的 key 開頭，D73 照舊。`control.artifact_part_versions.location` 存完整位置；access layer 只經它找資料。檔案目錄的 `asset` 在發佈時複製到部件版本前綴下，使版本可獨立清除。每個檢索索引部件記自己的 `embed_model`，同一個 artifact 的兩個檢索索引可用不同 model。

不採用：一個版本一個位置、部件以前綴區分（例如表名 `<部件>__t_<表名>`）。部件名 24 字加表名 48 字會超過 PostgreSQL 識別字的 63 bytes（超過時被截斷而不是報錯）；`items` 也要多一個部件欄，撤回過濾與 `describe` 都要多帶條件；清除一個部件要逐表刪而不是整個 schema。

### 10. Control plane 的變更（提案，取代原本「兩張表加欄位」的做法）

| 表 | 欄位 |
|---|---|
| `control.artifacts` | `name`、`project`、`current`（不變） |
| `control.artifact_parts`（新） | `artifact`、`part`、`type`（`retrieval`、`rdb`、`files`、`graph`）、`composer`、`label`；主鍵 `(artifact, part)`。現行的宣告 |
| `control.artifact_versions` | `name`、`version`、`snapshot`、`at`、`purged_at`；原本的 `collection`、`embed_model` 移到下一張表 |
| `control.artifact_part_versions`（新） | `name`、`version`、`part`、`type`、`location`、`composer`（`{plugin, plugin_version}`）、`cfg`（發佈時該 composer 生效的設定）、`embed_model`（只對 `retrieval` 有值）；主鍵 `(name, version, part)`。這個版本實際有哪些部件 |
| `dp_<key>.snapshots` | 新表：`snapshot`、`id`、`rev`，主鍵 `(snapshot, id)` |

補上 `docs/data-model/data-model.md` 第 13 節第 10 點。宣告與版本分兩張表：宣告可以改（Q13），版本記的是發佈當時實際有的部件，不隨宣告改變。

### 11. 舊版的保留與清除

`artifact.purge(name, version)`：拒絕清除 `current`；刪除該版本**全部部件**的位置（依 `artifact_part_versions`：Milvus `drop_collection`、PostgreSQL `drop schema … cascade`、MinIO 刪除前綴下的物件），記 `purged_at`。已清除的版本對有 grant 的呼叫者回 `purged`，與「不存在」區分。保留期限與「有人鎖定時先通知」（5.1）先不做：平台目前不知道誰鎖定了哪個版本。快照的列在沒有未清除的版本引用時一併刪除。

### 12. 與 `host-plugin-services` 的相容性

回傳路徑相容：容器 record 就是 `StageResult.outputs` 的 `Draft`，服務型 plugin 不需要改協定。需要注意的三點：

- `unit_of_work: project` 的 Compose，`POST /run` 的請求帶整個 project 的 reviewed view（加上 `prev`，即上次的全部輸出），大小與 project 成正比；該 change 原本只量過 document 單位，已在它的 design 第 1 節與 Risks 註明，並加了 tasks 3.5 量 project 單位的請求大小；本 change 的任務 5.4 也記下該次請求的大小。不設計新機制，量到太大時由該 change 改成分段或回呼。
- ~~D158 的等級上限以處理單位的請求中最高者判斷，project 單位的 Compose 只要有一份高於上限的文件就整個不送出~~：因 D177 不再是問題，`host-plugin-services` 已移除等級上限。現在服務型 composer 收到整個 project 的內容，送不送只看該 project 是否啟用這個服務（規劃者建議由資料負責人在啟用時決定，待確認，見 `design-notes.html` 第 12 節「D177 後續：送往服務與外部 model 的把關」）。
- `core/` namespace 保留給平台（A1 第 2 節），服務型 plugin 輸出 `core/row@0` 等是「使用」core type，不是註冊，與 `compose_chunks` 輸出 `core/chunk@0` 相同，不衝突。
- D178 之後：`part`、`refs`、`key` 是 payload 內的鍵（第 2 節），`POST /run` 的協定不變。

### 13. 部件間引用（D178 第 (3) 點已確認；表示法與細節為提案）

已確認：部件之間可以互相引用；發佈時由平台檢查引用存在，不合格整次不上架（需求方 2026-12-10，原話：「好 都按照你的建議」）。

**表示法（提案，Q8）**：紀錄的 payload 最上層、平台保留的 `refs`：`[{"part": <部件名>, "key": <鍵>}…]`。平台要知道引用在哪裡，發佈時才檢查得了、取用時才過濾得了；寫在 `props` 或 `values` 裡面的字串平台不解讀，也不檢查。選項：(a) 上述；(b) 引用寫在自訂欄位、平台不檢查；(c) 以 `rid` 引用。(b) 做不到已確認的檢查；(c) 做不到，`rid` 在提交時才配發，plugin 在同一次回傳中拿不到（與第 2 節「用 `key` 連邊」相同的理由）。

**各型別的鍵（提案，Q8）**：關係圖是節點的 `key`；表格是 `core/row@0` 選填的 `key`；檔案目錄是 `path`；檢索索引是 `core/chunk@0` 選填的 `key`。四種型別的紀錄都可以帶 `refs`，關係圖的邊除外；可以指向同一個部件。

```json
{"type": "core/chunk@0",
 "payload": {"part": "communities", "text": "示範區的機台群組：T-01 與 T-02 共用零件 P-9……",
             "refs": [{"part": "entities", "key": "tool:T-01"}]}}
{"type": "core/graph.node@0",
 "payload": {"key": "tool:T-01", "kind": "tool", "props": {"area": "示範區"},
             "refs": [{"part": "attributes", "key": "T-01"}]}}
{"type": "core/row@0",
 "payload": {"table": "tools", "key": "T-01", "values": {"tool_id": "T-01", "model": "DEMO-X"}}}
```

**發佈時的檢查（已確認要檢查；條件為提案）**：在第 8 節第 3 步，對每個部件要發佈的每筆紀錄的每個引用：

1. `part` 須是同一個 artifact 這次宣告中的部件；
2. 該部件本次要發佈的紀錄中，至少一筆的鍵等於 `key`（鍵可重複，同一個 key 可有多筆節點）。

不合格時整次發佈被拒，錯誤列出違反的引用（來源部件、record id、目標部件、鍵），所有 `current` 不變，沒有建立任何位置。全部部件取同一快照，所以檢查的對象一致。

**不能跨 artifact 引用（提案，Q10）**：兩個 artifact 的 grant 可以不同，引用會指向取用方看不到的內容；Q5 若改為各自發佈，也無從保證同一快照。發佈檢查只在一個 artifact 內。

**撤回之後（提案，Q9）**：見第 5 節第 4 步。

**取用時沿引用走**：新增固定查法 `follow`（提案，Q11），屬 `access-four-formats`。

## Risks / Trade-offs

- [Milvus 的刪除要等 compaction 才實際清除，安全性撤回後資料仍在磁碟上一段時間] → 任務 6.2 量測；必要時對受影響的版本從快照重建 collection 並丟掉舊的。
- [`lineage_ids` 隨上游元素數成長；Milvus 陣列欄位有容量上限] → 任務 2.1 量 `sample-02` 的最大值；超過時改存來源版本 id 加 Densify 單元 id。
- [每次查詢多讀一次隱藏集合] → 每個 project 一個查詢，集合通常很小。
- [事後比對在 pipeline 持續提交時會一直作廢] → 發佈由 Dagster 安排在 pipeline 空閒時。（2026-12-09 架構審查加註：這句與 D113「發佈是 project 的明確動作、不自動觸發」不一致，`run-on-dagster` 也沒有發佈；建議刪去、改為「發佈維持人工觸發，作廢時回報並由人重試」，待需求方決定，見 `design-notes.html` 第 12 節「架構審查（2026-12-09）」 第 10 項。）
- [內容自訂，agent 無法事先知道形狀] → 依賴 Discover（缺口，見 1）。
- [原列：`unit_of_work: project` 的 classification 取整個 project 的最高者] → 因 D177 不再是問題：classification 不再用於任何控制，四種容器只原樣記下。
- [沒有等級之後，一個 artifact 只能整體授權] → 已確認（D178 第 (2) 點，需求方 2026-12-10，原話：「好 都按照你的建議」）：grant 只到 artifact，要給不同對象不同範圍就拆成不同 artifact，各自簽核 grant；不能只給一個部件。同一個 Compose 的輸出怎麼分到不同 artifact 依第 2 節的 `label` 與 Q7（提案）。
- [保留鍵 `part`、`refs`、`key` 與資料負責人自訂的鍵衝突（D178，提案）] → 目前唯一的輸出 `{text, unit}` 不受影響，`core/chunk@0` 為 alpha；要改到 record 層需改 A1 5.3 與服務型 plugin 的協定（第 2 節）。
- [同一筆紀錄可在兩個部件（Q7），`item_id`（`rid`）不再唯一對到一個部件] → 回傳項目帶部件名、取用紀錄記部件（`access-four-formats`、`record-access-usage`）；`trace` 的 lineage 只由紀錄決定，不受影響。
- [一次發佈要建的位置隨部件數增加] → 引用檢查在寫入之前（第 8 節）；發佈失敗的清理見下兩項，部件化之後更必要。
- [GraphRAG 式的取用要連續呼叫多個查法，每次都走完整把關] → 固定查法（D166）的既有取捨；是否需要一次走完的複合查法，不在本 change 範圍。
- [RDB 的欄型別由值推得，data owner 換了值的型別會使發佈失敗] → 錯誤訊息指出表、欄與兩種型別；這是刻意的，比靜默轉型安全。
- [MinIO 社群版已停止發布官方映像] → 與本設計無關，影響部署；另行決定映像來源。
- [發佈跨三個儲存，不是原子的（2026-12-09 架構審查）] 現行 `artifact.publish` 先建 Milvus collection 並寫入，才開 PostgreSQL 交易寫版本；行程在中間死掉時留下沒有任何紀錄指向的 collection，安全性撤回（`artifact.erase` 依 `artifact_versions` 找版本）清不到它。本設計多了 PostgreSQL schema 與 MinIO 前綴，同樣的問題擴大到三個儲存；第 8 節「快照不同就刪掉這次建的位置」只處理行程還活著的情況。→ 建議：寫入任何位置前先在 `control.publish_attempts` 登記（版本、位置、時間），成功後標完成；另有清理函式刪掉逾時未完成者的位置。待需求方決定，見 `design-notes.html` 第 12 節「架構審查（2026-12-09）」 第 4 項。
- [同時發佈撞號（2026-12-09 架構審查）] 版本號是「已有版本數加 1」，兩次同時發佈算出同一個號，後者在寫版本時主鍵衝突，留下已建好的位置。→ 與上一項一起處理（登記時取號）。

## Migration Plan

依 Q18 的建議（提案）：既有的 `<project>/chunks` 視為已宣告、只有一個部件 `chunks` 的 artifact，Milvus 裡的資料不重寫。

1. 建 `artifact_parts`、`artifact_part_versions`、`snapshots`，`artifact_versions` 加 `snapshot`、`purged_at`。
2. 每個既有的 `<project>/chunks` 在 `artifact_parts` 補一列（部件 `chunks`、`retrieval`、`core.compose.chunks`、無 `label`）；每個既有版本在 `artifact_part_versions` 補一列，`location` 取自原本的 `collection`，`embed_model` 照搬；`composer`、`cfg`、版本的 `snapshot` 留空（發佈時沒有記，無法補）。之後移除 `artifact_versions.collection`、`embed_model`。
3. `artifact.resolve`、`access`、`trace` 改讀 `artifact_part_versions`；回傳項目的部件名在查詢時補上，與現在 `artifact` 的名稱與版本在查詢時補上相同（`access.query`）。
4. 既有 collection 沒有 `lineage_ids`：撤回過濾對它們改在程式中排除，或重新發佈。

回復：把 `artifact_part_versions` 的 `location`、`embed_model` 搬回 `artifact_versions.collection`、`embed_model`，刪除新增的表與欄位；新部件的位置以 `purge` 清掉。

## Open Questions

D178 的待確認點（`docs/archive/composite-artifact-impact.md` 第 5 節；`design-notes.html` 第 12 節），本設計依規劃者的建議寫成，確認結果不同時先改 design 再做：

- Q5 同一 project 的全部 artifact 是否仍一次發佈、同一快照（第 7、8 節；建議保留）。
- Q6 紀錄怎麼對到部件（第 2 節；建議宣告 composer、型別、選填 `label`，紀錄以保留鍵 `part` 帶標籤）。
- Q7 同一筆紀錄能否進多個部件或多個 artifact（第 2、7 節；建議可以）。
- Q8 引用的表示法（第 13 節；建議 `refs: [{part, key}]`）。
- Q9 被引用者撤回之後（第 5 節第 4 步；建議取用時拿掉）。
- Q10 能否跨 artifact 引用（第 13 節；建議不可）。
- Q13 部件清單能否在版本之間改變（第 7 節；建議可以，自下次發佈生效）。
- Q14 本期實作範圍（tasks 開頭；建議共通部分加檢索索引型別）。
- Q15 一個 artifact 的部件能否來自不同 composer（第 7、10 節；建議可以）。
- Q16 空部件能否發佈（第 7 節；建議可以）。
- Q17 部件名稱與位置（第 7、9 節；建議 `^[a-z][a-z0-9_]{0,23}$`、每個部件一個位置）。
- Q18 `<project>/chunks` 的過渡（第 7 節、Migration Plan；建議視為只有一個部件 `chunks`）。
- Q19 用詞（建議文件寫「成品部件」，程式與契約用 `part`）。
- Q11（`follow`）、Q12（`discover` 列出部件）屬 `access-four-formats`。

既有的問題：

- Milvus 的 `not ARRAY_CONTAINS_ANY` 能否用於 `hybrid_search`（任務 2.1）。
- 撤回沿 `lineage_ids` 過濾（D163）之後，A1 1.6 第 2 點「沿 `inputs` 向下游傳播」對 pipeline 內的 record 是否改為沿 support、以 project 為單位的階段改為「標為待重跑」：見 `design-notes.html` 第 12 節「架構審查（2026-12-09）」 第 1 項。
- 安全性撤回要清的內容副本清單（`call_cache`、MinIO 來源與 assets、舊 rev、失敗發佈留下的位置、`access_log.request`、備份、已送進外部服務的副本）：見同一節第 5 項。
- Discover 要回傳多少形狀資訊（表與欄、節點與邊的種類、目錄），以及四種操作的 MCP tool 定義：屬 access layer 與 agent 標準化 Phase 1，另立 change（`access-four-formats`；agent 標準化已隨 D173 劃出範圍，工具定義由誰做待確認）。
