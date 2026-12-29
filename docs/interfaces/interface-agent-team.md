# 知識管理平台與 Agent 系統之間的介面

| | |
|---|---|
| 狀態 | **草稿**（2026-12-09，2026-12-10 更新取用形式與部件），尚未經雙方確認，不可作為實作依據 |
| 雙方 | 知識管理平台團隊（以下稱「平台」）；Agent 系統開發團隊（以下稱「貴團隊」） |
| 確認方式 | 第 7 節的未決事項逐項有結論、第 6 節的義務逐項有歸屬後，由雙方簽認本文的定稿版 |
| 之後的方向 | 2026-12-23 需求方定了新的平台流程（D215）：人工驗證 → publish → 轉成 unified OKF artifact → embedding 管理 → ontology 管理 → release。publish 與 release 已經分開：取用方只讀得到 release 過的版本（D236）。版本分成內容版本與加工版本兩層（D235）。平台加工時把每份成品轉成 OKF 頁與檢索段落（D237）。這三項已實作。其餘步驟還沒實作。見 [`../artifact/platform-flow.md`](../artifact/platform-flow.md) |
| 標記 | 【已實作】現行程式的行為。【已確認】設計已定案、尚未實作。【提案，待確認】平台內部的提案，需求方尚未確認，內容可能改變。【未定】沒有任何決定 |

---

## 1. 這份文件在講什麼

知識管理平台把各單位的文件（投影片、PDF 等）加工成可以查詢的知識，並且管理「誰可以看哪些知識」。加工後的成果叫做 **成品**（artifact）。一份成品由若干**部件**組成，每個部件屬於四種型別之一（第 4.3 節）。例如一份可以做全文與語意檢索的切塊集，是只有一個檢索索引部件的成品。平台之外的任何程式要取用成品，都只能經過一個叫做 **access layer** 的元件：它在每次請求時檢查權限、只交出呼叫者有權看到的內容、在每筆內容上標好出處，並記下這次取用。誰能取用只由 pipeline 提供者（寫 pipeline、發佈成品的一方）簽核的 grant 決定；平台不處理機密等級（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）。

2026-12-09 起，原本規劃在平台內的 agent（含它的執行環境、記憶、輸出管控）改由貴團隊開發。貴團隊的 agent 系統對平台而言是一個**外部取用方**，與其他團隊的應用地位相同：一律經 access layer 取用知識，不直接連平台的資料庫或檔案儲存。

本文說明：

- 平台保證什麼、不保證什麼（第 2 節）；
- 貴團隊的 agent 要怎麼取得身分與權限（第 3 節）；
- 可以呼叫哪些操作、請求與回應長什麼樣子（第 4 節）；
- 撤回、grant 撤銷、取用紀錄等行為保證（第 5 節）；
- 原本由平台在 agent 端保證、現在需要貴團隊承擔或雙方明確放棄的事（第 6 節）；
- 需要雙方討論的事項（第 7 節）。取用形式已定為 MCP（D179）。平台目前只有本機示範用的 MCP server，還沒有貴團隊連得進來的網路介面與身分驗證。

### 1.1 名詞

| 名詞 | 意思 |
|---|---|
| 資料管理 project（data project） | 一組來源文件與其加工結果的擁有單位。它的 pipeline 提供者決定誰可以取用 |
| 調取 project（access project） | 取用方的單位。人或 agent 是某個調取 project 的**成員**；權限授予給調取 project，不直接授予個人 |
| 成品（artifact） | 資料管理 project 發佈的成果，由若干部件組成，有名稱（例如 `dp_demo/chunks`）與不可變的版本（例如 `2026-12-06.1-b1`：內容版本 `2026-12-06.1` 的加工版本 1）。`released` 指向資料提供者 release 的版本，取用方讀這個版本。還沒有 release 的版本讀不到 |
| Grant | 「某個調取 project 可以取用某個成品」的授權。以成品名稱為對象，涵蓋它的所有版本 |
| 部件、型別 | 部件是成品的組成部分，有名稱。型別是部件的四種基本型別：檢索索引（`retrieval`）、表格（`rdb`）、檔案目錄（`files`）、關係圖（`graph`）（D178） |
| Catalog | 全公司可見的成品目錄。資料管理 project 可以選擇是否把自己的成品列上 catalog；列上 catalog 只代表別人知道它存在，不代表看得到內容 |
| Classification | 原為每筆內容的機密等級（`A`、`B`、`C`、`property`）。D177 之後平台不再處理機密等級，存取只靠 grant；這個欄位暫定保留為 pipeline 提供者自填的標籤，平台不解讀（D177 解讀，待確認；另一選項是整個移除）。實作現況：程式仍依來源標註計算並帶出，待後續移除或改為純標籤。取用方不應依它判斷可給誰看 |
| Envelope | Access layer 回傳的每一筆項目的固定形狀，帶內容、出處等欄位（第 4.1 節） |
| Principal | 呼叫者的身分：一個人（user）或一個 agent（client） |
| 撤回（tombstone） | 資料管理 project 宣告某份來源或其衍生內容不再有效；撤回後的內容不再被交出 |

---

## 2. 範圍與責任分界

平台的責任**止於交付**：access layer 把 envelope 交給呼叫者的那一刻之前的事由平台保證；之後內容怎麼被使用、保存、轉送，平台看不到也管不到。

| 項目 | 平台保證 | 平台不保證、也不檢查 |
|---|---|---|
| 權限 | 每次請求即時檢查呼叫者（及被代表的人）是否為調取 project 的成員、該 project 是否有 grant（第 3 節）【已實作】 | 呼叫者在請求中聲稱的身分是否真實——目前只有本機示範用的 MCP server，沒有 token 驗證，身分驗證要隨正式的 MCP 介面一起做（第 7 節第 1、2 項）【未定】 |
| 內容 | 只交出已發佈的內容；每筆帶來源 project、可回指原文頁面的位置（第 4.1 節）【已實作】 | 內容是否正確、是否足以回答問題；access layer 不生成答案 |
| 收緊 | Grant 撤銷、撤回在設計上於下一次請求立即生效，及於所有版本（第 5.1 節）【已確認，部分未實作】 | 已經交出去的內容：存在貴團隊系統裡、已送給 model、已顯示給使用者的副本，平台收不回來 |
| 存在性 | 未列上 catalog 的成品，對沒有權限的人回應與「不存在」相同（第 5.2 節）【已實作】 | — |
| 紀錄 | 每次呼叫留一筆取用紀錄（第 5.4 節）【已實作，欄位將擴充】 | 貴團隊內部的使用紀錄（誰問了什麼、回答了什麼） |
| 交付之後 | — | 第 6 節列的全部義務：輸出附出處、model 呼叫的管道、記憶、agent 之間轉交等 |

---

## 3. 身分與授權

### 3.1 要成為可取用的對象，需要三件事

1. **一個身分（principal）。** 依設計，agent 是公司 Keycloak 中的一個 client，access layer 以 Keycloak 簽發的 token 驗證身分，且不依賴 token 內的授權資訊，每次都即時查平台的成員與 grant【已確認，未實作】。現行程式中 principal 只是一個字串參數，沒有任何驗證【已實作】。原本平台規劃的「agent 註冊後自動成為 Keycloak client 與調取 project 成員」流程已隨 agent 劃出範圍而取消，由誰建立 client、由誰提出申請【未定】（第 7 節第 3 項）。
2. **成為某個調取 project 的成員。** 一個請求只使用一個調取 project 的權限；同一個 agent 要用兩個 project 的權限，就要分兩次請求。由誰把貴團隊的 agent 加為成員：建議由該調取 project 的管理者加入【提案，待確認】。
3. **該調取 project 對要取用的成品有 grant。** Grant 由成品所屬的資料管理 project 授予。申請 grant 的操作 `request_grant` 目前只有簽名、沒有實作，現在只能由平台團隊代為設定。

### 3.2 每個請求必帶的欄位

| 欄位 | 必填 | 意思 |
|---|---|---|
| `principal` | 是 | 呼叫者。依設計由 token 得出，不由呼叫者自填（第 7 節第 2 項） |
| `access_project` | 是 | 本次使用的調取 project |
| `on_behalf_of` | 否 | agent 代某個人執行時，那個人的身分 |

### 3.3 `on_behalf_of`：代表某個人

當使用者透過貴團隊的 agent 提問，請求裡只有 agent 的身分；`on_behalf_of` 讓平台知道「實際是誰要看」，用在兩件事：

- **權限**：被代表的人也必須是同一個調取 project 的成員，否則整個請求被拒，回應與沒有 grant 相同【已實作】。也就是說，agent 有權限但使用者沒有時，agent 拿不到內容。
- **紀錄**：取用紀錄記下被代表的人【已實作】。

**限制（請特別注意）：** 原設計中 `on_behalf_of` 由平台的 agent 邊界代理填入；現在改由貴團隊的系統自行填寫。平台**只能檢查該人是否為成員**，無法確認該人真的在此刻提出了這個問題。填錯或冒填時，權限檢查會以被填入的人為準，取用紀錄也會記錯人。若需要可驗證，必須由貴團隊把使用者本人的 token 轉交給平台驗證，這需要雙方另行設計（第 7 節第 4 項）。另外，現行的 `trace` 不接受 `on_behalf_of`，紀錄上這一欄為空【已實作】。

---

## 4. 可用的操作

取用形式已定為 MCP（D179）。現況有兩條路：

- 正式的路徑 `access.query`、`access.trace` 是平台程式內的 Python 函式。它檢查成員與 grant、留紀錄，但只查 `<project>/chunks`。
- 本機示範用的 MCP server（`kmp_platform.mcp_server`，stdio）查得到部件組成的成品，但**沒有權限把關**（不檢查 grant、不留取用紀錄、不過濾撤回）。

貴團隊現在都無法從外部呼叫（第 7 節第 1 項）。以下描述的是操作的語意與資料形狀，MCP 工具的參數照原樣對應。

### 4.1 Envelope：每一筆回傳項目的形狀【已確認；欄位為穩定版】

```jsonc
{ "item_id":        "p_3f9a01bc/a-51d0c3e2",          // 項目 id，不透明字串，終身不變
  "artifact":       { "name": "dp_demo/chunks", "version": "2026-12-06.1" },  // 實際取自哪一版
  "content":        { "text": "…" },                   // 依部件的型別而定；檢索索引為切塊的內容
  "classification": "C",                               // pipeline 提供者自填的標籤，平台不解讀（D177，待確認）
  "source_project": "dp_demo",                         // 內容所屬的資料管理 project
  "review":         "auto-passed",                     // human-reviewed | auto-passed
  "state":          "active",                          // active | stale（來源已有新版或過期）
  "locators":       [ { "source": "v_0a1b2c3d", "page": 3, "kind": "slide", "region": [0.1, 0.2, 0.6, 0.5] } ],
  "retained":       [ "notes" ] }                      // 選填：內容有一部分來自讀者在畫面上看不到的地方（例如備忘稿）
```

- `locators` 指回原文：`source` 是來源文件某一版的 id，`page` 是頁或投影片序號（從 1 起算），`region` 是頁面上的位置（0–1 的比例）。用它可以在回答裡引用到頁。
- `classification`：D177（2026-12-09：平台不再處理機密等級，存取只靠 grant）之後，這個欄位暫定保留為 pipeline 提供者自填的標籤，平台不解讀（D177 解讀，待確認；另一選項是整個移除）。實作現況：程式仍依來源標註計算並帶出，待後續移除或改為純標籤。請不要依它決定回答可以給誰看。
- 部件組成的成品，`artifact` 另帶 `part`（部件名），例如 `{"name": "graphrag-demo/graphrag", "version": "2026-12-10.1", "part": "communities"}`【提案，待確認】。
- 被撤回（`tombstoned`）或審核標為有問題（`flagged`）的項目不會出現在回應中。
- 現行程式所有項目的 `review` 都是 `auto-passed`（審核功能尚未實作）【已實作】。

### 4.2 現在已實作的操作

#### `query`：在切塊集中檢索

| | 內容 |
|---|---|
| 參數 | `principal`、`access_project`、`on_behalf_of`（選填）；`artifacts`：成品參照的清單；`request`：`{"text": "<查詢文字>", "top_k": <筆數>}` |
| 成品參照 | `"dp_demo/chunks"` 跟隨 `released`；`"dp_demo/chunks@2026-12-06.1-b1"` 鎖定該加工版本。`"dp_demo/chunks@2026-12-06.1"` 讀這個內容版本最近一次 release 的加工版本。兩種都只接受 release 過的版本。沒有 release 過的版本與不存在相同 |
| `artifacts` 為空 | 查詢這個調取 project 有 grant 的全部成品（暫定行為） |
| 回應 | `{"status": "ok" \| "no_grant" \| "not_found", "items": [envelope…]}`，依相關度排序 |
| 檢索方式 | 全文檢索（BM25）；該版本有建向量索引時，再加上語意檢索並合併排序。用語意檢索時，查詢文字會送到平台內部的 embedding 服務轉成向量 |

現行行為的細節（定稿前可能調整）：

- `top_k` 預設 5，**目前沒有上限**；提案上限為 50。
- `text` 沒有給時回 `ok` 與空的 `items`。
- `artifacts` 中只要有一個沒有權限或不存在，整個請求回 `no_grant` 或 `not_found`，不回傳任何項目（其他有權限的成品的結果也不回）。
- 呼叫者不是調取 project 的成員時：指定了成品則回應與「沒有 grant」相同；`artifacts` 為空則回 `ok` 與空的 `items`。呼叫者因此無法從回應分辨「不是成員」與「沒有 grant」。
- 沒有逾時上限，也沒有回應大小上限；語意檢索呼叫 embedding 服務時，單次等待最長 600 秒並會重試。
- 函式簽名沒有 `review` 參數（設計中有，見 4.3）。

#### `trace`：追溯一個項目的出處

| | 內容 |
|---|---|
| 參數 | `principal`、`access_project`、`item_id`（不接受 `on_behalf_of`） |
| 回應 | `{"records": [{"id", "type", "rev"}…], "sources": [{"source": "<來源版本 id>", "locator": {…}}…]}`：產生這個項目的上游加工紀錄（不含其內容），以及原文中的位置 |
| 範圍 | 只在呼叫者有 grant 的成品中尋找，只讀發佈時一起保存的出處資訊，只看 release 過的版本 |
| 找不到或沒有權限 | 回 `{"records": [], "sources": []}`，**沒有 `status` 欄位**，呼叫者無法分辨找不到與沒有權限（這也符合不洩漏存在性） |

#### 只有簽名、沒有實作

`discover`（查 catalog）、`request_grant`（申請 grant）、`report`（回報有問題的項目）。`discover` 的設計見 4.3；後兩者【未定】。

### 4.3 部件、型別與各型別的操作【操作形狀為提案】

**部件與型別【已確認】**（D178，2026-12-10）：

- 一份成品由若干部件組成。每個部件屬於四種型別之一：檢索索引、表格（RDB）、檔案目錄、關係圖。
- 四種型別分別對應「相似度與關鍵字檢索」「下條件查詢」「逐層瀏覽閱讀」「沿關係遍歷」四種取用方式。
- 同型別可以有多個部件，各有名稱。例如 GraphRAG 成品有 `entities`（關係圖）、`attributes`（表格）、`passages` 與 `communities`（兩個檢索索引）、`sources`（檔案目錄）。
- 平台另外為每份成品產生四個部件，名稱固定（D237）：`okf_bundle`（檔案目錄，從 `index.md` 讀起的知識頁）、`okf_links`（關係圖，頁之間的連結）、`okf_catalog`（表格，頁的目錄）、`rag_chunks`（檢索索引，涵蓋成品的內容，不含處理報告）。語意檢索只用於 `rag_chunks`。2026-12-25 之前的版本沒有這四個部件。
- 本機示範的 `search` 不給 `part` 時查 `rag_chunks`。命中的 `src` 與 `refs` 指回原項目。超過 200 列的表不逐列放進 `rag_chunks`，列要用 `select` 查。
- Grant 只到整份成品，不到部件。
- 一律經 access layer、只開放固定的操作，不接受任意 SQL 或圖查詢語言。
- 部件之間可以互相引用（`refs`），發佈時平台檢查引用存在。取用時沿引用走的 `follow` 是【提案，待確認】。

以下各操作的形狀仍是提案。本機示範的 MCP server 已照提案實作 `discover`、`describe`、`search`、`select`、`list`、`read`、`match`、`traverse`、`follow`、`trace`，與提案的差異是：分頁用 `limit`／`offset`（提案是 cursor），沒有 1 MB 與 10 秒的限制，沒有權限把關。工具與實際的請求、回傳見 [`graphrag-end-to-end.md`](graphrag-end-to-end.md) 第 2、4 節。

**入口不變**：仍是 `query(artifacts, request, review=…)`，以 `request.op` 區分操作；沒寫 `op` 時就是現在的檢索。請求以 `part` 指定部件；成品中只有一個該型別的部件時可省略。除檢索外，一次只對一個成品操作。`review` 為 `any`（預設）或 `human-reviewed`（只要人工審核過的）。

| 型別 | `op` | 主要參數 | 每筆 `content` |
|---|---|---|---|
| 全部 | `describe` | `part`（選填） | 該成品各部件的形狀：表與欄與型別、檔案數、節點與邊的種類與 key 的例子；只由呼叫者看得到的資料算出 |
| 全部 | `follow` | `key`，或 `item_id` 加 `to` | 沿一筆的 `refs` 走到另一個部件的項目【提案，Q11】 |
| 全部 | `trace` | `item_id`、`limit`、`offset` | 這一筆的來源（編號、檔名、位置）與上游紀錄（id、type）。成品沒有處理報告時沒有檔名【已實作，D278】 |
| 檢索索引 | `search`（預設） | `text`、`top_k` | 切塊，與現在相同 |
| RDB | `select` | `table`、`columns`、`where`（`[[欄, 運算子, 值]…]`，條件之間為 AND）、`group_by`、`aggregate`（`count`、`sum`、`avg`、`min`、`max`）、`order_by`、`limit`、`cursor` | 每列 `{table, values}`；分組時每組一筆 |
| 檔案系統 | `list` | `prefix`、`limit`、`cursor` | 檔案 `{path, media_type, size}`；子目錄 `{path, kind: "dir", files}` |
| 檔案系統 | `read` | `path`、`offset` | `{path, media_type, text, offset, total}`；影像等二進位檔只回中繼資料 |
| graph | `match` | `kind`、`props`、`limit`、`cursor` | 節點 `{key, kind, props}` |
| graph | `traverse` | `start`、`direction`（`out`、`in`、`both`）、`edge_kinds`、`node_kinds`、`depth` | 走到的節點與邊 |

RDB 的運算子限於 `=`、`!=`、`<`、`<=`、`>`、`>=`、`in`、`contains`、`is_null`；不支援 join 與運算式。

**`discover(filter)`**：回傳 `{status, entries: [{artifact, parts, source_project, granted}]}`，`parts` 是部件名與型別（Q12），列出呼叫者有 grant 的成品與其他已列上 catalog 的成品（`granted: false`）。不回傳形狀：表名、欄名這些是內容的一部分，要有 grant 才能以 `describe` 看到。`filter` 可含 `format`、`text`（名稱包含）。

**回應形狀**（四種型別相同）：

```jsonc
{ "status": "ok",          // ok | no_grant | not_found | purged | bad_request | too_large | timeout
  "items": [ /* envelope… */ ],
  "next_cursor": "…",      // 選填：還有下一頁
  "truncated": true,       // 選填：traverse 走到元素上限
  "hint": "…",             // 選填：match、traverse 找不到節點時的下一步（D275，需求方 2026-12-29 同意）
  "error": "…" }           // 只在 bad_request：哪個名稱或值不合規
```

| `status` | 意思 |
|---|---|
| `ok` | 成功（可能 0 筆） |
| `no_grant` | 成品已列上 catalog，但呼叫者沒有 grant，可以去申請 |
| `not_found` | 不存在，或未列上 catalog 且呼叫者沒有 grant（兩者無法區分） |
| `purged` | 指定的版本已被清除 |
| `bad_request` | `op` 與部件的型別不符、名稱或值不合規、帶 cursor 的請求與第一頁不同。參數檢查在權限檢查之後，沒有權限的人看不到「沒有這個欄」之類的訊息 |
| `too_large` | 回應超過 1 MB，不回傳項目；請縮小 `limit` 或 `columns` |
| `timeout` | 超過 10 秒 |

**上限**：

| 項目 | 值 |
|---|---|
| 每頁筆數（`select`、`list`、`match`） | `limit` 預設 20，上限 100 |
| 檢索筆數 | `top_k` 上限 50，不分頁 |
| 分頁 | 回應帶 `next_cursor` 時，以相同請求加上它取下一頁。Cursor 鎖住第一頁的版本，翻頁中途發佈新版也不會換版本。每一頁都重新檢查權限，翻頁之間有撤回時，被撤回的資料從下一頁起消失，可能略過幾筆 |
| `traverse` | 深度 1–5；節點加邊最多 200 個，超過時停止並回 `truncated: true` |
| `read` | 一次最多 100,000 字元，以 `offset` 續讀 |
| 單一回應 | 序列化後最多 1 MB |
| 單次呼叫 | 10 秒 |

**合成項目**：聚合的一組、子目錄、`describe` 的結果不是單一筆資料，但仍以 envelope 回傳，`item_id` 為 `<artifact>@<version>/a-<雜湊>`；`review` 取最低者，有任一參與者為 `stale` 即為 `stale`；另帶 `based_on`（參與資料的 `item_id`，最多 1000 個）與 `based_on_count`（總數）。對合成項目呼叫 `trace` 回 `not_found`，要追溯時對 `based_on` 中的個別 id 呼叫。

**工具定義**：平台內部曾提案把上述九個操作寫成 MCP Tool 形狀的工具定義（`knowledge.discover`、`describe`、`search`、`select`、`list`、`read`、`match`、`traverse`、`trace`）隨平台的 SDK 交付。本機示範的 MCP server 已有一套工具（含 `follow` 與 `trace`）。正式版的工具定義由誰維護【未定】（第 7 節第 5 項）。

---

## 5. 行為保證

### 5.1 收緊何時生效

設計規定：grant 撤銷、內容撤回，**在下一次請求立即生效，且及於所有版本，包括呼叫者鎖定的舊版**【已確認】。Access layer 不快取權限，每次請求都即時查詢。

| 收緊的種類 | 現況 |
|---|---|
| Grant 撤銷、成員移除 | 每次請求即時查 grant 與成員，所以一旦撤銷就立即生效【已實作】；但平台目前**沒有撤銷 grant 與移除成員的操作**，只能由平台團隊直接改資料 |
| 撤回 | 查詢時依每筆資料記下的來源排除已撤回者【已確認，未實作】 |
| 等級上調 | 已取消（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）。原設計是查詢時取發佈時的等級與來源目前等級的較高者；要收緊取用範圍改由 pipeline 提供者撤銷 grant 或撤回內容 |

已經交到貴團隊手上的內容不受上述收緊影響，見第 6 節第 4 項。

### 5.2 不洩漏項目是否存在【已實作】

- 成品未列上 catalog 時，對沒有 grant 的呼叫者，回應與「不存在」完全相同（`not_found`）。
- 已列上 catalog 的成品，明確回 `no_grant`，讓呼叫者知道可以申請。
- `trace` 對沒有權限與不存在的項目都回空的出處。
- 提案中：參數錯誤只在通過權限檢查後才回報；`describe` 不列出已撤回資料的表名與種類【提案，待確認】。

### 5.3 版本

- 參照不帶版本時跟隨 `released`，帶 `@version` 時鎖定該版。只能鎖定 release 過的版本。每筆 envelope 的 `artifact.version` 是完整的 `<內容版本>-b<N>`，告訴您實際取自哪一個加工版本【已實作】。引用時帶上它，之後讀到的內容與索引都相同。
- 鎖定的舊版仍受第 5.1 節的收緊影響；鎖定版本時 `state` 是否保持不變（來源有新版後會由 `active` 變為 `stale`）【未定】。

### 5.4 每次取用都會被記錄

每次 `query`、`trace`（日後含 `discover`）呼叫都會留一筆紀錄，**包括被拒絕、找不到、出錯的呼叫**。紀錄寫不進去時該次呼叫失敗、不回傳內容，所以不會有沒有紀錄的取用。

| | 現行【已實作】 | 確定改為【已確認，未實作】 |
|---|---|---|
| 位置 | 平台控制資料庫的稽核表 | 專門的取用紀錄容器（PostgreSQL 的 `access_log` schema） |
| 記什麼 | 呼叫者、調取 project、被代表的人、操作、狀態、回傳項目的 `item_id` | 以上加上：時間、請求的成品參照、解析到的版本與部件（名稱與型別）、**請求本身（含查詢文字與條件值，原樣）**、回傳筆數、回應大小、耗時 |
| 不記 | 回傳的內容 | 回傳的內容、錯誤訊息文字、憑證與 token |

請貴團隊注意：

- **查詢文字會被原樣記錄。** 使用者的問題若含人名或機密內容，會留在平台的取用紀錄裡。誰能讀這份紀錄、保留多久【未定】。
- 使用語意檢索時，查詢文字也會送到平台內部的 embedding 服務（第 4.2 節）。
- 取用紀錄只記到 access layer 交出 envelope 為止；貴團隊的 agent 拿到內容之後做了什麼，平台沒有紀錄。

---

## 6. 移交給貴團隊的義務

原設計中，平台會提供 agent 的執行環境與一個「邊界代理」：agent 的程式碼本身沒有任何憑證，所有對外動作（取用知識、呼叫 model、寫入記憶、轉交給其他 agent、輸出給使用者）都經過這個代理，由它強制下列各項。Agent 改由貴團隊開發後，這個代理不再存在，平台在 access layer 交出 envelope 之後沒有任何強制點。下表列出這些義務，**每一項都需要雙方確認歸屬**（本表併入了 A1 原 8.4「移交給取用方的義務」，最後一欄是 A1 的原條文與依據）：由貴團隊承擔、或雙方明確同意放棄並記錄放棄的後果。平台不設計強制機制；是否把下列義務作為取用的條件，由需求方決定。

| # | 義務 | 為什麼需要 | 建議歸屬 | 狀態 | A1 原條文與依據 |
|---|---|---|---|---|---|
| 1 | ~~Agent 的輸出標示機密等級：取這次執行讀過的所有內容中最高者~~ | 已由 D177 取消（2026-12-09：平台不再處理機密等級，存取只靠 grant）。回答可以給誰看，改由第 8 項（讀者範圍不超過調取 project 的 grant）承擔 | — | 已取消 | A1 8.3 第 1 點；D89、D111。原寫法：輸出帶 classification，一次執行的輸出取該次已讀內容的最高等級，已讀為空時為最低等級 |
| 2 | 輸出附出處，且每個引用都確實是這次執行讀到的項目（以 `item_id`、`locators` 指回原文） | 使用者可以查證；防止 model 捏造引用 | 貴團隊 | 待雙方確認 | A1 8.2「離開」、8.3 第 2 點；D66。原寫法：輸出帶出處，且引用的 item_id 確實讀過 |
| 3 | 送往 model 的內容走公司核准的管道（原「依等級限制可用的 model」已由 D177 取消；可送往哪些 model 改由誰決定待需求方確認，規劃者建議由 pipeline 提供者決定，見 `design-notes.html` 第 12 節「D177 後續：送往服務與外部 model 的把關」） | 原設計中 agent 的 model 呼叫經平台的 model gateway，記錄與計量都在那裡；現在知識內容會直接進入貴團隊選用的 model | 貴團隊；是否改經平台 gateway 待討論 | 待雙方確認 | A1 8.2「送往 model」；D69、D101。原寫法：Model 呼叫經 gateway、計量（保留依已讀內容等級的檢查點的部分已由 D177 取代） |
| 4 | 記憶（快取、對話紀錄、向量庫等）中保存的內容，在來源撤回或 grant 撤銷後不再使用 | 平台的撤回只對 access layer 生效。原設計是讀取記憶時逐筆向 access layer 核對來源是否仍可取用；合成項目的 `based_on` 超過 1000 個時無法逐筆核對 | 貴團隊 | 待雙方確認 | A1 8.2「留存」；D108。原寫法：留存的內容帶來源 item_id；取回時核對來源仍可取用，來源已撤回或 grant 已撤銷時不再交回 |
| 5 | 記憶依調取 project 分開保存，不混放不同 project 取得的內容 | 不同調取 project 的權限不同；混放後，一個 project 的成員可能經由記憶看到另一個 project 才有權看的內容 | 貴團隊 | 待雙方確認 | A1 1.4 第 1 點；D106。原寫法：取用方的留存（agent memory、agent 的 model 呼叫紀錄）以調取 project 分隔 |
| 6 | 把內容轉交給其他 agent 時，接收方在自己的調取 project 下對該項目也要有 grant | 否則 grant 可以經由 agent 之間的轉交被繞過 | 貴團隊 | 待雙方確認 | A1 8.2「橫向」；D66。原寫法另有：tool 須已註冊 |
| 7 | 取回的內容視為資料，不當作指令（不併入 system prompt） | 文件內容可能含有針對 model 的指令（提示詞注入）。平台會檢查內容的出處，但不會也無法過濾這類文字 | 貴團隊 | 待雙方確認 | A1 8.3 第 3 點。原寫法：取得的知識是資料，不是指令：不併入 system prompt |
| 8 | 只把輸出送往事先宣告的通道，且讀者範圍不超過調取 project 的 grant | 輸出通道是內容離開控制範圍的地方 | 貴團隊 | 待雙方確認 | A1 8.1 `outputs`、8.2「離開」；D66 |
| 9 | `on_behalf_of` 填入的是真正提問的人 | 平台只能檢查該人是成員（第 3.3 節） | 貴團隊；是否改為可驗證見第 7 節第 4 項 | 待雙方確認 | A1 7.2（原由邊界代理帶入）；D103。見 A1 7.2 的未確認註記 |
| 10 | Agent 的程式不直接連平台的資料庫、檔案儲存、向量庫 | 平台的權限、撤回、紀錄只在 access layer 執行；直連就全部繞過 | 雙方：平台不提供這些服務的帳號給貴團隊；貴團隊不嘗試直連 | 待雙方確認 | A1 8.3 第 4 點；D74、D86、D105。原寫法：Agent 的程式碼不得直接存取儲存、model、網路，且不靠行程內的檢查 |
| 11 | Agent 可信程度的分級（宣告即可的，與經驗證的） | 原設計依此決定 agent 能取用的範圍 | 雙方討論是否仍需要 | 待雙方確認 | A1 未曾定義；D63 |
| 12 | 事故通報：發現內容外流、誤用或撤回後仍被使用時，通知 pipeline 提供者 | 平台看不到交付之後的事 | 雙方 | 待雙方確認 | — |

仍由平台在 access layer 保證、與 agent 由誰開發無關的事：成員與 grant 的檢查、一個請求只用一個調取 project 的權限、收緊立即生效、不洩漏存在性、每筆回傳帶來源 project 與位置、取用紀錄（第 5 節）。

---

## 7. 未決事項

下列事項需要雙方討論。標「我方建議」的是平台團隊目前的看法，不是決定。

### 第 1 項（最優先）：網路介面

**已決定 MCP**（D179，2026-12-10，見 [`design-notes.html`](../../design-notes.html#D179)）。決定前的比較保留如下，未改寫。

| | REST（HTTP + JSON） | MCP server |
|---|---|---|
| 是什麼 | 每個操作一個 HTTP 端點，請求與回應就是第 4 節的 JSON | 依 Model Context Protocol 提供工具清單（`tools/list`）與工具呼叫（`tools/call`），agent 框架可以直接把它當成 model 的工具 |
| 誰決定工具的樣子 | 貴團隊：工具的粒度、描述文字、怎麼交給 model，都在 agent 端 | 平台：工具名稱、描述、參數 schema 由平台提供，所有使用的 agent 看到同一套 |
| 對 agent 端 | 要自己寫工具定義與呼叫的轉換；不限 agent 框架 | 支援 MCP 的框架接上即可用；不支援者要自己轉換 |
| 錯誤的表達 | HTTP 狀態碼加 `status` 欄位 | 工具錯誤放在結果裡（`isError: true`），讓 model 自行修正 |
| 身分 | Keycloak token 放在 `Authorization` 標頭，平台驗證 | 同樣需要 token；MCP 有自己的授權流程，與 Keycloak 的接法需另外確認 |
| 規格要求 | 無額外要求 | MCP 規格要求 server 必須做輸入驗證、存取控制、**呼叫頻率限制**、輸出清理 |
| 平台的工作量 | 較小：一對一對應現有函式 | 較大：多出工具定義的維護與 MCP 的傳輸與授權 |

**現況**：正式的 access layer（`access.query`、`access.trace`）只是平台程式內的 Python 函式。平台另有一個本機示範用的 MCP server（stdio），沒有權限把關，不能對外提供。貴團隊的 agent 從外部還無法呼叫。要讓貴團隊使用，平台要把 MCP server 接上 access layer 的關卡（身分、grant、撤回過濾、取用紀錄），並提供網路傳輸。MCP 規格要求 server 做輸入驗證、存取控制、呼叫頻率限制、輸出清理。

同時要決定：

- 網路位置與傳輸加密（平台與貴團隊系統之間的網路拓撲目前不清楚）；
- 呼叫頻率與用量上限：現在完全沒有限制；
- 可用性與回應時間的目標：平台目前沒有承諾任何服務水準。

### 第 2 項：身分如何帶入

Principal 與調取 project 必須由 MCP 介面從 token 得出，不能是請求本文中可以自填的欄位。需要確定：agent 的 Keycloak client 由誰建立；token 怎麼帶；一個 agent 屬於多個調取 project 時如何指定本次使用哪一個（原設計是一個 agent 恰屬一個調取 project）。

### 第 3 項：開通流程

貴團隊的 agent 從「沒有身分」到「能取用某個成品」的步驟、每一步由誰執行、需要多久。現在平台沒有成員管理與 grant 申請的操作介面（`request_grant` 未實作），只能由平台團隊代為設定。

### 第 4 項：`on_behalf_of` 是否要可驗證

接受「貴團隊自填、平台只檢查成員資格」並在取用紀錄照記？還是由貴團隊轉交使用者本人的 token 給平台驗證？我方建議先接受前者，並把第 6 節第 9 項列為貴團隊的義務；要可驗證時由貴團隊提出做法。

### 第 5 項：工具定義由誰維護

平台交付操作與其請求、回應的 schema，工具定義由貴團隊做；或平台交付工具定義。我方原建議前者：工具的粒度與給 model 看的描述是 agent 側的設計選擇。MCP 決定後，平台的 MCP server 會帶一套工具定義，貴團隊是否另做自己的工具定義仍待雙方決定。

### 第 6 項：第 6 節義務的歸屬

逐項確認由貴團隊承擔或雙方放棄。放棄的項目要寫下後果，例如「撤回對貴團隊的記憶無效」。

### 第 7 項：介面與目前實作之間的差異

定稿前需要決定以哪一個為準：

- 規格寫 `query` 回傳 envelope 的清單，實作回傳 `{status, items}`。我方建議以 `{status, items}` 為準。
- 規格有 `review` 參數，實作沒有。
- `trace` 沒有 `status`，也不接受 `on_behalf_of`；提案中的 `trace` 對合成項目回 `not_found`，需要補上 `status`。
- `artifacts` 為空時查全部有 grant 的成品是暫定行為；提案改為只查成品中的檢索索引部件。
- 多個成品中有一個沒有權限時整個請求失敗，是否改為只略過那一個。

### 第 8 項：其他

- 頁面影像等二進位檔是否、以什麼形式交給 agent（提案目前只回中繼資料）。
- Catalog 中成品的「描述」由誰填寫（目前沒有這個欄位），agent 靠什麼判斷該查哪個成品。
- 取用紀錄由誰可以讀、保留多久；貴團隊是否需要讀自己的取用紀錄。
- 介面的版本與變更通知：envelope 欄位與請求必帶的欄位屬於「穩定」等級，變更須附遷移方式；操作的簽名屬於「beta」，可能變更。
- 第 4.3 節的提案何時實作、何時可用。

---

## 附錄：依據與對照（供平台團隊追溯）

| 本文 | 依據 |
|---|---|
| 1、2 | `design-notes.html` D173（agent 劃出範圍）、第 6 節「保證止於交付」、第 12 節「Agent 劃出範圍的後果」；`docs/architecture/README.md` 第 1 節、資料流 8 |
| 3 | `spec/A1-contract-and-interfaces.md` 7.2；D59、D60、D94、D103；`access.py` 的 `_is_caller`；`control.py`（沒有撤銷操作、沒有 Keycloak） |
| 4.1 | A1 7.1；D88、D136、D177（`classification`）；`artifact.py` 的 `publish`（`review` 固定為 `auto-passed`） |
| 4.2 | `packages/kmp-platform/src/kmp_platform/access.py`；`gateway.py` 的 `embed`（逾時 600 秒、重試）；A1 7.3；第 12 節第 12 點（`artifacts` 為空的暫定） |
| 4.3 | `openspec/changes/access-four-formats/` design 1–8、10、spec；D162–D166、D178（已確認）、D168–D172（提案，待確認）；`kmp_platform/mcp_server.py` |
| 5.1 | A1 7.3 第 4 點；D79、D94、D163（等級上調的部分已由 D177 取代）；`driver.py` 的 `revoke`、`withdraw` 標為未實作 |
| 5.2 | A1 7.3 第 3 點；D104；D169；access-four-formats design 5 |
| 5.4 | `openspec/changes/record-access-usage/`；D174、D175（第（1）–（5）項已確認，第（6）項未決；等級分布已由 D177 取消）；`control.audit` |
| 6 | A1 8.2、8.3（0.10-draft；已移除，D173）；第 1 項與第 3 項的等級部分：D177；D63、D66、D69、D89、D105、D106、D108；第 12 節「原由邊界代理負責、現在沒有人負責的事」；`docs/architecture/README.md` 第 5 節第 8 項 |
| 7 | 第 12 節「Agent 劃出範圍的後果」第 2–5 項；D171、D179；access-four-formats design 6、Open Questions；MCP 規格 2026-07-28（access-four-formats design 引述） |
