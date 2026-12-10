# 成品改為「部件的組合」：影響盤點與修訂草案

> **歷史紀錄**（2026-12-10 封存）：D178 的修訂工作已完成。決策與理由見 `design-notes.html` D178。Q5–Q23 的選項、建議與理由已逐字搬到 `design-notes.html` 第 12 節「D178 的待確認點」。規範細節見 `openspec/changes/define-artifact-formats/`。現況見 `docs/artifact/artifact-management.md` 第 6 節。

> 2026-12-10 整理。給規劃者與需求方看的工作文件。
>
> **現況（2026-12-10）**：已依本文改寫了 A1（0.13-draft）、四份提案（`define-artifact-formats`、`access-four-formats`、`record-access-usage`、`review-before-publish`）、`artifact-management.md`、`data-model.md` 與 ER 圖、`docs/architecture/` 的圖、`explorer.html`、投影片。已確認的部分寫成「已確認、未實作」，依第 5 節建議寫的細節標為提案；程式（`packages/`）與測試沒有改。第 2 節已與提案對齊（有出入時以提案為準）；第 3 節的逐檔清單保留作紀錄，所列項目都已完成。需求方回覆第 5 節後，再依答覆修改提案並實作。
>
> 決策本身記在 [`design-notes.html`](../../design-notes.html) 的 D178；待確認的問題同時列在該檔第 12 節「D178 的待確認點」（編號與本文第 5 節相同）。

## 0. 這份文件裡哪些已確認、哪些不是

| 標示 | 意思 | 本文中的範圍 |
|---|---|---|
| **已確認** | 需求方說過或同意過，或由已確認的決定直接推出 | 方向本身；D178 第 (1)–(4) 點；一個 artifact 內全部部件取同一快照（見下） |
| **待確認** | 還沒問過或還沒回覆 | D178 第 (5) 點中「跨 artifact」的部分（Q5）；盤點時發現的 Q6–Q23 |
| **草案** | 規劃者的修訂建議，依待確認點的建議寫成；已寫進提案，在提案中標為「提案」 | 第 2 節中未標已確認的部分 |

以上「已確認」都還**沒有實作**：程式仍是一個 artifact 一個檢索索引。

**已確認的方向**（需求方 2026-12-10 原話）：「那跟我想像的不一樣 我原本想把這4個當成artifact meta types 所有artifacts都是這四種的組合 例如graphrag 就會有graph+table+embedding index」。即：四種（檢索索引、表格、檔案目錄、關係圖）是**基本型別**；一個 artifact（成品）由若干**部件**組成，每個部件屬於其中一種型別。

**已確認的四點**（規劃者提出，需求方 2026-12-10 回覆，原話：「好 都按照你的建議」）：

1. 一個 artifact 內同一種型別可以有多個部件，各有名稱。
2. Grant 的粒度只到 artifact，不到部件；要給不同對象不同範圍就拆成不同 artifact。
3. 部件之間可以互相引用，發佈時由平台檢查引用存在，不合格整次不上架。
4. 先不做「成品樣板」（graphrag、一般 RAG 這類具名組合），資料負責人直接宣告部件清單。

**第 5 點分成兩半**：

- **已確認、未實作**：版本的單位是 artifact，一個 artifact 內的全部部件取同一快照、一起換版。這是新模型（部件屬於 artifact，版本與 `current` 仍以 artifact 為單位）加上已確認的 D165 機制（一次發佈取同一快照、在同一個交易內換版）的必然結果，不論 Q5 怎麼答都成立。
- **待確認（Q5）**：同一 project 的多個 artifact 是否仍取同一快照、一起發佈（D165 原規則的跨 artifact 部分），沒有問過需求方。

**不變**：三個儲存服務與四種型別各自的落點（D162）；只有平台持有儲存帳號，Compose 回傳紀錄、不連儲存（D164、D156）；只開固定查法（D166）；每筆帶出處、依出處撤回（D163）；取用紀錄（D174、D175）；平台不處理機密等級（D177）。

用詞：本文的「部件」指成品的組成部分，程式與契約中建議寫 `part`。「部件」已用於 Extract 拆開的子步驟（D118），會撞名，見 Q19。

---

## 1. 新舊模型對照

| 項目 | 現行設計（D162–D167，提案 `define-artifact-formats`） | 新模型（D178） |
|---|---|---|
| 一個 artifact 是什麼 | 一種格式 | 若干部件，每個部件一種型別；同型別可有多個（已確認） |
| 宣告 | `artifact.define(project, name, format, composer)` | 名稱＋部件清單，每個部件有名稱、型別、composer（草案，2.1） |
| 一個版本的存放位置 | 一個（一個 collection、一個 schema 或一個前綴） | 每個部件一個（草案，2.2） |
| 版本與快照 | 每個 artifact 各自有版本；同一 project 的全部 artifact 同一快照一起發佈（D165） | 版本以 artifact 為單位，全部部件同一快照、一起換（已確認、未實作）；跨 artifact 是否仍同一快照待確認（Q5） |
| Grant、catalog | 對象是 artifact | 對象仍是 artifact，不到部件（已確認） |
| 元素之間的引用 | 只有圖的邊在同一個 graph 內以 `key` 相連 | 部件之間可以引用，發佈時檢查存在（已確認）；表示法是草案（2.4） |
| 樣板 | 無 | 先不做（已確認） |
| 取用請求 | 依 artifact 的格式選 `op` | 請求指定部件，`op` 依部件的型別（草案，2.5） |
| 回傳項目 | `artifact: {name, version}` | 加部件名（草案） |
| 取用紀錄 | 記格式 | 記部件名與型別（草案） |

### 1.1 例子：一個 GraphRAG 成品（內容全為虛構）

資料管理 project `demo-fab`（key 記為 `<key>`）宣告一個成品 `demo-fab/graphrag`，四個部件：

| 部件 | 型別 | 由哪個 Compose 產生 | 內容 | 存在哪（草案的命名） |
|---|---|---|---|---|
| `entities` | 關係圖 | `demo.compose.graph`（資料負責人的服務，虛構） | 機台、零件、製程等實體與它們的關係 | PostgreSQL schema `dp_<key>_<h1>`：`items`、`nodes`、`edges` |
| `attributes` | 表格 | `demo.compose.graph` | 實體的屬性表，例如 `tools`（機台編號、區域、型號） | PostgreSQL schema `dp_<key>_<h2>`：`items`、`t_tools` |
| `passages` | 檢索索引 | `core.compose.chunks`（內建） | 原文段落 | Milvus collection `dp_<key>_<h3>` |
| `communities` | 檢索索引 | `demo.compose.graph` | 每個實體群組的摘要 | Milvus collection `dp_<key>_<h4>` |

`<hN>` 為 `sha1("demo-fab/graphrag@<版本>/<部件名>")` 的前 10 碼（2.2）。`passages` 與 `communities` 同為檢索索引，示範已確認的第 1 點（同型別多個部件）；兩個部件來自不同 composer（Q15）。

引用（2.4）：

```text
communities 的一段摘要 ──refs──▶ entities 的節點 tool:T-01
entities 的節點 tool:T-01 ──refs──▶ attributes 的列（key = T-01）
entities 內部：節點 tool:T-01 ──邊 uses──▶ 節點 part:P-9（既有的 graph 邊，部件內）
```

`passages` 由內建的 `core.compose.chunks` 產生，它的輸出只有 `{text, unit}`，不帶 `refs` 也不帶 `key`，所以 `passages` 不引用別人、也無法被引用（Q20）。

Compose 回傳的紀錄（草案的形狀；`part` 與 `refs` 是新的平台保留鍵，見 Q6、Q8）：

```json
{"type": "core/graph.node@0",
 "payload": {"key": "tool:T-01", "kind": "tool", "props": {"area": "示範區"},
             "refs": [{"part": "attributes", "key": "T-01"}]},
 "support": [{"id": "<上游原子事實的 id>"}]}

{"type": "core/row@0",
 "payload": {"table": "tools", "key": "T-01", "values": {"tool_id": "T-01", "model": "DEMO-X", "area": "示範區"}},
 "support": [{"id": "<上游表格單元的 id>"}]}

{"type": "core/chunk@0",
 "payload": {"part": "communities", "text": "示範區的機台群組：T-01 與 T-02 共用零件 P-9……",
             "refs": [{"part": "entities", "key": "tool:T-01"}]},
 "support": [{"id": "…"}]}
```

`demo.compose.graph` 同時產生 `communities` 的摘要；`passages` 也是檢索索引，所以 `communities` 的紀錄要帶 `part` 標籤才分得開（Q6）。`core.compose.chunks` 的輸出不帶 `part`，照舊落到它唯一對應的部件 `passages`。

發佈時平台檢查：`communities` 指到的 `tool:T-01` 在 `entities` 中存在、`tool:T-01` 指到的 `T-01` 在 `attributes` 中存在；任一不存在，整次發佈被拒（已確認的第 3 點）。

取用方（例如另一個團隊的 agent）有 `demo-fab/graphrag` 的 grant 時，四個部件都讀得到；沒有時一個都讀不到（已確認的第 2 點）。一個典型的取用順序：`search`（`communities`）→ 沿引用到 `entities`（`follow`，提案，Q11）→ `traverse`（`entities`）→ `select`（`attributes`）。每一步都走完整的把關、各記一筆取用紀錄（Q23）。

---

## 2. 修訂後的模型（草案）

本節是規劃者依第 5 節各題的建議寫成的**草案**，標「已確認」的除外。2026-12-10 已寫進 A1 與提案（在那裡標為「提案」）；改寫提案時有幾處細節與原草案有出入，本節已改為與提案一致，以提案為準：`define-artifact-formats` design 2、7–10、13，`access-four-formats` design 1–3、8、10，`record-access-usage` design 2。

### 2.1 宣告

```python
artifact.define("demo-fab", "demo-fab/graphrag", parts=[
    {"name": "entities",    "type": "graph",     "composer": "demo.compose.graph"},
    {"name": "attributes",  "type": "rdb",       "composer": "demo.compose.graph"},
    {"name": "passages",    "type": "retrieval", "composer": "core.compose.chunks"},
    {"name": "communities", "type": "retrieval", "composer": "demo.compose.graph", "label": "communities"},
])
```

- **名稱**：沿用 `<project>/<自訂>`。
- **部件**：名稱（Q17 的規則 `^[a-z][a-z0-9_]{0,23}$`，artifact 內唯一）、型別（`retrieval`、`rdb`、`files`、`graph`，沿用 D167 的識別字）、composer（已安裝的 Compose plugin）、選填的 `label`（與部件名同一規則）。部件清單至少一個部件；再次呼叫 `define` 覆寫現行宣告。
- **紀錄怎麼對到部件**（Q6）：一個部件取「該 composer 現行、`active`、屬於該型別的紀錄」：

  | 型別 | 紀錄類型（沿用 D164） |
  |---|---|
  | `retrieval` | `core/chunk@0` |
  | `rdb` | `core/row@0` |
  | `files` | `core/file@0` |
  | `graph` | `core/graph.node@0`、`core/graph.edge@0` |

  部件有 `label` 時，只取 payload 的 `part` 等於該標籤的紀錄；沒有 `label` 時，只取不帶 `part` 的紀錄。同一個 artifact 內兩個部件的（composer、型別、標籤）不得相同，宣告時拒絕。不同 artifact 可以選到同一批紀錄（Q7，用於拆範圍）。
- **不做樣板**（已確認）：平台不認識「graphrag」這個名稱，取用方以 `describe` 得知部件與形狀。
- **宣告的變更**（Q13）：新增、移除、改名部件都自下次發佈生效；每個版本記自己的部件清單，鎖定舊版的取用方看到舊清單；改型別視為移除再新增。
- **空部件**（Q16）：沒有資料的部件可以發佈，`describe` 回 0。

### 2.2 儲存與命名

**每個部件一個位置**，位置內部的切法完全沿用 D167（`define-artifact-formats` design 9）：

| | Milvus | PostgreSQL | MinIO |
|---|---|---|---|
| 一個 project | collection 前綴 `dp_<key>_` | 工作區 schema `dp_<key>` | bucket `dp-<key>` |
| 一個部件版本 | collection `dp_<key>_<h>` | schema `dp_<key>_<h>`：表格是 `items` 加 `t_<表名>`，關係圖是 `items`、`nodes`、`edges` | 前綴 `artifacts/<h>/`：各檔案與 `index.json` |

`<h>` 由 `sha1(<artifact 名稱>@<版本>)` 改為 `sha1(<artifact 名稱>@<版本>/<部件名>)` 的前 10 碼，長度不變（schema 名 26 字元）。

現行與提案中的三種結構怎麼容納多部件：

- **`items` 表**：每個表格或關係圖部件自己的 schema 裡一張，不加部件欄。新增 `refs`（`jsonb`）與 `key`（`text`，表格列的鍵；關係圖沿用 `nodes.key`）兩欄。
- **`index.json`**：每個檔案目錄部件的前綴下一份，每項加選填的 `refs`。檔案以 `path` 為鍵。
- **Milvus collection**：每個檢索索引部件一個，`embed_model` 也逐部件記（同一個 artifact 的兩個檢索索引可用不同 model）。Entity 加 `key`（選填的純量欄，供依鍵查找）與 `refs`（放在 `meta`）。

不採用的做法：一個版本一個 schema、表名加部件前綴（`<部件>__t_<表名>`）。PostgreSQL 識別字上限 63 bytes，部件名 24 字加表名 48 字會超過；`items` 也要多一個部件欄，撤回過濾與 `describe` 都要多帶條件。

**Control plane**（取代 D167 design 10 的欄位變更）：

| 表 | 欄位 |
|---|---|
| `control.artifacts` | `name`、`project`、`current`（不變） |
| `control.artifact_parts`（新） | `artifact`、`part`、`type`、`composer`、`label`；主鍵 `(artifact, part)`。現行的宣告 |
| `control.artifact_versions` | `name`、`version`、`snapshot`、`at`、`purged_at`。`collection`、`embed_model` 移到下一張表 |
| `control.artifact_part_versions`（新） | `name`、`version`、`part`、`type`、`location`、`composer`（`{plugin, plugin_version}`）、`cfg`、`embed_model`；主鍵 `(name, version, part)`。這個版本實際有哪些部件 |

D83 的 `artifact version = (snapshot, composer@version, cfg)` 改為 `(snapshot, {部件: (composer@version, cfg)})`。

### 2.3 版本、`current`、快照、清除、撤回、抹除

| 機制 | 不變 | 要改 |
|---|---|---|
| 版本 | 不可變；每個 artifact 一個 `current`；跟隨與鎖定（`名稱@版本`） | 一個版本包含全部部件的位置；版本記自己的部件清單 |
| 快照 | 一個版本只取一個快照：artifact 內全部部件同一快照、同一個交易內換版（已確認、未實作；新模型加上 D165 已確認機制的必然結果，見第 0 節） | 同一 project 的多個 artifact 是否同一快照：Q5（待確認；提案依建議 (i) 寫） |
| 發佈的步驟 | 有待處理單位時拒絕 → 取快照 S1 → 寫入 → 取快照 S2、不同就作廢 → 一個交易內記版本、移動 `current`（D165 的機制） | 取快照 S1 之後、寫入之前，逐部件選出紀錄，做發佈時驗證與**引用檢查**（2.4），只看紀錄、不合格就整次拒絕、不建任何位置；「寫入」改為逐部件寫；交易內同時寫 artifact 版本與各部件版本（`define-artifact-formats` design 8） |
| 清除舊版（`purge`） | 不能清 `current`；清除後回 `purged` | 刪掉該版本**全部部件**的位置 |
| 撤回 | 查詢時以 `lineage_ids` 排除，不改任何版本 | 不變；另外過濾指向已撤回目標的引用（Q9） |
| 抹除（安全性撤回） | 從每個未清除的版本實際刪除 | 及於全部部件；指向被刪資料的引用在取用時過濾，不改寫引用方 |
| 發佈失敗的清理 | 仍是缺口（`artifact-management.md` 4.6） | 一次要清的位置變多，登記「寫入中」的位置更必要 |
| 審核（`review-before-publish`，提案） | 候選與定稿 | 候選以整個 artifact（全部部件）為單位；多個 artifact 是否一起候選隨 Q5（Q22） |

### 2.4 部件間引用

- **表示法**（Q8）：紀錄的 payload 最上層、平台保留的 `refs`：`[{"part": <部件名>, "key": <鍵>}…]`。平台要知道引用在哪裡，發佈時才檢查得了、取用時才過濾得了；寫在 `props` 或 `values` 裡面的字串平台不解讀。
- **各型別的鍵**：關係圖是節點的 `key`（沿用 D167 第 (5) 點）；表格是 `core/row@0` 新增的選填 `key`；檔案目錄是 `path`；檢索索引是 `core/chunk@0` 新增的選填 `key`。不用 `rid`，因為 `rid` 在提交時才配發，plugin 在同一次回傳中拿不到（與 D167 第 (5) 點相同的理由）。
- **誰可以帶引用**：四種型別的紀錄都可以（圖的邊除外，邊本身就是部件內的引用）。可以指向同一個部件。
- **發佈時的檢查**（已確認要檢查）：每個引用的部件要在同一個 artifact 的這次宣告中，且該部件本次要發佈的紀錄中至少有一筆是這個鍵；鍵可重複（同 D167 第 (5) 點，同一個 key 可有多筆節點）。不合格時整次發佈被拒，列出違反的引用。全部部件取同一快照，所以檢查的對象一致。
- **不能跨 artifact 引用**（Q10）。
- **撤回之後**（Q9）：取用時，引用的目標全部看不到就從回傳的 `refs` 中拿掉，與 graph 的邊相同（D168：一條邊只在另一端看得到時才回傳）。
- **取用時沿引用走**（Q11，提案）：新增固定查法 `follow`：

  ```jsonc
  {"op": "follow", "part": "communities", "item_id": "<一筆的 rid>", "to": "entities"}  // 沿該筆的 refs
  {"op": "follow", "part": "entities", "key": "tool:T-01"}                              // 直接以鍵查
  ```

  第一種（沿該筆的 `refs`）`item_id` 與 `to` 都必填：在 `part` 中取 `item_id` 那一筆，取其 `refs` 中指向 `to` 部件的鍵；第二種只帶 `key`。回傳目標部件中鍵相符、看得到的項目（關係圖只回節點；檔案目錄回 `{path, media_type, size}`，內容仍以 `read` 讀），走完整的把關（`access-four-formats` design 5），只對一個 artifact，分頁同 `match`；`part` 只在 artifact 只有一個部件時可省略。理由：既有查法拼不出「依鍵查」：檢索索引沒有依鍵查的操作，`select` 的條件只能用表的欄，`match` 只比對 `kind` 與 `props`。

### 2.5 取用介面

- **`query(artifacts, request)`**（D168 的形狀不變）：`request` 加 `part`。
  - `search`：`part` 選填，**只在恰好指定一個 artifact 時可帶**；省略時查所指定 artifact 的全部檢索索引部件；`artifacts` 為空時查有 grant 的全部 artifact 中的全部檢索索引部件。
  - 其他操作：恰好指定一個 artifact；該 artifact 只有一個該型別的部件時可省略 `part`，否則必填；`describe` 的 `part` 選填；`follow` 只在 artifact 只有一個部件時可省略 `part`。
  - `op` 與部件的型別不符、`part` 不存在於解析到的版本、或不允許省略時省略，回 `bad_request`（把關第 3 步，在 grant 檢查之後）。
  - 工具的 `inputSchema` 中 `part` 一律為選填字串，能否省略由 access layer 判斷。
- **`describe`**：`content` 為 `{parts: [{name, type, …該型別的形狀}]}`；沒有 `part` 時列出解析到的版本的全部部件，有 `part` 時只含該部件一筆。沒有資料或資料全被撤回的部件仍列出，數目為 0（Q16）。形狀照舊只由看得到的資料算出（D169）。
- **`discover`**：每筆 `{artifact, parts: [{name, type}], source_project, granted}`，取代原本的 `format`（Q12）；`parts` 取自 `current` 版本的部件清單，尚未發佈過時取現行宣告。
- **回傳項目**：envelope 的 `artifact` 改為 `{name, version, part}`（additive；envelope 屬穩定欄位，A1 第 9 節只允許 additive 變更）。`item_id` 仍為該筆的 `rid`；同一筆紀錄可在兩個部件（Q7），所以一筆項目以 `artifact.name`、`version`、`part`、`item_id` 一起識別。帶 `refs` 的項目只留目標看得到的引用（Q9）。合成項目的 id 由請求雜湊得出，請求含部件，不同部件不會相撞（D170 不變）。
- **`trace`**：找遍呼叫者有 grant 的 artifact 的全部部件；回傳的 lineage 形狀不變。
- **取用紀錄**（`record-access-usage` design 2）：`resolved` 由 `{name, version, format}` 改為陣列 `[{name, version, part, type}…]`，每個實際查到的部件一項，未通過 grant 時為空；`items` 平常是 `item_id` 陣列，`resolved` 不只一項時（例如 `search` 一次查多個部件）改記 `[{artifact, part, item_id}…]`，否則分不出一筆來自哪個部件或哪個 artifact（Q7 允許同一筆紀錄出現在兩個部件或兩個 artifact）。
- **工具定義**（D171，仍待確認是否由本平台交付）：每個工具的參數加 `part`；若 Q11 採用，加 `knowledge.follow`（參數 `artifact`、`part`、`item_id`、`to`、`key`、`limit`、`cursor`、`review`），共十個工具。

### 2.6 Grant 與 catalog

- Grant 仍是 `(調取 project, artifact)`，涵蓋該 artifact 的全部部件與全部版本（已確認）。Catalog 仍以資料管理 project 為單位列出（`catalog_listed`），列出的是 artifact。
- 給不同對象不同範圍：拆成不同 artifact（已確認）。同一批紀錄可被兩個 artifact 各自宣告的部件選到（Q7），例如公開版只含 `passages`，完整版含四個部件。
- 原 `artifact-management.md` 7.8 指出的限制（「一個成品＝一個 Compose × 一種格式，同一個 Compose 無法產生兩個同格式、內容範圍不同的成品」）改由部件的 `label` 解決：Compose 以不同標籤輸出，兩個 artifact 各選各的。
- `review-before-publish` 的審核用 grant（`purpose`）同樣以 artifact 為對象。

---

## 3. 逐檔影響清單

> **已完成（2026-12-10）**：本節是改寫前的盤點，保留作紀錄；3.1–3.7 所列項目都已依它改寫（3.8 的程式依計畫不改）。「現在寫什麼」一欄描述的是改寫前的內容。

標示：**必改**（新模型下原文是錯的）、**建議改**（原文仍對，但用詞或範例會誤導，或少了新模型的內容）、**不受影響**。大小：小（幾句話或一個欄位）、中（一節或一張表重寫）、大（主軸改變，整份或多節重寫）。行號以 2026-12-10 的 HEAD 為準。

### 3.1 `spec/A1-contract-and-interfaces.md` 第 2、6、7 節

| 位置 | 現在寫什麼 | 怎麼改 | 標示 | 大小 |
|---|---|---|---|---|
| 第 2 節第 5 點的表（`core/chunk@0`）與其「提案中」註記（容器 type） | 四種容器 type | 加平台保留鍵 `part`、`refs`，`core/chunk@0` 與 `core/row@0` 加選填 `key`（Q6、Q8） | 必改 | 小 |
| 第 6 節的 JSON 範例（約 390–396 行） | 一個版本一個 `composer`、`cfg` | 版本含 `parts`，每個部件記型別、位置、composer、`cfg` | 必改 | 中 |
| 第 6 節第 1、2、4 點 | 發佈、審核政策、lineage 隨版本發佈 | — | 不受影響 | — |
| 第 6 節第 3 點 | `<資料管理 project>/chunks` | 改述為「只含一個檢索索引部件 `chunks` 的 artifact」（Q18） | 建議改 | 小 |
| 第 6 節「提案中」註記（約 403 行） | 四種格式、一次發佈全部 artifact 同一快照（D165） | 改為部件的組合（D178）；跨 artifact 快照列待確認 | 必改 | 小 |
| 第 6 節「實作現況」 | 描述現行程式 | — | 不受影響 | — |
| 7.1 envelope（約 421–431 行） | `artifact: {name, version}` | 加 `part` | 必改 | 小 |
| 7.2 | 請求必帶的身分欄位 | — | 不受影響 | — |
| 7.3 第 1 點 `ArtifactRef` | `name` 或 `name@version` | 不變；部件放在 `request` | 不受影響 | — |
| 7.3 第 2 點 | 「`request` 的內容依 artifact 格式而定」 | 改為「依部件的型別而定」，加 `part` 的規則 | 必改 | 小 |
| 7.3 第 3、4、7 點 | 不洩漏存在性、收緊立即生效、不生成答案 | — | 不受影響 | — |
| 7.3 第 5 點 `trace` | 在有 grant 的 artifact 中找 | 註明找遍全部部件 | 建議改 | 小 |
| 7.3 第 6 點 取用紀錄 | 記「格式」 | 改為部件名與型別；`items` 帶部件 | 必改 | 小 |
| 7.3「提案中」註記（約 482 行） | D168：依格式的 `op` | 改為依部件的型別；`follow`（若 Q11 採用） | 必改 | 小 |
| 第 9 節 穩定度 | envelope 為 stable | 加 `part` 屬 additive，不須升版 | 不受影響 | — |
| 修訂紀錄 | 改寫前到 0.12-draft | 新增一版，列出上述各點（已新增 0.13-draft） | 必改 | 小 |

### 3.2 `openspec/changes/`

**`define-artifact-formats`**（整體：大）

| 位置 | 現在寫什麼 | 怎麼改 | 標示 | 大小 |
|---|---|---|---|---|
| proposal「What Changes」第 1 點 | 四種格式各有一個容器 | 改為四種部件型別 | 必改 | 小 |
| proposal「What Changes」第 6 點 | 「一個 artifact 仍是一種格式。新增 artifact 的宣告（名稱、格式、composer）」；同 project 全部 artifact 一起發佈 | 改為部件清單的宣告；artifact 內同一快照；跨 artifact 待確認（Q5） | 必改 | 中 |
| proposal「What Changes」Control plane 一點 | `artifacts` 加 `format`、`composer`；`artifact_versions` 改 `location` 等 | 改為 2.2 的四張表 | 必改 | 中 |
| proposal「What Changes」加一點 | — | 部件間引用與發佈時檢查（已確認） | 必改 | 小 |
| proposal Capabilities、Impact | `artifact-formats` | 能力名稱可保留；Impact 加 `artifact_parts` 等 | 建議改 | 小 |
| design Context、Goals | 一種格式的敘述 | 改述 | 建議改 | 小 |
| design 1（四種格式、服務） | 「每種格式對應一種 Query」 | 改為「每種部件型別」；內容不變 | 建議改 | 小 |
| design 2（同一個形狀） | record type 決定容器 | 加「紀錄怎麼對到部件」（`part` 標籤，Q6）與保留鍵 | 必改 | 中 |
| design 3（內建預設） | `core.compose.chunks` 為檢索索引預設 | — | 不受影響 | — |
| design 4（必備欄位） | `items`、Milvus、`index.json` 的必備欄位 | 加 `refs`、`key` | 必改 | 小 |
| design 5（撤回） | 依 `lineage_ids` 排除 | 不變；加「指向已撤回目標的引用不回傳」（Q9） | 建議改 | 小 |
| design 6（固定操作） | 三者皆 (a) | — | 不受影響 | — |
| design 7（一個 artifact 一種格式；一次發佈帶齊） | 整節以「一個 artifact 一種格式」為前提，`artifact.define(project, name, *, format, composer)` | 整節重寫為「artifact 是部件的組合」；保留快照與一起發佈的機制 | 必改 | 大 |
| design 8（快照與一致性） | 「對每個宣告的 artifact……寫進新的位置」；`artifact.check` 比對各版本的 `snapshot` | 改為逐部件寫入；寫入前加引用檢查；`check` 以部件為單位 | 必改 | 中 |
| design 9（命名與隔離） | `<h>` 以 `artifact@version` 計算 | 以 `artifact@version/部件` 計算；說明為何不共用 schema | 必改 | 中 |
| design 10（Control plane 的變更） | 兩張表加欄位 | 改為 2.2 的四張表 | 必改 | 中 |
| design 11（舊版清除） | 刪除該版本的位置 | 改為全部部件的位置 | 建議改 | 小 |
| design 12（與 `host-plugin-services` 相容） | 回傳路徑相容 | `part`、`refs` 是 payload 內的鍵，協定不變 | 不受影響 | — |
| design Risks「沒有等級之後，一個 artifact 只能整體授權」 | 規劃者建議拆 artifact，待確認 | 改為已確認（D178 第 (2) 點） | 建議改 | 小 |
| design Migration Plan | 既有 `artifacts` 補 `retrieval`、`core.compose.chunks` | 改為補 `artifact_parts` 一列（部件 `chunks`）、搬 `collection` 與 `embed_model`（Q18） | 必改 | 中 |
| design Open Questions | — | 加 Q5–Q19 中與本提案有關的 | 建議改 | 小 |
| spec「四種格式與服務」 | 「一個 artifact SHALL 恰屬一種格式」；`artifact.define(project, name, format, composer)`；兩個 scenario | 改為部件清單；scenario 改為「宣告不存在的型別」「既有的切塊集＝只有一個部件」 | 必改 | 中 |
| spec「內容由 Compose plugin 以容器的 record type 交出」 | record type 對容器 | 加對到部件的規則 | 必改 | 小 |
| spec「容器的發佈時驗證」 | 懸空的邊、欄位型別 | 加「懸空的引用」scenario（已確認的第 3 點） | 必改 | 中 |
| spec「必備欄位」「撤回的套用條件」「安全性撤回的實際刪除」 | — | 加 `refs`、`key` 屬小改；其餘不變 | 建議改 | 小 |
| spec「同一快照的一起發佈」 | 「宣告了四種格式的 project 發佈一次，四個新版本的 `snapshot` 相同」 | 改為 artifact 內全部部件同一快照；跨 artifact 依 Q5 | 必改 | 中 |
| spec「命名與隔離」 | `<h>` 為 `sha1(<artifact 名稱>@<version>)` | 加部件名 | 必改 | 小 |
| spec「舊版清除」 | collection、schema、前綴都不存在 | 改為全部部件的位置 | 建議改 | 小 |
| tasks 1.1、1.2、1.4 | 欄位、`artifact.define`、`artifact.publish(project)` | 改為四張表、部件宣告、逐部件寫入與引用檢查 | 必改 | 中 |
| tasks（新增） | — | 引用檢查與其檢驗（例如測試 composer 指向不存在的鍵時整次被拒） | 必改 | 中 |
| tasks 2.2 | `core/chunk@0` 的 schema | 加 `part`、`refs`、`key` | 建議改 | 小 |
| tasks 3.x、4.x、5.x | 測試 composer 各自一個 artifact | 改為宣告成部件；`graph_demo` 可擴成小型 GraphRAG（含引用） | 建議改 | 小 |
| tasks 6.1、6.3 | 安全性刪除與清除 | 及於全部部件 | 建議改 | 小 |
| tasks 7.1–7.3 | 文件 | 目標段落隨本表改 | 必改 | 小 |

**`access-four-formats`**（整體：中）

| 位置 | 現在寫什麼 | 怎麼改 | 標示 | 大小 |
|---|---|---|---|---|
| proposal「What Changes」第 1 點（新增的 `op`） | 依格式列出 | 依部件型別；請求加 `part`；`follow`（Q11） | 必改 | 中 |
| proposal「What Changes」`discover` 一點 | 回傳格式 | 回傳部件清單（Q12） | 必改 | 小 |
| proposal「What Changes」工具定義 | 九個工具 | 參數加 `part`；若 Q11 採用為十個 | 必改 | 小 |
| design 1（操作的形狀） | 「一個請求只對一個 artifact 操作，`search` 除外」；`artifacts` 為空時只查 `retrieval` artifact | 改為一個部件；空時查全部檢索索引部件 | 必改 | 小 |
| design 2（操作清單、`describe` 的內容） | 「格式」欄；`describe` 一個 artifact 一種形狀 | 改為部件型別；`describe` 回部件清單與各部件形狀 | 必改 | 中 |
| design 3（每筆結果必帶的資訊） | envelope 欄位 | 加 `artifact.part` | 必改 | 小 |
| design 4（合成項目） | `item_id` 由請求雜湊 | 請求含部件，不必改 | 不受影響 | — |
| design 5（把關的順序）第 3 步 | 「`op` 須屬該 artifact 的格式」 | 「屬指定部件的型別」 | 必改 | 小 |
| design 6（工具定義） | 各工具的 `inputSchema` | 加 `part` | 必改 | 小 |
| design 7（大小、分頁、時限） | — | — | 不受影響 | — |
| design 8（`discover`） | `{artifact, format, source_project, granted}` | `format` 改為 `parts` | 必改 | 小 |
| design 9（與現有程式的關係） | 讀 `location` | 讀部件版本表 | 建議改 | 小 |
| design（新增一節） | — | `follow`（若 Q11 採用） | 必改 | 中 |
| spec「四種格式的取用操作」 | `op` 與格式不符回 `bad_request`；`search` 以外恰好一個 artifact | 改為部件；加 `part` 的必填規則 | 必改 | 中 |
| spec「探索」 | `describe` 的形狀、`discover` 回格式 | 逐部件；`discover` 回部件清單 | 必改 | 中 |
| spec「每筆結果必帶的資訊」 | `artifact`（含版本） | 加部件 | 必改 | 小 |
| spec「合成項目」「Audit」「大小、分頁與時限」 | — | — | 不受影響 | — |
| spec「把關的順序」 | — | 第 3 步的用詞 | 必改 | 小 |
| spec「工具定義」 | — | 參數加 `part` | 必改 | 小 |
| tasks 1.1、5.1、5.4 | 依格式分派；`discover`；A1 的段落 | 依部件型別；部件清單；段落隨 3.1 | 必改 | 小 |
| tasks 2.x、3.x、4.x、5.2 | 各格式的檢驗 | 檢驗改以部件宣告；`TOOLS` 加 `part` | 建議改 | 小 |

**`record-access-usage`**（整體：小）

| 位置 | 現在寫什麼 | 怎麼改 | 標示 | 大小 |
|---|---|---|---|---|
| design 2 的欄位表 `resolved` | `{name, version, format}` | `{name, version, part, type}` | 必改 | 小 |
| design 2 的欄位表 `items` | `item_id` 陣列 | 跨部件的 `search` 時帶部件（2.5） | 必改 | 小 |
| spec「每筆紀錄的欄位」 | 「解析到的 artifact 名稱與版本與格式」 | 改為部件名與型別 | 必改 | 小 |
| proposal 第 12 行 | 「格式與操作」 | 用詞 | 建議改 | 小 |
| tasks | — | — | 不受影響 | — |

**`review-before-publish`**（整體：小；它與發佈的整合本來就未決）

| 位置 | 現在寫什麼 | 怎麼改 | 標示 | 大小 |
|---|---|---|---|---|
| proposal 與 design 開頭的加註第 3 點 | 與 D165 的發佈如何合併沒有設計 | 加：候選以整個 artifact（全部部件）為單位 | 建議改 | 小 |
| design 2（候選版本） | 一個候選 artifact version | 候選含全部部件 | 建議改 | 小 |
| design 3（審核的對象） | 審核者看到的是 chunk | 改為任何部件的項目 | 建議改 | 小 |
| design Risks「候選版本佔用一份 serving store」 | 定稿後刪除候選的 collection | 改為全部部件的位置 | 建議改 | 小 |
| specs | — | — | 不受影響 | — |

**`host-plugin-services`**（整體：不受影響）：協定不變，`part`、`refs` 是 payload 內的鍵。design Risks 第 170 行「把那些內容拆到別的 project／artifact」可註明拆 artifact 已確認（D178 第 (2) 點）——建議改，小（已加註）。

**`run-on-dagster`**（整體：不受影響）：沒有發佈；design 77、89 行的「誰觸發發佈」與部件無關。

### 3.3 `docs/artifact/artifact-management.md`（整體：大）

盤點時只在開頭加了註記；之後已依本表改寫正文。

| 節 | 現在寫什麼 | 怎麼改 | 標示 | 大小 |
|---|---|---|---|---|
| 開頭的前提 | 「一次發佈的四種格式取材自同一份快照」 | 改為部件與同一快照；跨 artifact 待確認 | 必改 | 小 |
| 名詞 | 「一個成品是一種格式」 | 改述；加「部件」「型別」「引用」 | 必改 | 小 |
| 1.1 四種格式、三個儲存 | 四種格式各對一種取用方式 | 改為四種部件型別；加 GraphRAG 例子 | 必改 | 中 |
| 1.2、2.1、2.2 | — | — | 不受影響 | — |
| 1.3 負責什麼 | 「四種格式同一快照」 | 用詞；加引用檢查 | 建議改 | 小 |
| 2 全貌（Mermaid 與圖表） | 交付介面「同一快照發佈」 | 用詞；圖依 3.5 重匯 | 建議改 | 小 |
| 3.3 四種格式各交什麼（含合成範例） | 五種紀錄類型 | 加 `part`、`refs`、`key`；範例加引用 | 必改 | 中 |
| 3.4 必備欄位 | 七個欄位 | 加 `refs`、`key` | 建議改 | 小 |
| 3.5 發佈前檢查 | 跨筆檢查三項 | 加引用檢查 | 必改 | 中 |
| 3.6 宣告成品 | 「名稱、格式、由哪個 Compose plugin 產生；一個 Compose plugin 可以同時輸出多種格式的紀錄，各宣告一個成品」 | 改為部件清單 | 必改 | 中 |
| 4.1 版本與 `current` | 「每次發佈產生每個成品的一個新版本」；版本記一個位置 | 版本含全部部件的位置 | 必改 | 小 |
| 4.2 同一份快照 | 同一 project 的全部成品同一快照 | 分成 artifact 內（已確認）與跨 artifact（Q5） | 必改 | 中 |
| 4.3 命名表 | `<h>` 以成品版本計算 | 以部件計算 | 必改 | 中 |
| 4.4、4.5、4.6 | 清除、撤回、發佈失敗 | 及於全部部件；引用的過濾 | 建議改 | 小 |
| 5.1 固定操作 | 「適用格式」欄；「每個操作一次對一個成品」 | 改為部件型別；加 `part`、`follow` | 必改 | 中 |
| 5.2 把關順序第 3 步 | 「操作是否屬於這種格式」 | 改為部件的型別 | 必改 | 小 |
| 5.3 上限 | — | — | 不受影響 | — |
| 5.4 取用紀錄 | 「解析到的版本與格式」 | 部件名與型別 | 必改 | 小 |
| 6 現況表 | 「成品宣告、快照、四種格式一起發佈」一列 | 改為部件宣告、引用檢查 | 必改 | 小 |
| 7.5 本期實作範圍 | 先做檢索索引 | 依 Q14 重寫 | 必改 | 中 |
| 7.8 同一 project 內不同範圍 | 待討論；「一個成品＝一個 Compose × 一種格式」 | 已確認拆 artifact；限制改由 `label` 解決 | 必改 | 中 |
| 7.10 第 4 點 追溯 | 只在 Milvus 找 | 找遍全部部件 | 建議改 | 小 |
| 8 第 9 點 | 「一個成品＝一個 Compose × 一種格式」限制拆範圍 | 不再成立，刪去或改寫 | 必改 | 小 |
| 8 第 3 點 | 兩個提案各自改發佈 | 加部件 | 建議改 | 小 |
| 9 表「同一 project 內依文件等級限制誰看得到」一列 | 拆成不同成品或 project（待討論） | 拆成品已確認 | 建議改 | 小 |
| 10.1 共同規則 | 「同一個 project 宣告的全部成品取同一份快照，一起換版」 | 改為 artifact 內全部部件；跨 artifact 依 Q5 | 必改 | 小 |
| 10.2 對照表 | 四列四種格式，新增欄寫「在 Milvus 新建一個集合」等 | 列改為四種部件型別；加一句「新增、更新、刪除都作用在整個成品的全部部件」；讀取欄加 `part`、`follow` | 必改 | 中 |
| 10.3 每種格式的差異 | 標題與用詞 | 改為「每種型別」 | 建議改 | 小 |
| 附錄 對照表 | 依據列 | 加 D178 與本文 | 建議改 | 小 |

`docs/artifact/artifact-management-qa.md`：第 2 題（「四種格式是怎麼來的？會不會之後又要加第五種？」）、第 8 題（現況）、第 9 題（「四種格式都做要多久？」）——建議改，小。

### 3.4 資料模型與 ER 產圖腳本

`docs/data-model/data-model.md`（整體：中；多數由腳本產生）

| 節 | 現在寫什麼 | 怎麼改 | 標示 | 大小 |
|---|---|---|---|---|
| 9 Control plane 的表、10 發佈後的資料 | 描述現行程式 | — | 不受影響 | — |
| 11.1 總覽（Mermaid） | `ARTIFACT_VERSION` 直接連 `ITEMS`、`INDEX_ENTRY` | 改由部件版本連；由腳本重產 | 必改 | 中 |
| 11.3 Control plane（Mermaid） | `control.artifacts` 加 `format`、`composer`；`artifact_versions` 的 `collection`→`location` | 改為 2.2 的四張表；由腳本重產 | 必改 | 小 |
| 11.4 Artifact 的四種格式（Mermaid） | 版本→各容器 | 版本→部件版本→容器；加引用關係；由腳本重產 | 必改 | 中 |
| 11.5 依元件分頁的表（第 10 列「發佈」） | 寫哪些表 | 加部件表 | 建議改 | 小 |
| 12 已確認或提案中 | `define-artifact-formats` 的四種格式、`location` | 改述 | 必改 | 小 |
| 13 第 10 點 | 版本缺 `snapshot`、`composer`、`cfg` | `composer`、`cfg` 改為逐部件 | 建議改 | 小 |

`docs/data-model/gen_er_diagram.py`（整體：中）

| 位置 | 現在 | 怎麼改 | 標示 | 大小 |
|---|---|---|---|---|
| 實體 `ARTIFACT`（第 30 行） | 加 `format`、`composer`（已確認未實作） | 拿掉這兩欄（改到部件表） | 必改 | 小 |
| 實體 `ARTIFACT_VERSION`（第 31 行） | `collection`→`location`、`composer`、`cfg` | 只留 `snapshot`、`purged_at` 等 | 必改 | 小 |
| 新實體 `ARTIFACT_PART`、`ARTIFACT_PART_VERSION` | — | 2.2 的兩張新表 | 必改 | 中 |
| 實體 `ITEMS`（第 43 行）、`INDEX_ENTRY`（第 47 行）、`PUBLISHED_ITEM` | 必備欄位 | 加 `refs`、`key` | 必改 | 小 |
| 關係 P6、P7、P14（第 75–83 行） | 由 `ARTIFACT_VERSION` 經 `location` 連 | 改由 `ARTIFACT_PART_VERSION` | 必改 | 小 |
| 關係（新增） | — | 引用（`refs` → 目標部件的鍵） | 建議改 | 小 |
| 第 3 頁「Control plane」（約 321–356 行，含註記 `cp-n5`） | `collection` 改名 `location` 的提案註記 | 改為部件表 | 必改 | 小 |
| 第 4 頁「Artifact 格式」（約 359–399 行） | 版本→四種容器 | 版本→部件版本→容器 | 必改 | 中 |
| Mermaid 產生（約 445 行，11.4 的實體清單） | — | 加新實體 | 必改 | 小 |
| 元件頁 2 Control plane、10 發佈（約 575–601、701–744 行） | 版本表與四種容器 | 加部件表；發佈頁加引用檢查的註記 | 必改 | 中 |
| 元件頁 1 對照表（約 532、539 行）、4 Access layer（約 616–639 行） | 讀寫的表 | 加部件表 | 建議改 | 小 |
| 匯出的 PNG | `er-1`、`er-3`、`er-4`、`er-c-01`、`er-c-02`、`er-c-04`、`er-c-10` | 重匯 | 必改 | 小 |

### 3.5 `docs/architecture/` 的圖、腳本與文件

| 檔案與位置 | 現在 | 怎麼改 | 標示 | 大小 |
|---|---|---|---|---|
| `gen_behavior/artifact_system.py` 第 1 頁（系統架構總覽，`page1`） | 資料負責人「宣告成品」、發佈「取同一份快照」 | 用詞；宣告部件清單 | 建議改 | 小 |
| 同上第 2 頁（元件，`page2`） | 「寫入器（每種格式一個）」、「宣告成品：名稱、格式、Compose plugin」、版本表、「四種格式各自的固定查法」、「目錄與描述」 | 改為部件宣告與部件版本表；加「引用檢查」元件；查法依型別，加 `follow`（若 Q11） | 必改 | 中 |
| 同上第 3 頁（資料流，`page3`） | M1「發佈、宣告成品」 | 用詞 | 建議改 | 小 |
| 同上第 4 頁（介面一覽，`page4`） | `define` 的輸入「格式」；`publish` 一次發佈全部成品；取用操作表的「適用格式」 | 改為部件；加 `follow` | 必改 | 中 |
| 同上第 5 頁（發佈失敗，`page5`） | 六步，寫入「三種儲存」 | 加引用檢查一步；寫入改為逐部件 | 必改 | 小 |
| `gen_behavior/seq.py` 序列 5（`seq5`，「同一快照發佈四種格式」） | 讀宣告的 artifact（format、composer），平行寫各格式 | 改為逐部件寫入、加引用檢查；跨 artifact 依 Q5 | 必改 | 中 |
| `gen_behavior/seq.py` 序列 1（`seq1`，一次查詢） | 把關順序 | 請求帶 `part`；第 3 步的用詞 | 建議改 | 小 |
| `gen_behavior/seq.py` 序列 4（`seq4`，現行發佈） | 現行程式 | — | 不受影響 | — |
| `gen_behavior/state.py` 狀態 4（`state4`，artifact 版本） | 「移動各 artifact 的 current」；依據文字「四種格式」 | 版本的狀態不變；文字依 Q5 改 | 建議改 | 小 |
| `gen_behavior/state.py` 狀態 5（grant） | grant 的對象是 artifact | — | 不受影響 | — |
| `gen_behavior/swim.py` 泳道 1 的依據文字、泳道 4（撤回） | 「四種格式」；撤回在各容器排除 | 用詞；撤回加引用的過濾 | 建議改 | 小 |
| `architecture.drawio` 第 2 頁（容器） | 標籤「四種格式」 | 用詞 | 建議改 | 小 |
| 匯出的 PNG | `artifact-1`–`artifact-5`、`sequence-1`、`sequence-5`、`state-4`、`swimlane-4`、`c4-2-container` | 重匯 | 必改 | 小 |
| `architecture/README.md` 第 2 節表（Pipeline 服務、Access layer 兩列）、存取層的操作一段、已知落差 G9、第 6 節「成品管理系統」 | 「四種格式」 | 用詞；G9 改述 | 建議改 | 小 |
| `architecture/threat-model.md` 標題與 2.3 | 「artifact 的四種格式」 | 用詞；引用可能透露已撤回的鍵（已由 Q9 處理） | 建議改 | 小 |
| `interfaces/interface-agent-team.md` 4.1 envelope | `artifact` 無部件 | 加 `part` | 必改 | 小 |
| 同上 4.3 提案中的操作 | 依格式的 `op` 表 | 依部件型別；`part`、`follow` | 必改 | 中 |
| 同上 5.4 取用紀錄、第 7 節第 7 項 | 「格式」；`artifacts` 為空時只查檢索索引格式 | 用詞 | 建議改 | 小 |

### 3.6 `docs/architecture/explorer.html`（整體：中；盤點時只重跑了文件包，之後已依本表改寫）

| 位置 | 現在 | 怎麼改 | 標示 | 大小 |
|---|---|---|---|---|
| 節點 `serving`「成品儲存」與四個子節點 `fIndex`、`fTable`、`fFiles`、`fGraph`（約 321、386–392 行）及其說明（約 795–798 行） | 四種格式各一格 | 改為四種部件型別；加一句「一個成品是若干部件的組合」，或加一個 GraphRAG 例子 | 必改 | 中 |
| 節點 `publish` 與步驟 `p3`「寫檢索索引」、`p4`「寫表格、檔案、關係圖」（約 333、374–376 行） | 依格式分兩步寫 | 改為逐部件寫；加引用檢查一步 | 必改 | 小 |
| 節點 `compose`（約 365 行）、`a3`（約 403 行） | 用詞 | 用詞 | 建議改 | 小 |
| 導覽路線 ①（約 543 行）、②「成品怎麼存、怎麼給」（約 547–562 行） | 「四種格式」「一次發佈把同一個 project 宣告的全部成品一起換版」「四種格式都從這一份取材」 | 改為部件；跨 artifact 依 Q5 | 必改 | 中 |
| 成品 CRUD 檢視：`GATE`、`B_PUB`、`B_READ`、`B_DEL`（約 887–893 行）、`crudU`（約 894 行，「任一種格式寫入失敗」）、`CRUD` 四列（約 902–951 行）、`CRUD_NODE`（約 953 行） | 每列一種格式 | 列改為部件型別；說明「新增、更新、刪除作用在整個成品的全部部件」；讀取加 `part`、`follow` | 必改 | 中 |
| 文件與圖總覽中本文的位置（`DP` 對照，約 999 行） | 沒有本文 | 把本文掛到 `serving` 或 `publish` 的說明欄 | 建議改 | 小 |
| `explorer-docs.js` | — | 每次改文件後重跑 | 不受影響 | — |

### 3.7 `slides-artifact.html`（整體：大；pptx 兩份由它產生，跟著重做）

| 張 | 標題 | 怎麼改 | 標示 | 大小 |
|---|---|---|---|---|
| 1 | 封面 | — | 不受影響 | — |
| 2 | 「使用資料的 agent 有四種查資料的方式，所以成品有四種格式」 | 主訊息改為「四種基本型別，成品是它們的組合」，加 GraphRAG 例子 | 必改 | 大 |
| 3 | 內容與誰能拿由資料負責人決定 | 加「誰能拿以整份成品為單位」 | 建議改 | 小 |
| 4 | 一套成品管理系統夾在中間 | — | 不受影響 | — |
| 5 | 各自連儲存會失控 | 用詞 | 建議改 | 小 |
| 6 | 資料負責人只要交出來 | 加部件標籤與引用 | 建議改 | 小 |
| 7 | 「每次發佈是一個新版本：四種格式一起換」 | 改為「全部部件一起換」，跨成品依 Q5 | 必改 | 中 |
| 8 | 資料關係（一）：版本與目前版 | 版本底下多一層部件 | 必改 | 中 |
| 9 | 資料關係（二）：「每個版本底下，四種格式各存什麼」 | 改為每個部件各存什麼，加引用 | 必改 | 大 |
| 10 | 撤回 | 加引用的過濾 | 建議改 | 小 |
| 11 | 取用關卡 | 第 3 步用詞 | 建議改 | 小 |
| 12 | 許可連起團隊與成品 | 許可涵蓋全部部件（已確認） | 建議改 | 小 |
| 13 | 每種格式只開放幾種固定查法 | 依型別；加 `part`、`follow` | 必改 | 中 |
| 14 | 新增與更新都是整批發佈 | 作用在全部部件 | 必改 | 中 |
| 15 | 目前只有檢索索引能用 | 用詞 | 必改 | 小 |
| 16 | 取捨 | 加「整份授權、不能只給一個部件」 | 建議改 | 小 |
| 17、18 | 請您決定 | 本期範圍依 Q14；加 Q5、Q11 | 必改 | 中 |
| 19–24 | 附錄（各圖） | 依 3.4、3.5 重匯的圖更新；附錄 4（第 22 張）標題「四種格式各存在哪」要改 | 必改 | 小 |

### 3.8 現行程式（只盤點，本輪不改）

| 檔案 | 函式或表 | 現在 | 新模型要怎麼改 | 標示 | 大小 |
|---|---|---|---|---|---|
| `packages/kmp-platform/src/kmp_platform/artifact.py` | `publish(project, artifact)`（第 35–80 行） | 只收 `<project>/chunks`；`<h>` 以 `artifact@version` 算；寫一個 collection；寫 `artifact_versions(name, version, collection, embed_model)` | 讀部件宣告、逐部件寫、引用檢查、寫部件版本表。（D165 的一次發佈本來就未實作，這裡與它一起做） | 必改 | 大 |
| 同上 | `resolve(ref)`（第 83–88 行） | 回一個 `collection` 與 `embed_model` | 回部件清單與各自的位置 | 必改 | 中 |
| 同上 | `versions(name)`（第 91–92 行） | 回 `collection` | 回各部件的位置 | 必改 | 小 |
| 同上 | `lineage_of`、`_upstream` | 出處 | — | 不受影響 | — |
| `packages/kmp-platform/src/kmp_platform/access.py` | `query`（第 26–46 行） | 每個 artifact 一個 collection；envelope 補 `{name, version}` | 逐檢索索引部件查；envelope 補 `part`；`request.part` | 必改 | 中 |
| 同上 | `_search`（第 15–23 行） | 讀 `found["collection"]`、`embed_model` | 改讀部件的位置 | 必改 | 小 |
| 同上 | `trace`（第 49–58 行） | 逐版本讀 `collection` | 逐版本逐部件 | 必改 | 小 |
| 同上 | `_is_caller` | 成員檢查 | — | 不受影響 | — |
| `packages/kmp-platform/src/kmp_platform/control.py` | 表 `control.artifacts`（第 21 行） | `name, project, current` | 不變 | 不受影響 | — |
| 同上 | 表 `control.artifact_versions`（第 22 行起） | `collection`、`embed_model` | 移到部件版本表 | 必改 | 中 |
| 同上 | 新表 `artifact_parts`、`artifact_part_versions` | — | 新增 | 必改 | 中 |
| 同上 | `grant`、`grants`、`members`、`audit` | — | — | 不受影響 | — |
| `packages/kmp-platform/src/kmp_platform/driver.py` | `publish = staticmethod(artifact.publish)`（第 22 行） | 兩個參數 | 隨 `publish` 的簽名 | 建議改 | 小 |
| `tests/`（本輪不動） | `test_platform.py` 以 `artifact.publish(dp, f"{dp}/chunks")` 發佈（第 92–93、141、422–436、532 行等） | — | 隨簽名調整；行為不變 | 建議改 | 小 |

### 3.9 摘要

- **必改**：106 列（3.1–3.8 各表中標「必改」的列；建議改 54 列，不受影響 26 列）。**大改**（主軸改變）的四處：`define-artifact-formats` design 7；`artifact.py` 的 `publish`；`slides-artifact.html` 第 2、9 張。整份來看，`define-artifact-formats`、`artifact-management.md`、`slides-artifact.html` 三者是大改，其餘是中或小。
- **建議改**：主要是用詞（「格式」→「型別」「部件」）與「及於全部部件」的補述。
- **不受影響**：撤回的依據（`lineage_ids`）、把關順序的其他步、合成項目、分頁與上限、grant 與 catalog 的資料表、`host-plugin-services` 與 `run-on-dagster`。

---

## 4. 與現有設計衝突或需要重新想的地方

1. **Grant 的粒度。** 已確認只到 artifact。後果：拆範圍只能拆 artifact，所以同一批紀錄要能進兩個 artifact（Q7）；原本 D165 用來排除 (c)「一個 artifact 含多種格式」的理由（「grant 無法只給其中一種格式」）現在是接受的代價。`review-before-publish` 的審核 grant 也以整個 artifact 為對象。
2. **同一 project 多個 artifact 的快照規則（Q5）。** 保留（建議）的代價：任一個 artifact 的任一個部件寫入失敗或引用檢查不過，整個 project 這次都不換版。改為各自發佈的代價：兩個 artifact 共用同一批紀錄（Q7 的拆範圍）時，取用方同時看兩個會看到不同時點的內容。
3. **`trace` 與 `based_on` 的形狀。** `item_id` 仍是 `rid`；同一筆紀錄可以出現在兩個部件（Q7），所以「一個 `item_id` 屬於哪個部件」不再唯一。`trace` 回的 lineage 只由紀錄決定，不受影響；`based_on` 是同一次請求中同一個部件的 id，也不受影響。受影響的是取用紀錄：跨部件的 `search` 只記 `item_id` 會分不出來源，所以要帶部件（2.5）。
4. **命名長度上限。** 每個部件一個位置時，名稱長度與現在相同（schema 26 字元、表名 `t_` 加 48 字元）。若改為一個版本共用一個 schema，表名要加部件前綴，會超過 PostgreSQL 的 63 bytes（2.2）。Milvus collection 名與 MinIO 前綴沒有這個問題。
5. **既有的 `<project>/chunks` 怎麼過渡（Q18）。** 建議：在 `artifact_parts` 補一列（部件 `chunks`、檢索索引、`core.compose.chunks`），把 `artifact_versions.collection`、`embed_model` 搬到部件版本表；Milvus 裡的資料不重寫。回傳項目的部件名在查詢時補上，與現在 `artifact` 的名稱與版本在查詢時補上相同（`access.query`）。`core.compose.chunks` 的輸出不帶 `part`，照舊落到唯一的部件；現有測試的行為不變。
6. **平台保留鍵與自訂鍵衝突。** `core/chunk@0` 目前規定「`text` 以外的鍵由資料負責人自訂、原樣附在結果上」；保留 `part`、`refs`、`key` 會使用到這些鍵的既有輸出改變意義。目前唯一的輸出 `{text, unit}` 不受影響，且 `core/chunk@0` 為 alpha。另一個做法是把它們放在 record 層（plugin 回傳的 `Draft` 加欄位），但那要改 A1 5.3 的回傳介面與服務型 plugin 的協定，成本較高（Q6、Q8）。
7. **D83 的版本身分。** `(snapshot, composer@version, cfg)` 改為「一個快照、每個部件一組 composer 與 cfg」（Q15）。A1 第 6 節的 JSON 範例與 `define-artifact-formats` design 10 都要改。
8. **`discover` 與 D169 的界線（Q12）。** D169 把表名、欄名等形狀歸為內容、要 grant 才看得到；部件的名稱與型別是資料負責人宣告的，性質與 artifact 名稱相同。若部件名本身可能敏感，只能請資料負責人命名時避開，或 `discover` 只列型別。
9. **發佈失敗的清理與原子性。** 一次發佈要建的位置隨部件數增加；「寫入中」的登記（`design-notes.html` 第 12 節「架構審查」第 4 項）更必要。引用檢查放在寫入之前、只看紀錄，不合格時不建任何位置。
10. **語意一致性。** 原本「各格式在語意上是否矛盾由 data owner 負責」（`artifact-management.md` 4.2）。引用檢查讓平台多保證一件事：被引用的鍵存在；內容是否一致仍由資料負責人負責。
11. **取用的往返次數。** GraphRAG 式的取用要連續呼叫多個查法（1.1 的例子是四次），每次都走完整把關、各記一筆取用紀錄、各受 10 秒時限。這是固定查法（D166）的既有取捨，部件化之後更常發生；是否需要一次走完的複合查法，不在本輪範圍（Q23）。
12. **用詞撞名（Q19）。** 「部件」已用於 Extract 的子步驟（D118、`extract-components`、explorer 的導覽文字）。

---

## 5. 待需求方確認的問題

Q1–Q4 已確認（需求方 2026-12-10，原話：「好 都按照你的建議」），列出以便對照：

| # | 問題 | 結論 |
|---|---|---|
| Q1 | 同一個 artifact 內同一型別可以有多個部件嗎？ | 可以，各有名稱 |
| Q2 | Grant 的粒度到部件嗎？ | 只到 artifact；不同範圍拆成不同 artifact |
| Q3 | 部件之間可以互相引用嗎？ | 可以；發佈時平台檢查引用存在，不合格整次不上架 |
| Q4 | 要不要「成品樣板」？ | 先不做；資料負責人直接宣告部件清單 |

以下**全部待確認**。Q5 是規劃者原本提出的第 5 點中「跨 artifact」的部分（artifact 內同一快照已確認，見第 0 節）；Q6–Q19 是盤點時發現的；Q20–Q23 是依本文改寫提案、文件與圖之後發現的。建議都是規劃者的建議。

**Q5　跨 artifact 的快照。** 同一 project 的全部 artifact 是否仍取同一快照、一起發佈？
- (i) 保留（D165 原規則）；(ii) 各 artifact 各自發佈，只保證 artifact 內同一快照。
- 建議 (i)：設計與提案已是這樣，沒有壞處；拆範圍（Q7）時兩個 artifact 共用紀錄，(ii) 會讓它們不同步。代價：任一個 artifact 失敗，整次不生效。

**Q6　紀錄怎麼對到部件。**
- (a) 部件宣告寫（composer、型別、選填的標籤），紀錄以平台保留鍵 `part` 帶標籤；(b) 紀錄一律帶 `part`；(c) 一個部件只能有一個 composer、一個 composer 對一種型別只能餵一個部件。
- 建議 (a)：既有的 `core.compose.chunks` 不用改；(b) 要改所有 composer；(c) 做不出 1.1 的 `communities`（同一個 composer 輸出兩種用途的檢索索引時要拆成兩個 plugin）。

**Q7　同一筆紀錄能否進多個部件或多個 artifact。**
- (a) 可以，由各部件宣告各自選取；(b) 不可，一筆紀錄只屬一個部件。
- 建議 (a)：拆範圍（Q2 的後果）時常需要，例如公開版與完整版共用同一批段落。代價：`item_id` 不再唯一對到一個部件（第 4 節第 3 點）。

**Q8　引用的表示法。**
- (a) 平台保留的 `refs: [{part, key}]`，鍵由資料負責人給（節點 `key`、表格列的 `key`、檔案 `path`、段落的 `key`）；(b) 引用寫在自訂欄位裡，平台不檢查；(c) 以 `rid` 引用。
- 建議 (a)：已確認要檢查，平台必須知道引用在哪；(c) 做不到，`rid` 在提交時才配發。

**Q9　被引用者撤回之後。**
- (a) 取用時從 `refs` 拿掉看不到的目標；(b) 照原樣回傳引用。
- 建議 (a)：與 graph 的邊相同（D168），不透露被撤回的鍵。

**Q10　能否跨 artifact 引用。**
- (a) 不可；(b) 可以，取用時只跟到呼叫者有 grant 的 artifact。
- 建議 (a)：兩邊 grant 不同；Q5 若選 (ii) 也無從保證同一快照；發佈檢查只在一個 artifact 內就夠。

**Q11　取用時沿引用走。**
- (a) 新增固定查法 `follow`（提案，2.4）；(b) 不新增，由取用方以既有查法自己查。
- 建議 (a)：既有查法沒有「依鍵查」，檢索索引尤其做不到。

**Q12　`discover` 是否列出部件。**
- (a) 列出名稱與型別；(b) 只列型別；(c) 都不列，要 grant 後以 `describe` 看。
- 建議 (a)：名稱與型別是宣告的資料，與 artifact 名稱同級，讓取用方申請前知道成品有什麼；形狀仍要 grant。
- 與 D169「形狀要 grant 才看得到」的關係：D169 把表名、欄名、節點種類歸為內容，沒有 grant 的人看不到；部件名卻在 `discover` 中對所有人列出，而部件名常會透露內容的性質（例如取名為某個專案代號）。(a) 之下這條界線靠資料負責人命名時避開，平台不檢查；擔心的話選 (b)，部件名改到 `describe`（要 grant）才看得到。

**Q13　部件清單能否在版本之間改變。**
- (a) 可以，自下次發佈生效，每個版本記自己的部件清單；(b) 宣告後不可改，要改就另開 artifact。
- 建議 (a)：鎖定舊版的取用方照樣看到舊清單；改型別視為移除再新增。

**Q14　本期實作範圍（`design-notes.html` 第 12 節「架構審查」第 14 項在新模型下）。**
- (a) 共通部分（部件宣告、部件版本、快照、撤回過濾、引用檢查）加檢索索引型別，其餘三種型別等第一個要用的資料負責人；(b) 以 GraphRAG 為第一個成品，關係圖、表格、檢索索引三種一起做；(c) 四種都做。
- 建議 (a)，除非需求方指定 GraphRAG 為第一個要上線的成品，那就 (b)。引用檢查只有兩種以上型別時才驗證得到，(a) 只能以測試用 composer 驗證。

**Q15　一個 artifact 的部件能否來自不同 composer。**
- (a) 可以；(b) 一個 artifact 只有一個 composer。
- 建議 (a)：1.1 的 `passages` 用內建切塊、其餘用資料負責人的服務；代價是版本要逐部件記 composer 與 `cfg`（D83 的修正）。

**Q16　沒有資料的部件能否發佈。**
- (a) 可以，`describe` 回 0；(b) 拒絕發佈。
- 建議 (a)：撤回之後部件本來就可能是空的；被引用的部件為空時引用檢查自然不過。

**Q17　部件名稱與位置。**
- 名稱：建議 `^[a-z][a-z0-9_]{0,23}$`，artifact 內唯一。位置：(a) 每個部件一個位置，`<h>` 由「artifact 名稱@版本/部件名」算；(b) 一個版本一個位置，部件以前綴區分。
- 建議 (a)：既有各型別的規則原封不動，清除就是逐部件刪；(b) 會超過 PostgreSQL 的名稱上限（第 4 節第 4 點）。

**Q18　`<project>/chunks` 的過渡。**
- (a) 視為已宣告、只有一個部件 `chunks` 的 artifact，既有版本搬到部件版本表，不重寫資料；(b) 要求資料負責人重新宣告並重新發佈。
- 建議 (a)：現有測試與查詢行為不變（第 4 節第 5 點）。

**Q19　用詞。**
- 「部件」已用於 Extract 的子步驟（D118）。(a) 文件寫「成品部件」，程式與契約用 `part`；(b) 改用其他中文詞（例如「組成」）；(c) 照用「部件」。
- 建議 (a)。

**Q20　內建切塊 plugin 不產生引用。**
- 內建的 `core.compose.chunks` 只輸出 `{text, unit}`，不帶 `refs` 也不帶 `key`。所以它產生的部件（例如 1.1 的 `passages`）既不能引用別的部件，也不能被引用；1.1 早先的草案畫了「`passages` 的段落引用 `entities` 的節點」，做不到，已刪去。
- 選項：(a) 內建 plugin 維持不變，需要引用的段落由資料負責人自己的 Compose 產生；(b) 內建 plugin 為每段加上可預測的 `key`（例如由 Densify 單元的 id 算出），讓別的部件可以引用段落，但它仍不產生 `refs`（它不知道其他部件的鍵）；(c) 內建 plugin 接受設定、依規則產生 `refs`。
- 建議 (a)：內建 plugin 是最小的預設；(b) 要別的 composer 事先知道段落的鍵怎麼算，等於把內建 plugin 的內部規則變成契約，等第一個需要的資料負責人出現再做；(c) 等於替資料負責人做語意判斷。段落與實體的關聯可先經出處（兩者的 lineage 指向同一個上游單元）以 `trace` 找到。

**Q21　撤回可能使引用檢查擋下整次發佈。**
- 撤回或刪除一份來源後，下次發佈時被引用的部件可能少了某些鍵，甚至全空（Q16）；引用它們的部件若來自另一個 composer、還留著舊引用，引用檢查不過，整次發佈被拒（已確認的第 3 點）。撤回本身在取用時立即生效，不受影響；受影響的是之後的每一次發佈，直到引用方的 composer 改好。Q5 選 (i) 時，同一 project 的其他 artifact 也一起換不了版。
- 選項：(a) 照已確認的規則整次拒絕，錯誤列出懸空的引用，由資料負責人修 composer；另提供只檢查不寫入的預檢（`artifact.check` 的發佈前版本），讓資料負責人先看到；(b) 發佈時自動丟掉懸空的引用、照常上架，只回報警告；(c) 只有同一個 composer 產生的引用嚴格檢查，跨 composer 的引用懸空時丟掉。
- 建議 (a)：(b)、(c) 改變了已確認的「不合格整次不上架」，要需求方重新決定；(a) 不改規則，只把問題提前讓資料負責人看到。建議同時在文件中提醒資料負責人：跨 composer 的引用最容易懸空，能由同一個 composer 產生引用的兩端就由同一個產生（1.1 的引用都在 `demo.compose.graph` 內）。

**Q22　審核候選（`review-before-publish`）與 Q5 的關係。**
- `review-before-publish` 已改為候選以整個 artifact（全部部件）為單位。Q5 若選 (i)（同一 project 的全部 artifact 一起發佈），候選也要一起：一次產生全部 artifact 的候選、一起定稿，否則定稿時各 artifact 的快照不同；若選 (ii)，候選可逐 artifact 產生、逐個定稿。
- 選項：(a) 候選跟隨 Q5：(i) 時一次候選全部 artifact，任一個審核不過全部不定稿；(b) 候選一律逐 artifact，定稿時才檢查快照相同，不同就要求重做候選。
- 建議 (a)：與發佈的規則一致，不多一種狀態；代價是 (i) 之下一個 artifact 的審核拖住整個 project。審核與發佈如何合併本來就未設計（`review-before-publish` design 開頭第 3 點），這題併入那裡一起決定。

**Q23　一次 GraphRAG 式的取用要多趟、各留一筆紀錄。**
- 1.1 的典型取用是 `search` → `follow` → `traverse` → `select` 四次呼叫，每次各走完整把關、各受 10 秒時限、各記一筆取用紀錄。事後看取用紀錄，分不出這四筆屬於同一次提問；量與延遲都是單一查詢的數倍。
- 選項：(a) 維持固定查法（D166），多趟是既有取捨；(b) 請求加選填的關聯 id（例如 `correlation_id`），原樣記入取用紀錄，讓事後能把同一次提問的多筆串起來，平台不解讀；(c) 新增一次走完的複合查法。
- 建議 (a)，加上 (b)：(b) 是 additive 的一個欄位，不改把關與查法；(c) 要平台理解組合的語意，違反「平台不認識 graphrag 這類組合」（已確認的第 4 點），等量測到延遲真的不夠再談。
