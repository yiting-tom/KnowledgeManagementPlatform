## ADDED Requirements

### Requirement: 四種部件型別的取用操作
Access layer SHALL 以 A1 7.3 的 `query(artifacts, request, *, review)` 提供下列操作，以 `request.op` 區分，沒有 `op` 時為 `search`；操作作用在 `request.part` 指定的成品部件上，`op` SHALL 依該部件的型別而定（D178：一個 artifact 由若干部件組成，已確認）：四種型別皆有 `describe` 與 `follow`；`retrieval` 有 `search`（`{text, top_k}`，不變）；`rdb` 有 `select`；`files` 有 `list` 與 `read`；`graph` 有 `match` 與 `traverse`。`op` 與所指定部件的型別不符、`part` 不存在於解析到的版本時 SHALL 回 `bad_request`，`error` SHALL 列出該 artifact 中該型別的部件，並分開標示平台產生的部件；沒有該型別的部件時 SHALL 明說沒有，並列出全部部件與型別（D275，需求方 2026-12-29 同意）。`search` 以外的操作 MUST 恰好指定一個 artifact；該 artifact 只有一個該型別的部件時 `part` MAY 省略，否則 MUST 指定；`describe` 的 `part` 選填；`follow` 在 artifact 只有一個部件時才可省略 `part`。`search` 的 `part` 選填，只在恰好指定一個 artifact 時可帶；省略時 SHALL 查所指定 artifact 的全部檢索索引部件，`artifacts` 為空時 SHALL 查呼叫者有 grant 的全部 artifact 中的全部檢索索引部件。Access layer MUST NOT 接受任意 SQL、圖查詢語言或發出儲存服務的網址。（`part` 的規則與 `follow` 為提案，待需求方確認：Q11。）

#### Scenario: 對表格部件送檢索
- **WHEN** 對一個 artifact 的 `rdb` 部件送 `{"part": "attributes", "text": "良率"}`
- **THEN** 回 `bad_request`，沒有項目，audit 有一筆 status 為 `bad_request` 的紀錄

#### Scenario: 同型別的部件不只一個時須指定
- **WHEN** 一個 artifact 有兩個 `graph` 部件，對它送 `{"op": "match", "kind": "tool"}` 而沒有 `part`
- **THEN** 回 `bad_request`，`error` 指出要指定部件

#### Scenario: 檢索查全部檢索索引部件
- **WHEN** 對一個有 `passages` 與 `communities` 兩個 `retrieval` 部件的 artifact 送 `{"text": "T-01"}`、不帶 `part`
- **THEN** 結果來自兩個部件，每筆的 `artifact.part` 標出它來自哪一個

#### Scenario: 既有的檢索不受影響
- **WHEN** 只有 `<project>/chunks` 的 project 以 `{"text", "top_k"}` 查詢
- **THEN** 回傳的項目與本 change 之前相同

### Requirement: RDB 的結構化查詢
`select` SHALL 接受 `table`、`columns`、`where`、`group_by`、`aggregate`、`order_by`、`limit`、`cursor`。表、欄、別名 MUST 以該部件版本 schema 的實際欄位驗證，值 MUST 以參數帶入。運算子 SHALL 限於 `=`、`!=`、`<`、`<=`、`>`、`>=`、`in`、`contains`、`is_null`；聚合函式 SHALL 限於 `count`、`sum`、`avg`、`min`、`max`。沒有分組與聚合時每列回傳一筆，`content` 為 `{table, values}`；有時每組回傳一筆合成項目。

#### Scenario: 不存在的欄
- **WHEN** 有 grant 的呼叫者以 `where: [["qty", "=", 1]]` 查詢一個沒有 `qty` 欄的表
- **THEN** 回 `bad_request`，`error` 指出 `qty`

#### Scenario: 值不會成為 SQL
- **WHEN** 條件的值為 `"x'; drop table t_pages; --"`
- **THEN** 查詢正常執行並回傳 0 筆，`t_pages` 仍在

### Requirement: 檔案系統的列目錄與讀檔
`list(prefix)` SHALL 回傳該層的檔案（每個一筆，`content` 為 `{path, media_type, size}`）與子目錄（每個一筆合成項目）。目錄 SHALL 只由可見的檔案路徑推得。`read(path, offset)` SHALL 回傳最多 100,000 字元與全文字元數；`asset` 檔 SHALL 只回傳中繼資料。

#### Scenario: 撤回後目錄消失
- **WHEN** `sample-02` 的來源被撤回後對根目錄 `list`
- **THEN** 只出現 `sample-01` 的目錄，`sample-02` 的目錄與檔案路徑都不出現

#### Scenario: 分段讀取
- **WHEN** 以 `offset: 0` 讀一個 150,000 字元的檔，再以 `offset: 100000` 讀
- **THEN** 兩次的 `text` 接起來等於全文，`total` 皆為 150000

### Requirement: Graph 的查找與遍歷
`match` SHALL 依 `kind` 與 `props`（包含比對）回傳節點列。`traverse` SHALL 由 `start` 對到的所有可見節點列出發，依 `direction`、`edge_kinds`、`node_kinds` 沿邊走，`depth` MUST 介於 1 與 5 之間，元素超過 200 個時停止並回 `truncated: true`。遍歷 MUST 只經過可見的節點與邊；一條邊 SHALL 只在它本身可見、且另一端有可見的節點時回傳與延伸。

`traverse` 找不到起點、`match` 的第一頁沒有結果時，SHALL 回 `ok` 與空的 `items`，並 SHALL 另帶文字欄位 `hint` 說明下一步。`traverse` 的 `hint` SHALL 列出最多 5 個相近的可見 key；相近指不分大小寫相同，比對時兩邊都可以去掉第一個冒號以前的字。`start` MUST NOT 當成樣式比對。找到起點時 MUST NOT 帶 `hint`，唯一的例外是「寫錯名稱時列出正確的名稱」所列的情況（D285）。`hint` MUST 只由可見的節點產生。（D275，需求方 2026-12-29 同意。）

#### Scenario: 起點只寫了代號
- **WHEN** 圖有 key 為 `tool:T-01` 的節點，以 `start: "t-01"` 呼叫 `traverse`
- **THEN** 回 `ok`、沒有項目，`hint` 列出 `tool:T-01`

#### Scenario: 起點已撤回
- **WHEN** key 為 `tool:T-02` 的節點全部撤回後，以 `start: "tool:T-02"` 呼叫 `traverse`
- **THEN** 除了回顯的 `start`，回應與一個從未存在的 key 相同

#### Scenario: 起點沒有邊
- **WHEN** `start` 對到的節點沒有符合條件的邊
- **THEN** 回傳起點本身，沒有 `hint`

#### Scenario: 不經過已撤回的節點
- **WHEN** `sample-02` 撤回後，由兩份文件共用的 `topic` key 出發以深度 2 遍歷
- **THEN** 只回傳 `sample-01` 的頁節點與邊，沒有任何一筆的 `lineage_ids` 含 `sample-02` 的來源版本

#### Scenario: 深度超過上限
- **WHEN** 以 `depth: 6` 呼叫 `traverse`
- **THEN** 回 `bad_request`

### Requirement: 探索
`describe` SHALL 回傳一筆合成項目：沒有 `part` 時列出解析到的版本的全部成品部件（名稱、型別）與各部件的形狀，有 `part` 時只含該部件。各型別的形狀：`retrieval` 的筆數與自訂鍵、`rdb` 的表與欄與型別與列數、`files` 的檔案數、`graph` 的節點與邊的種類與數目，每種節點另有一個可見的 key 當例子（`example_key`，D275，需求方 2026-12-29 同意）。形狀 MUST 只由呼叫者可見的資料算出。`discover(filter)` SHALL 回傳該調取 project 有 grant 的 artifact 與其他已上 catalog 的 artifact 的名稱、部件清單（名稱與型別）、持有的 project、是否有 grant；未上 catalog 且沒有 grant 的 artifact MUST NOT 出現；`discover` MUST NOT 回傳形狀。（`describe` 逐部件回傳依 D178；`discover` 列出部件名為提案，待需求方確認：Q12。）

#### Scenario: 描述一個多部件的 artifact
- **WHEN** 對一個含 `entities`（`graph`）、`attributes`（`rdb`）、`passages`（`retrieval`）的 artifact 呼叫 `describe`，不帶 `part`
- **THEN** 回傳一筆合成項目，`content.parts` 列出三個部件的名稱與型別，各帶該型別的形狀

#### Scenario: discover 列出部件
- **WHEN** 有 grant 的調取 project 呼叫 `discover`
- **THEN** 每筆含 `parts`，列出該 artifact 各部件的名稱與型別，不含表名、欄名或節點種類

#### Scenario: 已撤回的表不出現在形狀中
- **WHEN** 一個表的所有列都依據 `sample-02`，`sample-02` 撤回後呼叫 `describe`
- **THEN** 該表不在 `tables` 中

#### Scenario: 未上 catalog 的 artifact
- **WHEN** 沒有 grant 的調取 project 呼叫 `discover`
- **THEN** 結果中沒有未上 catalog 的 artifact；已上 catalog 者出現且 `granted` 為 false

### Requirement: 每筆結果必帶的資訊
每個操作 SHALL 回傳 `{status, items, next_cursor?, truncated?, error?}`，`items` 的每一筆 SHALL 是 A1 7.1 的 envelope，帶 `item_id`、`artifact`（含解析到的 `version` 與該筆所屬的部件名 `part`；`part` 為提案，Q7）、`content`、`classification`、`source_project`、`review`、`state`、`locators`。一般項目的 `item_id` SHALL 為該筆資料的 `rid`，`classification` SHALL 為發佈時記下的值，access layer MUST NOT 依來源目前值重算（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）；平台不解讀這個欄位。

#### Scenario: 每筆都回指來源
- **WHEN** 對 `sample-02` 發佈的 artifact 的 `rdb`、`files`、`graph` 部件各做一次 `select`、`list`、`match`
- **THEN** 每一筆的 `locators` 都含 `sample-02` 的來源版本 id，`artifact.version` 為 `current` 的版本，`artifact.part` 為所指定的部件

### Requirement: 沿引用取項目與引用的過濾
`follow` SHALL 接受 `{part, item_id, to}`（沿該筆的 `refs` 中指向 `to` 部件的引用）或 `{part, key}`（直接以鍵查），回傳同一個 artifact 中目標部件裡鍵相符、看得到的項目，並 SHALL 走完整的把關順序。鍵 SHALL 為關係圖節點的 `key`、表格列的 `key`、檔案的 `path`、段落的 `key`。每筆回傳項目的 `refs` SHALL 只留目標看得到的引用，目標全部看不到的引用 MUST 從回傳中拿掉。（本 requirement 為提案，待需求方確認：Q9、Q11。）

#### Scenario: 由摘要沿引用到關係圖
- **WHEN** 以 `{"op": "follow", "part": "communities", "item_id": <一筆摘要的 rid>, "to": "entities"}` 呼叫
- **THEN** 回傳 `entities` 部件中該摘要所引用的節點，每筆的 `artifact.part` 為 `entities`

#### Scenario: 被撤回的目標不出現在引用中
- **WHEN** 一筆摘要引用的節點全部依據 `sample-02`，`sample-02` 撤回後以 `search` 取得該摘要
- **THEN** 該摘要的 `refs` 中沒有指向那個節點鍵的引用，以 `follow` 沿它走回 0 筆

### Requirement: 出處追溯
MCP 的 `trace(artifact, item_id, part?, limit, offset)` SHALL 在指定成品解析到的版本中找該項目，沒有 `part` 時找全部部件。它 SHALL 回傳項目的 `type`、所在部件、來源（依來源版本分組，含編號、檔名、位置）與上游紀錄（id、type，不含項目自己），分頁套用在上游紀錄。它 MUST 只讀已發佈的 lineage 與同一版本的處理報告（D109）。報告部件 SHALL 以 composer 找，不以部件名找。看不到與不存在的項目，回應 MUST 相同。（D278）

#### Scenario: 一列追到檔案與頁
- **WHEN** 成品有處理報告，取用方以一列的 `item_id` 呼叫 `trace`
- **THEN** 回傳來源編號、檔名與頁碼，以及上游紀錄的 id 與 type

#### Scenario: 成品沒有處理報告
- **WHEN** 成品沒有報告部件，取用方呼叫 `trace`
- **THEN** 回傳來源編號與位置，沒有檔名，並附一句說明

### Requirement: 查詢結果附檔名
MCP 的 `search`、`select`、`list`、`read`、`match`、`traverse`、`follow` 的回應，SHALL 在最上層以 `files` 附上來源版本 id 對檔名的對照，只列這次 `items` 的 `locators` 出現的來源。`files` 最多 50 筆，超過時 SHALL 另帶 `files_count`，值為對得到檔名的來源總數。檔名 MUST 讀自解析到的同一版本的處理報告（同「出處追溯」）。已撤回的來源 MUST NOT 出現。`items` 沒有 `locators`，或沒有來源對得到檔名時，MUST NOT 帶 `files`，其餘回應不變。（D284）

#### Scenario: 結果直接帶檔名
- **WHEN** 成品有處理報告，取用方以 `select` 取得依據 `sample-02` 的列
- **THEN** `files` 含該來源版本 id 與 `sample-02` 的檔名

#### Scenario: 來源超過 50 個
- **WHEN** 一次結果的 `locators` 有 51 個對得到檔名的來源
- **THEN** `files` 有 50 筆，`files_count` 為 51

#### Scenario: 找不到檔名
- **WHEN** 成品沒有報告部件，或報告沒有列出結果的來源
- **THEN** 回 `ok` 與相同的 `items`，沒有 `files`

#### Scenario: 鎖定舊版本
- **WHEN** 新版本的報告改了一個來源的檔名，取用方以 `名稱@舊版本` 查詢
- **THEN** `files` 是舊版本的報告記下的檔名

### Requirement: 寫錯名稱時列出正確的名稱
`select` 的 `table`，或 `columns`、`where`、`group_by`、`aggregate`、`order_by` 用到的欄不存在時，SHALL 回 `bad_request`，`error` SHALL 列出該部件的表或該表的欄。欄有原表頭時 SHALL 一起列出。分組或聚合後的 `order_by` 名稱不存在時，`error` SHALL 列出可用的排序名稱。`order_by`、`aggregate` 的格式不符時，`error` SHALL 寫出正確格式的例子。

`match` 的第一頁沒有結果，且 `kind` 或 `props` 的屬性名不存在時，`hint` SHALL 列出圖有的種類或屬性名。`traverse` 找到起點但沒有走到邊，且 `edge_kinds` 或 `node_kinds` 有不存在的種類時，SHALL 帶 `hint` 列出圖有的種類。

成品名稱找不到時，MCP 的 `error` SHALL 列出名稱含這段文字的成品，最多 5 個。名單 MUST 只含 `discover` 會列出的成品。

列出的名稱 MUST 只由呼叫者可見的資料產生，規則同 `describe`。撤回的名稱與不存在的名稱，除了回顯的字，回應 MUST 相同。表、欄、種類與屬性每次最多列 50 個名稱、共 1,000 個字元，超過時 SHALL 寫明還有幾個。回顯的輸入 MUST 截短到 100 個字元。平台 MUST NOT 自動改用別的名稱查詢。有結果的查詢 MUST NOT 為此增加資料庫查詢，唯一的例外是 `traverse` 有給種類而沒有走到邊。（D285）

#### Scenario: 用原表頭當欄名
- **WHEN** 表 `lots` 的欄 `c1` 的原表頭是「批號」，取用方以 `order_by: [["批號", "desc"]]` 查詢
- **THEN** 回 `bad_request`，`error` 含「沒有這個欄：批號」與「c1（批號）」

#### Scenario: 已撤回的欄與表不列出
- **WHEN** 一個欄只有依據 `sample-02` 的值，`sample-02` 撤回後取用方寫錯欄名
- **THEN** `error` 沒有那個欄的名稱與原表頭

#### Scenario: 名稱很多
- **WHEN** 一個表有 200 欄，取用方寫錯欄名
- **THEN** `error` 最多列 50 個欄，並寫明還有幾個

#### Scenario: 邊的種類寫錯
- **WHEN** 圖只有 `feeds` 一種邊，取用方以 `edge_kinds: ["Feeds"]` 呼叫 `traverse`，起點存在
- **THEN** 回傳起點本身，`hint` 列出 `feeds`

#### Scenario: 成品名稱只寫一半
- **WHEN** 已 release 的成品名為 `demo-line/upkeep`，取用方以 `demo-line` 查詢
- **THEN** 回 `not_found`，`error` 列出 `demo-line/upkeep`

### Requirement: 合成項目
聚合的一組、子目錄、`describe` 的結果 SHALL 以合成項目回傳：`item_id` 為 `<artifact>@<version>/a-<雜湊>`（同一版本、同一請求相同）；`classification` 為 `null`；`review` 為參與者的最低者；有參與者為 `stale` 時 `state` 為 `stale`；`locators` 為參與者的合併並去重到（來源, 容器）；`based_on` 列出參與者的 `item_id`，最多 1000 個；`based_on_count` 為參與者總數。`trace` 對合成項目 SHALL 回 `not_found`。

#### Scenario: 聚合不合成等級
- **WHEN** 同一組有一列依據 `classification` 為 C 的來源、一列依據 B 的來源，以 `count` 聚合
- **THEN** 該組的 `classification` 為 `null`，`based_on` 含兩列的 id

#### Scenario: 合成項目追溯到參與的列
- **WHEN** 呼叫者對一個聚合結果的 `item_id` 呼叫 `trace`，再對其 `based_on` 中的一個 id 呼叫 `trace`
- **THEN** 前者回 `not_found`，後者回傳該列的 lineage

### Requirement: 把關的順序
每個操作 SHALL 依序：(1) 檢查成員資格與 grant，不符時依是否上 catalog 回 `no_grant` 或 `not_found`；grant 只到 artifact，涵蓋全部部件（D178 第 (2) 點，已確認）；(2) 解析版本，已清除者回 `purged`；(3) 驗證部件、`op` 須屬所指定部件的型別、參數；(4) 排除 `lineage_ids` 與已撤回 id 有交集、`flagged`、以及 `review="human-reviewed"` 時非 `human-reviewed` 的資料；(5) 套用呼叫者的條件；(6) 分組、聚合、推得目錄、統計形狀；(7) 排序與分頁；(8) 寫取用紀錄（D174，見 `record-access-usage`；access layer 不另寫 audit）。第 4 步 MUST 在容器的查詢中、第 5、6 步之前套用，對跟隨與鎖定的版本相同。參數驗證 MUST 在 grant 檢查之後。

#### Scenario: 聚合不含已撤回的列
- **WHEN** `t_pages` 有 `sample-01` 的 9 列與 `sample-02` 的 10 列，`sample-02` 撤回後以 `count` 聚合
- **THEN** 結果為 9，跟隨 `current` 與鎖定舊版的結果相同

#### Scenario: 沒有 grant 時探不到欄名
- **WHEN** 沒有 grant 的呼叫者對一個已上 catalog 的 `rdb` artifact 用不存在的欄名查詢
- **THEN** 回 `no_grant`，回應不含任何欄名

#### Scenario: Grant 撤銷立即生效
- **WHEN** 取得第一頁的 `next_cursor` 後撤銷 grant，再以該 cursor 取下一頁
- **THEN** 回 `no_grant` 或 `not_found`，沒有項目

### Requirement: Audit
（D174：取用的紀錄改記在取用紀錄容器，欄位與寫入方式以 `record-access-usage` 為準，本 requirement 的「audit」即指該紀錄。）每次 `query`、`discover`、`trace` 呼叫 SHALL 寫一筆取用紀錄，含 principal、access_project、on_behalf_of、操作（`query.<op>`、`discover`、`trace`）、status、回傳的 `item_id`；合成項目另記它列出的 `based_on`。被拒、`bad_request`、`too_large`、`timeout` MUST 同樣記錄。

#### Scenario: 被拒的呼叫也有紀錄
- **WHEN** 沒有 grant 的呼叫者呼叫 `knowledge.select`
- **THEN** 取用紀錄新增一筆操作為 `query.select`、status 為 `no_grant`、`item_id` 為空的紀錄

### Requirement: 大小、分頁與時限
`select`、`list`、`match` 的 `limit` SHALL 預設 20、上限 100；有下一頁時 SHALL 回傳不透明的 `next_cursor`，其中鎖定第一頁解析到的版本；帶 cursor 的請求與第一頁不同時 SHALL 回 `bad_request`。每一頁 MUST 重走全部把關步驟。`search` 的 `top_k` 上限 50。序列化後超過 1 MB 的回應 SHALL 回 `too_large` 且不含項目。單次呼叫超過 10 秒 SHALL 中止並回 `timeout`。

#### Scenario: 翻頁期間發佈新版
- **WHEN** 跟隨 `current` 取得第一頁後發佈新版本，再以 `next_cursor` 取第二頁
- **THEN** 第二頁的 `artifact.version` 與第一頁相同，兩頁沒有重複的 `item_id`

#### Scenario: 查詢逾時
- **WHEN** 以 monkeypatch 讓容器查詢耗時超過 10 秒
- **THEN** 回 `timeout`，audit 有對應的紀錄

### Requirement: 工具定義
`kmp-sdk` SHALL 提供 `kmp.access.TOOLS`：十個依 MCP 規格（2026-07-28）Tool 形狀的定義——`knowledge.discover`、`describe`、`search`、`select`、`list`、`read`、`match`、`traverse`、`follow`、`trace`——除 `knowledge.discover`、`knowledge.trace` 外各有選填的 `part` 參數（D178 之後；`knowledge.follow` 依 Q11，提案），各有 `name`、`title`、`description`、根為 `type: "object"` 且 `additionalProperties: false` 的 `inputSchema`、`outputSchema` 與 `readOnlyHint: true` 的 `annotations`，順序固定。參數 MUST NOT 含 principal、access_project、on_behalf_of。`kmp.access.to_call(name, arguments)` SHALL 把工具呼叫轉成對應的 access 操作與參數。本 requirement 是否仍由本平台交付待需求方確認（D171、D173：agent 改由另一個團隊開發）；原有的「agent template 的 `ctx.knowledge` 提供 `discover`」隨 agent template 劃出範圍，不列入。

#### Scenario: 身分由呼叫端帶入
- **WHEN** 以 `to_call("knowledge.select", {...})` 取得操作與參數後，以呼叫者的 principal、access_project、on_behalf_of 呼叫 access layer
- **THEN** 取用紀錄的 principal 與 on_behalf_of 為呼叫端帶入的身分，回傳與直接以同樣參數呼叫 `query` 相同

#### Scenario: 參數不合 schema
- **WHEN** 以多一個鍵 `access_project` 的參數呼叫 `to_call("knowledge.list", …)`
- **THEN** 被拒絕，沒有呼叫 access layer
