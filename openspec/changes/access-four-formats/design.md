## Context

> **2026-12-10 範圍變更（D178）**：artifact 改為若干成品部件（`part`）的組合，四種格式是部件的型別（已確認、未實作：方向與 D178 第 (1)–(4) 點——同型別可多個部件且各有名稱；grant 只到 artifact；部件間可互相引用、發佈時檢查；不做樣板）。本設計中凡寫「artifact 的格式」之處改為「所指定部件的型別」：第 1、2、3、5、6、8、9 節依此改寫，新增第 10 節（`follow` 與引用的過濾）。依 D178 的待確認點寫成的細節是**提案，待需求方確認**，以「（Qn）」標出（Q7、Q9、Q11、Q12；`docs/archive/composite-artifact-impact.md` 第 5 節）。其餘決定的既有狀態不變。

`define-artifact-formats` 定了四種格式的容器（Milvus collection、PostgreSQL 的版本 schema、MinIO 的版本前綴；D178 之後每個成品部件版本一個）、每筆資料的必備欄位（`rid`、`classification`、`review`、`state`、`locators`、`lineage`、`lineage_ids`），以及撤回在查詢時的套用條件（該 change 的 design 4、5；原本還有 classification 上調，已移除（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant））。它把 access layer 的新操作、Discover 與 MCP tool 定義留給本 change（該 change 的 design 1、Open Questions）。

已確認、本 change 直接沿用的決定：

| 決定 | 內容 | 需求方原話 |
|---|---|---|
| D162 | 四種格式由 agent 取用資料的方式定義：相似度與關鍵字檢索、下條件查詢、逐層瀏覽閱讀、沿關係遍歷 | 「是的 我是從agent調用資料的方式定義出這4種資料格式的」 |
| D163 | 消費端一律經 access layer，不直接連三個服務 | 「一律經過存取層」 |
| D166 | 只開固定操作：RDB 結構化查詢（表、欄、條件、分組、聚合、排序、筆數），檔案系統列目錄與讀檔，graph 依種類與屬性查找、有深度上限的沿邊遍歷；不開任意 SQL、預簽名網址、圖查詢語言；聚合之前加上撤回與審核狀態的過濾 | 「好 下一步」 |
| D79 | 收緊（撤回、grant 撤銷）立即生效，及於所有版本含已鎖定者；原列的 classification 上調已移除（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant） | — |
| D88 | 所有回傳項目是同一個 envelope | — |
| D104 | 未上 catalog 的 artifact 對沒有 grant 的人與「不存在」無法區分 | — |
| 2.3 | Audit 不可關閉；原列的 label propagation（多來源合成時 classification 取最高）已由 D177 取代 | — |

現況（程式）：

- `access.query(principal, access_project, artifacts, request, *, on_behalf_of)` 回傳 `{status, items}`，`status` 為 `ok`、`no_grant`、`not_found`；`artifacts` 為空時查該調取 project 有 grant 的全部 artifact（第 12 節第 12 點的暫定）；每次呼叫寫一筆 audit（操作名稱 `query`、回傳的 `item_id`）。`trace` 只讀發佈的 lineage。`discover` 只有簽名，`CatalogEntry` 只有 `artifact`。
- （2026-12-09：agent runtime 已劃出本平台範圍，D173；以下一點只描述現有程式。）`agent_runtime` 的 `ctx.knowledge` 只有 `query`、`trace`；回傳的 envelope 記入已讀集合，`emit` 的 classification 取已讀集合最高者，引用須在已讀集合內。
- A1 7.3 的 `query` 簽名為 beta；7.1 envelope 為 stable，第 9 節規定 stable 項目變更須附 migration。

MCP 的外部依據（2026-12-09 查官方規格，現行版本 2026-07-28，`modelcontextprotocol.io/specification/2026-07-28/server/tools` 與 `schema`）：

- Tool 的欄位：`name`（必填）、`title`、`description`、`inputSchema`（必填，根必須是 `type: "object"`，預設 JSON Schema 2020-12）、`outputSchema`（選填；有它時 server 回傳的 `structuredContent` MUST 符合）、`annotations`、`icons`、`_meta`。
- 名稱 SHOULD 為 1–128 字元，只用英數、`_`、`-`、`.`，區分大小寫。
- `tools/list` 的結果 MUST NOT 隨連線而變，MAY 隨請求帶的授權而變；SHOULD 以固定順序回傳；以不透明的 `cursor`／`nextCursor` 分頁。
- `tools/call` 的結果：`content`（必填）、`structuredContent`（選填）、`isError`。回傳結構化結果時 SHOULD 同時在 `content` 放一份序列化的 JSON 文字。工具本身的錯誤（輸入驗證、業務邏輯）SHOULD 以 `isError: true` 放在結果裡，讓 model 能自行修正；找不到工具、請求格式錯誤才用協定層錯誤。
- `annotations`（`readOnlyHint`、`destructiveHint`、`idempotentHint`、`openWorldHint`）都只是提示，client MUST 視來自不受信任 server 的為不可信。
- 協定沒有 session；跨呼叫的狀態以明確的 handle 傳遞，規格建議 server 每次呼叫都對 handle 重新驗證授權（handle 是名稱，不是能力）。
- Server MUST 驗證所有輸入、做存取控制、限制呼叫頻率、清理輸出。

## Goals / Non-Goals

**Goals:**
- RDB、檔案系統、graph 各有 D166 所列的操作，四種型別都有「裡面有什麼」的 `describe`，並實作 `discover`。
- 一個 artifact 有多個部件時，每個請求指定部件、每筆結果標出部件；可沿部件間引用取項目（`follow`，提案）。
- 新操作與現有檢索同一個形狀：同一個 `query`、同一個 envelope、同一條把關路徑與 audit。
- 每一步把關（grant、版本、撤回、審核狀態、audit）在每個操作上的位置寫清楚，聚合在過濾之後。
- 依現行 MCP 規格寫出工具定義，agent 拿到就能用。（待需求方確認是否仍由本平台交付，D171、D173。）
- 最簡單可行的大小、分頁、時限規則。

**Non-Goals:**
- 檢索的排序品質、rerank、混合檢索的參數（需求方規定檢索暫不做；`search` 原樣沿用）。
- MCP 的傳輸、連線與授權流程（A1 的「各協定 binding 的細節」不在範圍）；`request_grant`、`report`。
- Rate limit 與 quota（第 7.2 節第 33 項）；handling rules（D101；D177 之後不再有依等級的處理規則）。
- 二進位檔（`asset`）的內容交付。
- Join、子查詢、任意運算式。

## Decisions

### 1. 操作的形狀：沿用 `query`，以 `request.op` 區分（D168，待需求方確認）

選項：(a) 沿用 A1 7.3 的 `query(artifacts, request, *, review)`，`request.op` 區分操作，沒寫 `op` 時為檢索；(b) 每種格式在 A1 7.3 加新方法（`select()`、`list()`、`read()`、`match()`、`traverse()`）。

建議 (a)：A1 7.3 第 2 點本來就寫「`request` 的內容依 artifact 格式而定」，(a) 只補內容，不改 beta 的簽名；grant、版本解析、audit（D174 後改為取用紀錄）、已讀集合（`agent_runtime`，已隨 D173 劃出範圍）、不洩漏存在性都已在 `query` 這條路上，新操作不必各自再接一次。(b) 的好處是型別較清楚，但 agent 面對的是工具（第 6 節），名稱在那一層已經分開；SDK 以每個 `op` 一個 `TypedDict` 補型別。

一個請求只對一個 artifact 的一個成品部件操作，`search` 除外（沿用現況，可同時查多個檢索索引部件並合併）。部件以 `request.part` 指定（提案，D178 之後）：

- `search`：`part` 選填，只在恰好指定一個 artifact 時可帶；省略時查所指定 artifact 的全部檢索索引部件；`artifacts` 為空時查呼叫者有 grant 的全部 artifact 中的全部檢索索引部件（現況是全部有 grant 的 artifact，目前每個都只有一個檢索索引部件 `chunks`，行為不變）。
- 其他操作：恰好指定一個 artifact；該 artifact 只有一個該型別的部件時可省略 `part`，否則必填；`describe` 的 `part` 選填（第 2 節）；`follow` 適用全部型別，只在 artifact 只有一個部件時可省略 `part`。
- `op` 與所指定部件的型別不符、`part` 不存在於解析到的版本、或省略 `part` 而該型別的部件不只一個時，回 `bad_request`（把關第 3 步，在 grant 檢查之後）。錯誤訊息列出這份 artifact 中該型別的部件，平台產生的部件分開列。沒有該型別的部件時，訊息明說沒有，並列出全部部件與型別（D275，需求方 2026-12-29 同意）。

### 2. 操作清單

`artifact` 為 A1 7.3 第 1 點的 `ArtifactRef`：`name` 跟隨 `current`，`name@version` 鎖定。每個操作另可帶 `review`（`any` 或 `human-reviewed`，A1 7.3）與 `part`（第 1 節）。下表的「型別」是所指定部件的型別（D178 之前稱格式）。

| 型別 | `op` | `request` 的其他鍵 | `items` 的內容 |
|---|---|---|---|
| 全部 | `describe` | — | 一筆合成項目（4），`content` 見下 |
| `retrieval` | `search`（預設） | `text`、`top_k`（預設 5，上限 50） | 切塊的 envelope，與現況相同 |
| `rdb` | `select` | `table`；`columns`（預設全部）；`where`：`[[欄, 運算子, 值]…]`，條件之間為 AND；`group_by`：`[欄…]`；`aggregate`：`[{fn, column, as}…]`；`order_by`：`[[欄或別名, "asc"｜"desc"]…]`；`limit`；`cursor` | 沒有 `group_by`、`aggregate`：每列一筆，`content` 為 `{table, values}`，`values` 只含選取的欄。有：每組一筆合成項目，`content` 為 `{table, group: {…}, values: {別名: 值}, rows: n}` |
| `files` | `list` | `prefix`（目錄，預設根目錄）；`limit`；`cursor` | 該層的檔案每個一筆，`content` 為 `{path, media_type, size}`；子目錄每個一筆合成項目，`content` 為 `{path, kind: "dir", files: n}` |
| `files` | `read` | `path`；`offset`（字元，預設 0） | 一筆，`content` 為 `{path, media_type, text, offset, total}`；`asset` 檔為 `{path, media_type, size, binary: true}`，不含內容 |
| `graph` | `match` | `kind`；`props`（物件，以「包含」比對）；`limit`；`cursor` | 每個節點列一筆，`content` 為 `{key, kind, props}` |
| `graph` | `traverse` | `start`（節點的 `key`）；`direction`（`out`、`in`、`both`，預設 `out`）；`edge_kinds`、`node_kinds`（選填）；`depth`（1–5，預設 1） | 走到的節點與邊各一筆，`content` 為該 record 的 payload（節點 `{key, kind, props}`、邊 `{from, to, kind, props}`） |
| 全部 | `follow`（提案，Q11） | `item_id` 與 `to`（沿該筆的 `refs`），或 `key`（直接以鍵查）；`limit`；`cursor` | 目標部件中鍵相符、看得到的項目各一筆，`content` 與該型別的單筆相同；見第 10 節 |

`describe` 的 `content`（D178 之後逐部件，提案；只由看得到的資料算出仍依 D169）：沒有 `part` 時為 `{parts: [{name, type, …該型別的形狀}]}`（`name`、`type` 與 `discover` 的 `parts` 相同），列出解析到的版本的全部部件；有 `part` 時只含該部件一筆。各型別的形狀：

| 型別 | 形狀 |
|---|---|
| `retrieval` | `{items: n, keys: [payload 中 text 以外出現過的鍵]}` |
| `rdb` | `{tables: [{table, rows: n, columns: [{name, type}]}]}` |
| `files` | `{files: n}`（結構由 `list` 逐層看） |
| `graph` | `{node_kinds: [{kind, count, example_key, props: [鍵]}], edge_kinds: [{kind, count, from_kinds, to_kinds}]}` |

沒有資料或資料全被撤回的部件仍列出，數目為 0（`define-artifact-formats` 允許空部件，Q16）：部件的名稱與型別是宣告的資料，不是內容。

規則：

- **RDB 的名稱與值**：表、欄、別名以該部件版本 schema 的實際欄位驗證（`define-artifact-formats` 已限定為 `^[a-z][a-z0-9_]{0,47}$`），值一律以參數帶入（D166）。運算子：`=`、`!=`、`<`、`<=`、`>`、`>=`、`in`、`contains`（文字包含，不分大小寫）、`is_null`（值為布林）；`jsonb` 欄只能用 `is_null`。`fn`：`count`（`column` 可省略，即列數）、`sum`、`avg`、`min`、`max`。有 `aggregate` 時 `columns` 必須省略，只回傳 `group_by` 的欄與聚合值。沒有 `order_by` 時依 `rid` 排序，有時在最後補上 `rid`（分組時補上分組欄），使分頁穩定。
- **檔案系統**：`prefix`、`path` 用 `define-artifact-formats` 的路徑規則驗證；目錄只由看得到的路徑推得（該 change 的 `formats.visible_files`），看不到的檔案連路徑、連所在的目錄都不出現；`read` 一個看不到的路徑與讀一個不存在的路徑回應相同（`ok`、沒有項目）。
- **Graph**：`start` 對到的所有可見節點列都是起點（同一個 key 可有多列，D167 第 5 點）。遍歷只經過看得到的節點與邊；一條邊只在它本身看得到、且另一端有看得到的節點時才回傳與延伸，否則邊上的 key 會透露被撤回的節點。用 `WITH RECURSIVE … CYCLE`（該 change 的 `formats.traverse`）。
- **Graph 找不到節點**（D275，需求方 2026-12-29 同意）：`traverse` 找不到起點、`match` 的第一頁沒有結果時，回 `ok` 與空的 `items`，另加頂層的文字欄位 `hint`。它不是錯誤，因為呼叫方可能依賴空結果。
  - `traverse`：圖沒有看得到的節點時，說圖是空的。有相近的 key 時最多列 5 個。其他情況說沒有這個 key，請先用 `match`。相近指不分大小寫相同，比對時兩邊都可以去掉第一個冒號以前的字。
  - `match`：圖沒有看得到的節點時，說圖是空的。其他情況說值要完全相同，請用 `describe`。
  - 找到起點但沒有邊、或邊被條件濾掉時，沒有 `hint`。
  - `hint` 與 `describe` 的 `example_key`（該種類看得到的 key 中排序最前的一個）只由看得到的節點產生。撤回的節點與不存在的節點，回應相同。`start` 不當成樣式，回顯最多 100 個字元。
- **`describe` 只由看得到的資料算出**：沒有可見列的表不列出；欄只在至少一列可見資料的值不為 null 時列出；種類、鍵、數目都只算可見的。否則已撤回內容的表名、欄名、節點種類會留在形狀裡。

### 3. 每筆結果必帶的資訊

一般項目就是 A1 7.1 的 envelope：`item_id`（容器中該筆資料的 `rid`）、`artifact`（`name`、解析到的 `version` 與部件名 `part`；`part` 為 D178 之後的 additive 欄位，提案）、`content`、`classification`、`source_project`、`review`、`state`、`locators`、`retained`（有時）。`classification` 是發佈時記下的值，access layer 不重算、不與來源目前值取高（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）；`classification` 暫定保留為資料負責人自填的標籤，平台不解讀（D177 解讀，待確認；另一選項是整個移除）。實作現況：程式仍計算，待後續移除或改為純標籤。`locators` 就是回指來源的位置，A1 8.2 的 `emit` 以它產生引用（該條已移除，D173；原文見 A1 0.10-draft）；現在由消費端以它產生引用（A1 8.4 第 2 項）。

同一筆紀錄可以出現在兩個部件或兩個 artifact（`define-artifact-formats` 第 2 節，Q7），所以一筆項目以 `artifact.name`、`version`、`part` 與 `item_id` 一起識別；`item_id` 本身仍是 `rid`，`trace` 依它回 lineage（只由紀錄決定，不受部件影響）。帶 `refs` 的項目，`content.refs` 只留目標看得到的引用（第 10 節，Q9）。

回傳的整體形狀，四種型別相同：

```jsonc
{ "status": "ok",            // ok | no_grant | not_found | purged | bad_request | too_large | timeout
  "items": [ /* envelope… */ ],
  "next_cursor": "…",        // 選填：還有下一頁
  "truncated": true,         // 選填：traverse 達到元素上限
  "hint": "…",               // 選填：match、traverse 找不到節點時的下一步（D275）
  "error": "…" }             // 只在 bad_request：哪個名稱或值不合規
```

### 4. 合成項目：聚合的一組、目錄、`describe`（D170，待需求方確認）

這三種結果不是單一 record，但仍要帶出處，否則消費端的引用接不上（A1 8.4 第 2 項）。原本也要帶等級（A1 8.3 的 run-level taint；該條已移除，D173），D177 之後不再需要。選項：(a) 同一個 envelope 形狀，另帶參與者清單；(b) 放在 `items` 之外的純資料；(c) 不提供聚合，只回傳列，由 agent 自己算。

建議 (a)。(b) 讓聚合結果沒有出處，消費端無法引用；(c) 違反 D166（已確認含分組與聚合）。

| 欄位 | 合成項目的值 |
|---|---|
| `item_id` | `<artifact 名稱>@<version>/a-<雜湊前 32 碼>`；雜湊為 `sha256(canonical(去掉 cursor 的 request) ‖ canonical(組的鍵或目錄路徑))`。同一版本、同一請求得到同一個 id。符合 A1 1.1 的格式（scope 為 artifact version，層代號 `a`） |
| `classification` | `null`：合成項目沒有單一的資料負責人標籤，平台也不合成等級（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）。這是規劃者的判斷，待確認 |
| `review` | 參與者中最低者（`auto-passed` < `human-reviewed`；`flagged` 已在過濾時排除），與 `review-before-publish` 的「取依據的單元中最低者」相同 |
| `state` | 有任一參與者為 `stale` 時為 `stale`，否則 `active` |
| `locators` | 參與者的 `locators` 合併，只留到（來源, 容器）並去重 |
| `based_on` | 參與者的 `item_id`，依 id 排序，最多 1000 個 |
| `based_on_count` | 參與者總數 |

**聚合的 classification**：原為取全部參與者最高者（依 2.3 的 label propagation），已由 D177 取代，改為 `null`（見上表）。

**小群體聚合是否洩漏個別列**：現行模型下不構成洩漏，不加機制。理由：誰能看什麼只由成員資格與 grant 決定（D16、2.2、D177），有 grant 的呼叫者本來就能以 `select` 逐列讀取同一個表，小群體的聚合給不出比逐列讀取更多的內容；看不到的列（已撤回、`flagged`、`review` 篩掉的）在聚合之前就排除，不會被 `count` 或 `min` 透露。只有在日後 data owner 需要「看聚合、不看列」時才需要最小群體人數之類的規則，列為未決（Open Questions）。

**`trace`**：合成項目的 id 沒有存在任何地方，`trace` 對它回 `not_found`；要追溯時對 `based_on` 中的個別 id 呼叫 `trace`。MCP 的錯誤訊息也這樣說明（D278，提案）。

### 5. 把關的順序（D172 第 1 項，設計者決定）

每個操作都走同一條路，順序固定。一律在 access layer 的同一個函式中執行，不靠呼叫端。

| 步 | 內容 | 在哪裡做 | 生效 |
|---|---|---|---|
| 1 | 身分與 grant：`principal`（與 `on_behalf_of`）是調取 project 的成員，且該 project 對這個 artifact 有 grant；否則依是否上 catalog 回 `no_grant` 或 `not_found`（D104） | `control`，每次呼叫即時查（D94） | grant 撤銷立即生效（D79） |
| 2 | 解析版本：`name` → `current`，`name@version` → 該版本；有 `cursor` 時用它記下的版本；已清除回 `purged` | `control.artifact_versions` | follow 與 pin 都走下面同樣的過濾 |
| 3 | 部件與請求的驗證：`part` 須存在於解析到的版本（或依第 1 節可省略）、`op` 須屬該部件的型別（D178 之後；原為「屬該 artifact 的格式」）；名稱、運算子、路徑、上限照第 2、7 節驗證；不符回 `bad_request` | 程式 | 放在第 1 步之後，錯誤訊息（例如「沒有這個欄」）才不會讓沒有 grant 的人探出內容 |
| 4 | 可見集合：排除 `lineage_ids` 與已撤回 id 有交集的資料；排除 `flagged`；`review="human-reviewed"` 時只留 `human-reviewed` | 容器內：PostgreSQL 在子查詢中 join `items`（`not (lineage_ids && $hidden)`、`review = any($allowed)`），使用者的條件、分組、聚合都只作用在子查詢的結果上；Milvus 在過濾式；檔案系統讀 `index.json` 後在程式中排除；graph 在遞迴的每一步 | 撤回立即生效，及於已鎖定的版本（D79、D163） |
| 5 | 呼叫者的條件：`where`、`prefix`、`kind`、`props`、`start`、`text` | 同上，在第 4 步的結果之上 | — |
| 6 | 分組、聚合、目錄推得、`describe` 的統計；回傳項目 `refs` 的過濾（第 10 節） | 同上 | 只看得到第 4、5 步留下的資料 |
| 7 | 排序、分頁、筆數上限 | 同上 | — |
| 8 | （已移除（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）：原為 classification 取發佈值與來源目前值的最高者、合成項目取參與者最高者） | — | — |
| 9 | （已移除（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）：原為 handling rules 檢查點） | — | — |
| 10 | 取用紀錄（原為 audit；D174 後 access layer 不再寫 `control.audit`，欄位與寫入失敗時的行為見 `record-access-usage`，D174 的解讀與 D175 第（1）–（5）項需求方 2026-12-09 已確認）：principal、access_project、on_behalf_of、操作（`query.<op>`、`discover`、`trace`）、status、回傳的 `item_id`（合成項目另記它列出的 `based_on`）；被拒、出錯、逾時也記 | `access_log.records`（提案） | 原「不可關閉」（2.3）仍成立：D175 第（4）項已確認為寫不進去時該次取用失敗 |

### 6. 對 agent 的介面：MCP Tool 形狀的工具定義（D171，待需求方確認）

> 2026-12-09（D173）：agent 改由另一個團隊開發。本節的前提——「目前唯一的消費端是 agent template 內的 agent」「身分由邊界代理帶入」「`ctx.knowledge` 由本平台提供」——已不成立。工具定義是否仍由本平台交付，或只提供 access layer 的操作、由對方做工具定義，待需求方確認；對方的 agent 經網路呼叫，需要一種 binding（REST 或 MCP），也待確認（`design-notes.html` 第 12 節）。以下保留原建議作為紀錄。

第 7 節 Phase 1 要定的是「MCP tool 定義、identity propagation、audit 格式」；第 7.2 節第 4 項 access client 為「固定」。

選項一，工具的粒度：(a) 一個 `knowledge.query`，`op` 為列舉；(b) 一個操作一個工具。建議 (b)：MCP 規格說明 `inputSchema` 的 `oneOf` 分支中的型別限制不會被強制，(a) 等於把九種參數塞進一個鬆散的 schema；(b) 每個 schema 小而嚴格（`additionalProperties: false`），model 依名稱選工具。

選項二，本 change 交付什麼：(a) 只交付工具定義（資料）與「工具呼叫 → access 操作」的對應，agent 經 `ctx.knowledge` 執行；(b) 另外在 access layer 起一個 MCP server。建議 (a)：目前唯一的消費端是 agent template 內的 agent，它們依 A1 8.2 只能經邊界代理，不直接連 access layer（該條已移除，D173；原文見 A1 0.10-draft），這個前提已不成立；MCP server 是對 template 以外的消費端的 binding，要同時決定傳輸、Keycloak token 怎麼帶（D94）、rate limit（規格的 MUST），沒有需求方提到的使用者，先不做。之後做時直接用同一份 `TOOLS` 回 `tools/list`。

工具（`kmp.access.TOOLS`，固定順序，對每個呼叫者都相同）：

| 工具 | 對應 | 參數 |
|---|---|---|
| `knowledge.discover` | `discover(filter)` | `type`（選填，四種之一：只列含該型別部件的 artifact；原為 `format`）、`text`（選填，名稱包含） |
| `knowledge.describe` | `query([artifact], {op: "describe"})` | `artifact`、`part`（選填）、`review` |
| `knowledge.search` | `query(artifacts, {text, top_k})` | `artifacts`（可為空陣列）、`part`（選填）、`text`、`top_k`、`review` |
| `knowledge.select` | `query([artifact], {op: "select", …})` | `artifact`、`part`、`table`、`columns`、`where`、`group_by`、`aggregate`、`order_by`、`limit`、`cursor`、`review` |
| `knowledge.list` | `query([artifact], {op: "list", …})` | `artifact`、`part`、`prefix`、`limit`、`cursor`、`review` |
| `knowledge.read` | `query([artifact], {op: "read", …})` | `artifact`、`part`、`path`、`offset`、`review` |
| `knowledge.match` | `query([artifact], {op: "match", …})` | `artifact`、`part`、`kind`、`props`、`limit`、`cursor`、`review` |
| `knowledge.traverse` | `query([artifact], {op: "traverse", …})` | `artifact`、`part`、`start`、`direction`、`edge_kinds`、`node_kinds`、`depth`、`review` |
| `knowledge.follow`（提案，Q11） | `query([artifact], {op: "follow", …})` | `artifact`、`part`、`item_id`、`to`、`key`、`limit`、`cursor`、`review` |
| `knowledge.trace` | `trace(item_id)` | `item_id`。MCP 的實作另有 `artifact`、`part`、`limit`、`offset`（D278，提案） |

`part` 一律為選填的字串（`pattern` 為 `^[a-z][a-z0-9_]{0,23}$`）；能否省略由 access layer 依第 1 節判斷，不寫進 schema。

以 `knowledge.select` 為例（其餘同一個寫法）：

```json
{ "name": "knowledge.select",
  "title": "查詢 RDB artifact 的表",
  "description": "對一個 artifact 的一個表格部件（rdb）中的一個表做條件篩選、分組與聚合。先用 knowledge.describe 查部件、表與欄。不支援 join。",
  "inputSchema": {
    "type": "object", "additionalProperties": false,
    "required": ["artifact", "table"],
    "properties": {
      "artifact": {"type": "string", "description": "artifact 名稱；加 @版本 則鎖定該版本"},
      "part":     {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,23}$",
                   "description": "成品部件名；該 artifact 只有一個表格部件時可省略"},
      "table":    {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,47}$"},
      "columns":  {"type": "array", "items": {"type": "string"}},
      "where":    {"type": "array", "items": {"type": "array", "prefixItems": [
                     {"type": "string"},
                     {"enum": ["=", "!=", "<", "<=", ">", ">=", "in", "contains", "is_null"]},
                     {}], "minItems": 3, "maxItems": 3}},
      "group_by": {"type": "array", "items": {"type": "string"}},
      "aggregate":{"type": "array", "items": {"type": "object", "additionalProperties": false,
                     "required": ["fn", "as"],
                     "properties": {"fn": {"enum": ["count", "sum", "avg", "min", "max"]},
                                    "column": {"type": "string"}, "as": {"type": "string"}}}},
      "order_by": {"type": "array", "items": {"type": "array", "prefixItems": [
                     {"type": "string"}, {"enum": ["asc", "desc"]}], "minItems": 2, "maxItems": 2}},
      "limit":    {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
      "cursor":   {"type": "string"},
      "review":   {"enum": ["any", "human-reviewed"], "default": "any"}}},
  "outputSchema": { "$ref": "#/$defs/result", "$defs": { "result": { /* 第 3 節的形狀 */ } } },
  "annotations": {"readOnlyHint": true, "openWorldHint": false} }
```

規則：

- **身分不在參數裡**：`principal`、`access_project`、`on_behalf_of` 由邊界代理（A1 8.2（該條已移除，D173；原文見 A1 0.10-draft））或日後 binding 的 token（D94）帶入，model 給不了也改不了。
- **結果**：`structuredContent` 為第 3 節的物件；`content` 放一份同內容的 JSON 文字（規格的 SHOULD）。`status` 不是 `ok` 時 `isError: true`，讓 model 能自行修正（例如換欄名）；`not_found` 的文字與真的不存在時逐字相同（D104）。
- **`annotations` 只是提示**：`readOnlyHint` 不是保證，唯讀由第 5 節的固定操作保證，不由標註保證。
- **在 agent template 中的用法**：team 的程式碼把 `kmp.access.TOOLS` 交給 model（怎麼交、是否交，屬第 7.2 節第 6、14 項的自由），收到工具呼叫時以 `kmp.access.to_call(name, arguments)` 得到 `(方法, 參數)`，再呼叫 `ctx.knowledge` 的同名方法。所以每次工具呼叫都經邊界代理，回傳的 envelope（含合成項目）照常記入已讀集合。`ctx.knowledge` 新增 `discover`。（2026-12-09 加註：agent template、邊界代理與已讀集合屬 A1 第 8 節，該節已移除（D173），本段只保留作為參考；工具定義是否仍由本平台交付見 D171 的註記。）

**不確定**：`ctx.model.call` 經 gateway 送出時能否帶工具定義、各 model 的工具呼叫格式是否一致，本 change 沒有查證；不影響 access 端，留給第一個用工具的 agent 驗證。

### 7. 大小、分頁、時限（D172 第 2 項，設計者決定）

取最簡單、可以一句話說完的規則，值寫在程式裡，不做設定。

| 項目 | 規則 |
|---|---|
| 每頁筆數 | `select`、`list`、`match`：`limit` 預設 20、上限 100；`search`：`top_k` 上限 50，不分頁 |
| 分頁 | 有下一頁時回傳 `next_cursor`；它是不透明字串，內容為（解析到的版本、位移、去掉 cursor 的請求的雜湊）。帶 cursor 的請求必須與第一頁相同，否則 `bad_request`。版本鎖在 cursor 裡，跟隨 `current` 的翻頁不會在中途換版本 |
| Cursor 不是能力 | 每一頁都重走第 5 節的全部步驟；不簽章：呼叫者竄改 cursor 頂多改成另一個版本或位移，這本來就能以 `name@version` 與 `limit` 做到 |
| 翻頁之間的撤回 | 每頁重新過濾，被撤回的資料從下一頁起消失，位移可能因此略過幾筆；不補償 |
| `traverse` | 深度 1–5；走到的元素（節點加邊）最多 200 個，超過時停止並回 `truncated: true`；不分頁 |
| `read` | 一次最多 100,000 字元，以 `offset` 讀下一段，`total` 為全文字元數；`asset` 檔只回中繼資料 |
| 單一回應 | 序列化後最多 1 MB；超過回 `too_large`、不回傳項目，由呼叫者縮小 `limit` 或 `columns` |
| 時限 | 單次呼叫 10 秒：PostgreSQL 在交易中 `set local statement_timeout = '10s'`，Milvus 的 `timeout=10`；超過回 `timeout` |

### 8. `discover`：catalog；形狀走 `describe`（D169，待需求方確認）

選項：(a) `discover` 連同形狀（表與欄、節點種類、目錄）一起回傳；(b) `discover` 只回 catalog 資訊，形狀由需要 grant 的 `describe` 回傳。

建議 (b)。Catalog 對全公司可見、內容不可見（2.3、D14）；表名、欄名、節點種類、目錄名是 data owner 的 Compose 寫出來的內容，可能含敏感名稱。形狀也要排除已撤回的資料（第 2 節），這需要解析版本與可見集合，與 `query` 相同。

`discover(filter)` 回傳 `{status, entries: [{artifact, parts: [{name, type}], source_project, granted}]}`：列出該調取 project 有 grant 的 artifact，以及其他已上 catalog 的 artifact（`granted: false`）；未上 catalog 又沒有 grant 的不列出（D104）。`filter` 可含 `type`（只列含該型別部件的 artifact）、`text`。

`parts` 取代 D178 之前的 `format`（提案，Q12）：選項 (a) 列出部件的名稱與型別；(b) 只列型別；(c) 都不列，要 grant 後以 `describe` 看。建議 (a)：名稱與型別是資料負責人宣告的資料，與 artifact 名稱同級，讓取用方申請前知道成品有什麼；形狀（表名、欄名、種類）仍要 grant。`parts` 取自 `current` 版本的部件清單（尚未發佈過時取現行宣告）。部件名本身若可能敏感，只能請資料負責人命名時避開，或改選 (b)。Catalog 的「描述」（2.3）目前沒有欄位，不在本 change 新增。

### 9. 與現有程式的關係

- `access.query`：加 `op` 的分派、`part` 的解析（第 1 節）、第 5 節的步驟、分頁與時限；檢索部分改為逐檢索索引部件查（讀 `define-artifact-formats` 的 `control.artifact_part_versions`，不再讀 `artifact_versions.collection`）、`artifacts` 為空時的範圍（全部檢索索引部件）、envelope 補 `artifact.part`、加 `review` 過濾與 `status` 的新值，其餘結果形狀不變。撤回過濾由 `define-artifact-formats` 任務 2.3 完成（原本的 classification 取高已移除，D177）。
- 容器端的可見集合用 `define-artifact-formats` 的 `formats.visible_rows`、`visible_files`、`traverse`，本 change 在其上加條件、分組、分頁。
- `agent_runtime`：`ctx.knowledge.discover`；`query` 的 `review` 參數照傳（現在被忽略）。（待確認：agent runtime 已劃出範圍，D173。）
- `access.trace`：在呼叫者有 grant 的 artifact 的所有版本、全部部件中找該 `item_id`；回傳的 lineage 形狀不變。
- `kmp-sdk/access.py`：各 `op` 的 `TypedDict`、`TOOLS`、`to_call`；`CatalogEntry` 加 `parts`、`source_project`、`granted`。

### 10. `follow` 與引用的過濾（D178 之後；提案，Q9、Q11）

`define-artifact-formats` 讓成品部件之間以 `refs: [{part, key}]` 互相引用，發佈時檢查存在（D178 第 (3) 點，已確認；表示法為提案，Q8）。取用端要處理兩件事。

**沿引用走（Q11）**：選項 (a) 新增固定查法 `follow`；(b) 不新增，由取用方以既有查法自己查。建議 (a)：既有查法拼不出「依鍵查」——檢索索引沒有依鍵查的操作，`select` 的條件只能用表的欄（列的 `key` 不是欄），`match` 只比對 `kind` 與 `props`。

```jsonc
{"op": "follow", "part": "communities", "item_id": "<一筆的 rid>", "to": "entities"}  // 沿該筆的 refs
{"op": "follow", "part": "entities", "key": "tool:T-01"}                              // 直接以鍵查
```

- 第一種：在 `part` 中取 `item_id` 那一筆（看不到時與不存在相同，回 `ok`、沒有項目），取其 `refs` 中 `part` 等於 `to` 的鍵，回傳 `to` 部件中這些鍵看得到的項目。
- 第二種：回傳 `part` 部件中鍵等於 `key`、看得到的項目。
- 鍵：關係圖是節點的 `key`（只回節點，不回邊）；表格是列的 `key`；檔案目錄是 `path`（回 `{path, media_type, size}`，內容仍以 `read` 讀）；檢索索引是段落的 `key`。
- 只在一個 artifact 內（引用不跨 artifact，Q10）；走完整的把關（第 5 節），`op` 適用全部型別；分頁規則與 `match` 相同。每次 `follow` 各記一筆取用紀錄。
- GraphRAG 式的取用（例：`search` 摘要 → `follow` 到關係圖 → `traverse` → `select` 屬性表）要連續呼叫多次，每次各受 10 秒時限；這是固定查法（D166）的既有取捨，是否需要一次走完的複合查法不在本 change 範圍。

**引用的過濾（Q9）**：選項 (a) 回傳時從 `refs` 中拿掉目標看不到的引用；(b) 照原樣回傳。建議 (a)，與關係圖的邊相同（第 2 節：一條邊只在另一端看得到時才回傳），不透露被撤回的鍵。「看得到」指目標部件中該鍵至少有一筆通過第 5 節第 4 步。過濾在第 6 步做，所有帶 `refs` 的回傳項目（含 `follow` 的結果）都套用。

## Risks / Trade-offs

- [位移分頁在翻頁之間有撤回時會略過幾筆] → 撤回是少見事件；要完全一致時呼叫者用 `name@version` 並一次取完。
- [合成項目的 `based_on` 最多 1000 個，超過時 agent memory（D108）在讀取時無法核對全部來源] → 記憶屬 E3、尚未實作；列為 Open Questions。agent memory 已隨 D173 劃出範圍，由對方處理。
- [`describe` 對大的 RDB artifact 每個表要掃一次可見列] → 受 10 秒時限；超過時回 `timeout`，之後可在發佈時預先統計（但預先統計要再處理撤回）。
- [沒有 rate limit，MCP 規格要求 server MUST 限制] → 本 change 不開 MCP server；做 binding 時一併處理（第 7.2 節第 33 項）。D173 之後對方的 agent 需要網路 binding，何時做待確認。
- [`contains` 以 `ILIKE` 實作，大表上是全表掃描] → 受 10 秒時限與每頁上限保護；效能問題出現時再談索引。
- [工具定義的 `description` 是給 model 看的提示，寫得不好會讓 agent 選錯工具] → 不影響把關；描述可在不改參數的情況下修改。

## Migration Plan

1. 先完成 `define-artifact-formats` 的 tasks 1–5（容器、必備欄位、可見集合）。
2. 檢索的既有呼叫（`agents/qa` 的 `{text, top_k}`）不需要改；`status` 多了幾個值，現有程式只看 `items`。
3. 回復：移除新的 `op` 分支與 `discover` 實作即回到現況。

## Open Questions

- 小群體聚合：日後 data owner 若要讓某些調取方「看聚合、不看列」，需要最小群體人數或類似規則；現行模型下不需要（第 4 節）。
- ~~同一個 artifact 內的內容只能整體授權~~：已確認（D178 第 (2) 點，需求方 2026-12-10，原話：「好 都按照你的建議」）：grant 只到 artifact，不到部件；要給不同對象不同範圍就拆成不同 artifact，各自簽核 grant。
- D178 的待確認點中與本 change 有關的：Q7（同一筆紀錄可在兩個部件，第 3 節）、Q9（引用的過濾，第 10 節）、Q11（`follow`，第 10 節）、Q12（`discover` 列出部件，第 8 節）；`part` 的省略規則（第 1 節）是規劃者的建議，與這些問題一起確認。
- 二進位檔（頁面影像等 `asset`）是否交給 agent、以什麼形式（MCP 有 image content）、上限多少。
- 合成項目的 `based_on` 超過 1000 個時，agent memory 如何核對來源（D108；D173 後由對方團隊處理）。
- 工具定義是否仍由本平台交付、對方的 agent 用哪一種 binding（D171、D173）。
- MCP server binding 何時做、給誰用；做時的授權方式與 rate limit。
- Catalog 的「描述」欄位（2.3）由誰在何時填。
- `ctx.model.call` 帶工具定義的方式（第 6 節的「不確定」）。
