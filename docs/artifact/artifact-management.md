# Artifact 資料管理系統：設計說明

> 2026-12-09 初版，2026-12-10 依 D178（成品是部件的組合）改寫。前提：取用方一律經 access layer 取用，形式為 MCP（D179）。pipeline 提供者的 plugin 以自架服務交付，不拿平台的儲存憑證。平台不處理機密等級（D177）。Agent 不在範圍（D173）。

**狀態的標示**（全文一致）：

| 標示 | 意思 |
|---|---|
| **已實作** | 現行程式就是這樣 |
| 已確認、未實作 | 需求方已決定，程式還沒有。D178 中已確認的是方向本身與四點：同一型別可有多個部件、各有名稱；grant 只到成品；部件之間可以互相引用，發佈時由平台檢查，不合格整次不上架；不做成品樣板 |
| 提案，待需求方確認 | 規劃者的建議。D178 的修訂細節（紀錄怎麼對到部件、引用的寫法、沿引用查、新的兩張表、位置的命名等）都屬此類，編號 Q5–Q23，見 `design-notes.html` 第 12 節「[D178 的待確認點](../../design-notes.html#s12-d178)」 |

現況寫在第 6 節。這是全部文件中唯一的成品現況表。

## 名詞

| 名詞 | 意思 |
|---|---|
| Artifact（成品） | 資料專案的 pipeline 最後一步產出、發佈給別人取用的資料。一份成品由一或多個部件組成，有名稱、有版本。Grant、目錄、版本都以整份成品為單位。 |
| 部件（part） | 成品的組成部分。每個部件有名稱（在成品內唯一）、屬於一種型別，內容由一個 Compose plugin 產生。工程上寫 `part`。 |
| 型別 | 部件的基本型別，共四種：檢索索引、表格、檔案目錄、關係圖（識別字 `retrieval`、`rdb`、`files`、`graph`）。型別決定存在哪個服務、能用哪些查法。 |
| 引用 | 一個部件中的一筆資料指向同一份成品另一個（或同一個）部件中的某個鍵，例如段落指向關係圖的節點。發佈時由平台檢查被指的鍵存在。 |
| 資料管理 project | 擁有一批文件與其加工結果的單位，由 pipeline 提供者管理。成品屬於它。 |
| 調取 project | 取用方的單位（一個團隊、一個應用、一個 agent 系統）。取用時一律以某個調取 project 的身分。 |
| Compose | Pipeline 的最後一個階段，把前面整理好的知識排成部件的內容。內容由 pipeline 提供者自己的 Compose plugin 決定。 |
| Grant | 「某個調取 project 可以取用某份成品」的授權，由該成品所屬資料管理 project 的簽核人員核准。對象是整份成品，涵蓋它的全部部件與全部版本。 |
| 快照 | 資料管理 project 在某一時點所有現行紀錄的（id, 版本）集合。成品的每個版本都記下它取材自哪個快照。 |
| 撤回 | 某份來源文件（或其中某筆紀錄）不再可用。平台以「出處」判斷哪些已發佈的資料受影響。 |
| 出處（lineage） | 每筆已發佈的資料都記下它是由哪些上游紀錄、哪些來源文件的哪一頁產生的。 |

---

## 1. 為什麼需要這套系統

### 1.1 四種基本型別、三個儲存，成品是它們的組合

需求方從「agent 會怎麼調用資料」反推出四種型別，每一種對應一種取用方式：

| 型別 | Agent 怎麼用它 | 生活化的例子 | 放在哪 |
|---|---|---|---|
| 檢索索引 | 用一句話找最相關的幾段文字（語意加關鍵字） | 「上次講到晶圓邊緣良率下降的原因是什麼？」 | Milvus |
| 表格（RDB） | 下條件篩選、分組、統計 | 「列出所有 2026 年第三季、缺陷數大於 10 的批次，依機台分組計數」 | PostgreSQL |
| 檔案目錄 | 像翻資料夾一樣逐層瀏覽，再打開一份讀 | 「這個專案的 SOP 目錄底下有哪些文件？打開第三份」 | MinIO |
| 關係圖 | 從一個點出發，沿著關係走 | 「機台 A 用到哪些零件？這些零件還出現在哪些機台？」 | PostgreSQL（一般的表加遞迴查詢） |

四種型別只落在三個服務上（Milvus、PostgreSQL、MinIO），不引入第四個服務；關係圖放在 PostgreSQL 而不另起圖資料庫，代價是多跳查詢的效能較差，以遍歷深度上限控制。

**一份成品是若干部件的組合，每個部件屬於其中一種型別**（D178，已確認）。需求方的原話：「所有 artifacts 都是這四種的組合，例如 graphrag 就會有 graph+table+embedding index」。同一種型別可以有多個部件，各有名稱；平台不預先定義「GraphRAG」「一般 RAG」這類樣板，pipeline 提供者直接宣告部件清單。只有一個檢索索引部件的成品（例如現有的 `<project>/chunks`）也是成品，只是部件只有一個。

每個部件**裝什麼內容由 pipeline 提供者自己的 Compose 決定**（哪些表、哪些欄、什麼目錄、什麼節點和關係）。平台只提供容器、每筆必備的欄位、部件間引用的檢查。

#### 貫穿全文的例子：平台實跑的 GraphRAG 成品

資料管理 project `graphrag-demo` 發佈成品 `graphrag-demo/graphrag`，五個部件。樣本是合成的，跑法見 [graphrag-end-to-end.md](../interfaces/graphrag-end-to-end.md)：

| 部件 | 型別 | 由哪個 Compose 產生 | 內容 |
|---|---|---|---|
| `entities` | 關係圖 | `core.compose.graphrag`（`plugins/compose_graphrag/`） | 實體（機台、批號、警報、配方等）與文件的點；邊 `co_occurs`（同一行或表格的同一列出現）、`mentioned_in`（實體 → 文件） |
| `attributes` | 表格 | `core.compose.graphrag` | 頁裡的表格列。表頭相同的表併成一張 `tbl_<表頭的雜湊>` |
| `passages` | 檢索索引 | `core.compose.chunks`（平台內建的切塊） | 原文，一頁一段 |
| `communities` | 檢索索引 | `core.compose.graphrag`（標籤 `communities`） | 每頁一群：提到兩個以上實體的頁拼一段摘要 |
| `sources` | 檔案目錄 | `core.compose.graphrag` | 每份來源文件一個 Markdown 檔 |

```mermaid
flowchart LR
  A["成品 graphrag-demo/graphrag<br>一個名稱、一組版本、一個 grant"]
  A --- E["entities<br>關係圖"]
  A --- T["attributes<br>表格"]
  A --- P["passages<br>檢索索引"]
  A --- C["communities<br>檢索索引"]
  A --- S["sources<br>檔案目錄"]
  C -. 引用 .-> E
  E -. 引用 .-> T
  E -. 引用 .-> S
```

文字版：成品底下五個部件。`communities` 的摘要引用 `entities` 的點。點再引用 `attributes` 的列與 `sources` 的檔案。`passages` 由內建切塊產生，不帶引用（Q20）。兩個檢索索引示範「同型別多個部件」。部件來自兩個不同的 Compose（Q15，提案；最小版本已允許）。

取用方（例如另一個團隊的 agent）有這份成品的 grant 時五個部件都讀得到，沒有時一個都讀不到。（grant 還沒有接上 MCP，見第 6 節。）

### 1.2 如果讓每個 pipeline 提供者的 pipeline 自己連線操作

最直覺的做法是給每個 pipeline 提供者三個儲存的帳號，讓他的 pipeline 自己建表、寫資料、管版本，取用方也直接連進去讀。這樣做會發生以下事情：

| 問題 | 會發生什麼 |
|---|---|
| 憑證外流 | pipeline 提供者的 plugin 是他自己架的服務、跑在平台之外。給它寫入帳號，就等於平台的資料庫帳號散在各團隊的主機上；任一個服務被攻破或寫錯，影響的是共用的儲存。現在的設計刻意讓服務「不拿憑證、不回呼平台」，自己連線會推翻這一點。 |
| 各寫各的格式 | 每個團隊自訂表結構、命名、版本做法。取用方要為每份成品寫不同的讀法；平台也無法對「所有成品」提供同一組操作與同一種回傳形狀。 |
| 撤回與版本無法統一 | 文件被撤回時，要能找出每一個部件、每一個版本裡由它產生的資料。如果資料沒有平台填的出處欄位，就沒有辦法找；如果版本由各團隊自己管，「取用方鎖定舊版時撤回也要生效」就做不到。Milvus 的刪除還要等背景整理才真的清掉。 |
| 取用無法記錄、權限無法統一 | 取用方直接連儲存，就沒有地方檢查 grant、沒有地方記每次取用；權限得在三個服務各做一份，而且表達不了「同一份成品裡部分內容已撤回」。現在同一個資料庫帳號就讀得到所有 project 的 schema，直接連等於沒有隔離。 |
| 部件之間對不起來 | 一份 GraphRAG 的圖、表、段落各寫各的，沒有人保證段落指到的節點真的存在、三者是同一時點的內容。 |
| 混放與誤刪 | 每個團隊自己命名，無法保證不同資料管理 project 的資料不放在一起，也無法防止一個團隊刪到另一個團隊的資料。 |

### 1.3 所以這套系統負責什麼、不負責什麼

**負責：**

- 定義四種型別的容器、每筆資料的必備欄位、命名與隔離規則。
- 接收 Compose 交來的資料，依成品的部件宣告分到各部件，驗證後寫進三個儲存；pipeline 提供者不碰儲存。
- 部件間引用的檢查：發佈時被引用的鍵必須存在，否則整次不上架。
- 管理版本：每次發佈一個不可變的內容版本（包含全部部件）、從它做出的加工版本（D235）、`current` 與 `released` 兩個指標、舊版保留與清除、全部部件同一快照。
- 撤回：查詢時依出處排除；安全性撤回時實際刪除。
- 對取用方提供固定的取用操作，每次檢查 grant、每次記取用紀錄。

**不負責：**

- 成品裡放什麼內容、內容在語意上是否正確或彼此一致（pipeline 提供者負責；平台只保證全部部件取材自同一快照、被引用的鍵存在）。
- 取用方拿到資料之後怎麼用、怎麼保存、給誰看（交給取用方，例如另一個團隊的 agent 系統）。
- 生成答案（只回傳帶出處的資料）。
- 檢索的排序品質（需求方規定檢索暫不做）。
- 機密等級（需求方 2026-12-09 決定不處理）。

---

## 2. 全貌

```mermaid
flowchart LR
  subgraph DO[pipeline 提供者那一側]
    C[Compose plugin<br>自架服務或內建<br>一份成品可來自多個]
  end
  subgraph AMS[Artifact 資料管理系統]
    direction TB
    IN[交付介面<br>部件宣告、驗證、<br>補必備欄位、引用檢查、<br>同一快照發佈]
    CORE[版本與撤回管理<br>current 與 released 指標、快照、<br>部件版本、出處、清除]
    OUT[取用介面<br>依部件的固定操作、<br>grant 檢查、撤回過濾]
    LOG[(取用紀錄<br>PostgreSQL access_log)]
    IN --> CORE --> OUT
    OUT --> LOG
  end
  subgraph ST[三個儲存，每個部件版本一個位置]
    M[(Milvus<br>檢索索引部件)]
    P[(PostgreSQL<br>表格、關係圖部件)]
    O[(MinIO<br>檔案目錄部件)]
  end
  C -- 回傳紀錄<br>不連任何儲存 --> IN
  IN -- 寫入 --> M & P & O
  OUT -- 只讀 --> M & P & O
  U1[其他團隊的應用] -- 取用 --> OUT
  U2[另一個團隊的 agent 系統] -- 取用 --> OUT
  CP[Control plane<br>成員、grant、catalog、<br>成品與部件宣告] -. 每次即時查 .-> OUT
```

文字版：pipeline 提供者的 Compose →（交付介面）→ 本系統 → 三個儲存（每個部件版本一個位置）；取用方 →（取用介面，指定成品與部件）→ 本系統 → 三個儲存（只讀）；每次取用 → 取用紀錄。

系統架構總覽（實線＝已實作；綠色虛線＝已確認、未實作；紫色虛線＝提案、待確認；粗紅虛線＝儲存帳號的界線）：

![成品管理系統：系統架構總覽](../architecture/diagrams/artifact/artifact-1-overview.png)

元件（交付端、取用端、兩端共用；每個元件附程式位置或出處）：

![成品管理系統：元件](../architecture/diagrams/artifact/artifact-2-components.png)

### 這套系統的圖

原始檔 `../architecture/artifact-system.drawio`，由 `../architecture/gen_behavior/artifact_system.py` 產生。

| 圖 | 內容 |
|---|---|
| [artifact-1-overview.png](../architecture/diagrams/artifact/artifact-1-overview.png) | 系統架構總覽：在平台中的位置、兩個介面、三個儲存、取用紀錄、依賴的控制資料庫與模型閘道、儲存帳號的界線 |
| [artifact-2-components.png](../architecture/diagrams/artifact/artifact-2-components.png) | 元件與彼此的呼叫 |
| [artifact-3-dataflow.png](../architecture/diagrams/artifact/artifact-3-dataflow.png) | 資料流與信任邊界，跨界流的檢查點 |
| [artifact-4-interfaces.png](../architecture/diagrams/artifact/artifact-4-interfaces.png) | 交付介面與取用介面的操作一覽 |
| [artifact-5-publish-failure.png](../architecture/diagrams/artifact/artifact-5-publish-failure.png) | 發佈在哪一步失敗、留下什麼（4.6 的圖） |
| [sequence-4-publish-current.png](../architecture/diagrams/behavior/sequence-4-publish-current.png)、[sequence-5-publish-formats.png](../architecture/diagrams/behavior/sequence-5-publish-formats.png) | 發佈的順序：現行、同一快照逐部件發佈 |
| [sequence-1-query.png](../architecture/diagrams/behavior/sequence-1-query.png) | 一次取用與把關順序 |
| [state-4-artifact-version.png](../architecture/diagrams/behavior/state-4-artifact-version.png) | 成品版本的狀態 |
| [swimlane-4-withdraw.png](../architecture/diagrams/behavior/swimlane-4-withdraw.png) | 撤回一份來源文件 |
| [er-3-control-plane.png](../data-model/er/er-3-control-plane.png)、[er-4-artifact-formats.png](../data-model/er/er-4-artifact-formats.png)、[er-c-10-publish.png](../data-model/er/er-c-10-publish.png)、[er-c-04-access-layer.png](../data-model/er/er-c-04-access-layer.png)、[er-c-05-access-log.png](../data-model/er/er-c-05-access-log.png) | 版本表與部件表、四種型別的容器、發佈與取用讀寫的資料、取用紀錄 |
| [../architecture/explorer.html](../architecture/explorer.html)（「成品 CRUD」） | 第 10 節的互動版 |

### 2.1 在現有架構中對應哪些元件

| 本文的部分 | 現有架構中的位置 | 現況 |
|---|---|---|
| 交付介面與版本管理 | 「發佈」：`artifact.py`，在架構圖中畫在 Pipeline 服務內（`artifact.publish`） | `<project>/chunks` 走 `artifact.publish`。由部件組成的成品走最小版本 `artifact.publish_parts`，再由 `artifact.build` 做加工版本 |
| 取用介面 | Access layer（`access.py`），架構圖中的獨立容器，「唯一的 PEP、取用方的唯一入口」 | `access.query` 只有檢索與追溯。由部件組成的成品經 MCP server 查，沒有權限把關（D179） |
| 取用紀錄 | 與 access layer 並列的容器（暫名「Access 紀錄」），PostgreSQL 的 `access_log` schema | 已確認、未實作（D174、D175 (1)–(5)），現在寫 `control.audit`；誰能讀、保留多久（D175 (6)）待確認 |
| 三個儲存中已發佈的部分 | 架構圖的「Serving store」 | 三個儲存都有內容（三份實跑的成品） |

### 2.2 要不要合稱為一個有名字的子系統（待討論）

建議、理由與另一個選項已逐字搬到 `design-notes.html` 第 12 節「[成品管理系統的待決題](../../design-notes.html#s12-artifact)」（原 2.2）。

---

## 3. 交付介面（寫入側）

### 3.1 一句話

pipeline 提供者先宣告成品有哪些部件；Compose **回傳**資料，不**寫入**資料。平台收到後驗證、補上必備欄位、存進該 project 的工作區；發佈時再由平台把資料依部件分好、檢查部件間的引用，寫進三個儲存。

### 3.2 pipeline 提供者為什麼不需要、也不能自己連線

這不是另開一個新的上傳 API，而是沿用既有的 plugin 契約：

- 服務型 plugin 只有兩個端點：`GET /manifest`（自報是什麼 plugin、輸出哪些類型）與 `POST /run`。平台把該次要處理的輸入整包放在請求裡送過去，服務把結果放在回應裡交回來。服務**拿不到**任何儲存的帳號，也**不需要**連回平台。
- 平台收到回應後，用和內建 plugin 完全相同的路徑處理：配發 id、算出處、驗證格式、提交到該 project 的工作區。
- 發佈時，由平台自己的程式（持有三個儲存的寫入權限）讀工作區、寫進三個儲存。

所以「不能自己連線」是由網路與憑證的分配保證的：服務手上沒有任何能寫平台儲存的東西。部件、引用都只是紀錄內容裡的鍵，plugin 協定本身不變。

要老實說明的一個例外：**內建** plugin（平台團隊寫的）在平台行程內執行，與儲存憑證同一個行程；它們不直接連儲存，是靠平台團隊的程式審核維持，不是環境強制（隔離行程已拿掉）。

### 3.3 四種型別的部件各交什麼

每一筆交出去的資料是一個「紀錄」，類型是平台規定的五種之一。平台規定的只有少數欄位，其餘全由 pipeline 提供者決定。

| 部件型別 | 紀錄類型 | 平台規定的欄位 | pipeline 提供者自訂 |
|---|---|---|---|
| 檢索索引 | `core/chunk@0` | `text`（必填） | 其他任何鍵，原樣附在結果上 |
| 表格 | `core/row@0` | `table`（表名）、`values`（一列的欄與值） | 表名、欄名、值 |
| 檔案目錄 | `core/file@0` | `path`（相對路徑）、`media_type`；`text`（文字內容）或 `asset`（已存在的二進位檔）二擇一 | 路徑結構與內容 |
| 關係圖 | `core/graph.node@0` | `key`、`kind`（必填）、`props`（選填） | 節點種類、屬性、key 的命名 |
|  | `core/graph.edge@0` | `from`、`to`（節點的 key）、`kind`、`props` | 關係種類、屬性 |

每筆紀錄都要附「依據」（support）：它是根據哪些上游紀錄產生的。沒有依據的紀錄不提交。這是後面撤回能運作的基礎。

**新模型多出的三個鍵**（提案，待需求方確認；平台保留，放在 payload 最上層）：

| 鍵 | 用途 | 誰可以帶 |
|---|---|---|
| `part` | 標籤：當同一個 Compose 要餵兩個同型別的部件時，用它分開（Q6） | 四種紀錄都可以；不帶時落到「沒有標籤」的那個部件 |
| `key` | 讓別的部件能指到這一筆（Q8）。關係圖沿用節點的 `key`；檔案以 `path` 為鍵；表格與檢索索引新增選填的 `key` | `core/row@0`、`core/chunk@0` |
| `refs` | 引用：`[{"part": <部件名>, "key": <鍵>}…]`，指向同一份成品中某個部件的鍵（Q8） | 四種紀錄都可以（圖的邊除外，邊本身就是部件內的引用） |

為什麼用 pipeline 提供者給的 `key` 而不用平台配發的 id：id 要等提交時才產生，plugin 在同一次回傳中拿不到（與「邊用 `key` 指向節點」的理由相同）。為什麼 `refs` 要放在平台保留的位置：發佈時要檢查、撤回後要過濾，平台必須知道引用在哪裡；寫在 `props` 或 `values` 裡的字串平台不解讀。

**紀錄怎麼對到部件**（提案，Q6）：一個部件取「宣告的那個 Compose 現行、`active`、屬於該型別的紀錄」——檢索索引取 `core/chunk@0`、表格取 `core/row@0`、檔案目錄取 `core/file@0`、關係圖取節點與邊。部件宣告了 `label` 時只取 `part` 等於該標籤的紀錄；沒有 `label` 時只取不帶 `part` 的紀錄。同一份成品內兩個部件的（Compose、型別、標籤）不得相同。所以內建的切塊 plugin 不必改，它的輸出不帶 `part`，照舊落到唯一對應的部件。

#### 範例（平台實跑的 GraphRAG，五個部件各一筆）

以下取自 `core.compose.graphrag` 與內建切塊的輸出。鍵與值照實跑的結果，`support` 只寫示意。

`entities`（關係圖），一個點與一條邊。點引用 `attributes` 的列與 `sources` 的檔案：

```json
{"type": "core/graph.node@0",
 "payload": {"key": "lot:LT-24107", "kind": "lot", "props": {"code": "LT-24107"},
             "refs": [{"part": "attributes", "key": "v_9b1e74877dde/p1/r1"}, {"part": "sources", "key": "v_9b1e74877dde.md"}]},
 "support": [{"id": "<上游頁單元的 id>"}]}
{"type": "core/graph.edge@0", "payload": {"from": "lot:LT-24107", "to": "tool:EX-07", "kind": "co_occurs", "props": {}}, "support": [{"id": "…"}]}
```

`attributes`（表格），一列，帶鍵 `v_9b1e74877dde/p1/r1` 讓點指得到：

```json
{"type": "core/row@0",
 "payload": {"table": "tbl_4ee148b6", "key": "v_9b1e74877dde/p1/r1",
             "values": {"source": "v_9b1e74877dde", "page": 1, "lot": "LT-24107", "recipe": "PLY-ET-03", "tool_ch": "EX-07 / B"}},
 "support": [{"id": "<上游頁單元的 id>"}]}
```

`communities`（檢索索引），一段群組摘要。同一個 Compose 不只產生這一種內容，所以帶 `part` 標籤指明要進 `communities`：

```json
{"type": "core/chunk@0",
 "payload": {"part": "communities", "key": "community:v_9b1e74877dde/p1", "text": "…涉及：lot LT-24107、tool EX-07……",
             "refs": [{"part": "entities", "key": "lot:LT-24107"}, {"part": "entities", "key": "tool:EX-07"}]},
 "support": [{"id": "…"}]}
```

`passages`（檢索索引），內建切塊 plugin 的一段原文，不帶 `part`。

`sources`（檔案目錄），每份來源文件一個 Markdown 檔：

```json
{"type": "core/file@0",
 "payload": {"path": "v_9b1e74877dde.md", "media_type": "text/markdown",
             "text": "# EX-07 CH-B Pressure OOC — RCA & CA Summary\n\n## 第 1 頁\n\n…"},
 "support": [{"id": "<上游頁單元的 id>"}]}
```

（內建切塊 plugin 目前不會產生 `refs`。要讓 `passages` 指到點，需要 pipeline 提供者的 Compose 自己產生段落，或之後讓內建 plugin 支援。）

### 3.4 平台補上的必備欄位

每一筆寫進儲存的資料都帶下列欄位，**全由平台填，plugin 無法設定**：

| 欄位 | 內容 | 用途 |
|---|---|---|
| `rid` | 產生這筆資料的紀錄 id | 回傳時的 `item_id`；追溯的起點 |
| `review` | 發佈時的審核狀態（審核未實作前一律 `auto-passed`） | 取用時可只看人工審核過的 |
| `state` | `active` 或 `stale`（來源已被新版取代） | 回傳時標示 |
| `locators` | 回指原始文件的位置（哪份文件、哪一頁、哪個區域） | 讓使用者核對原文 |
| `lineage` | 上游紀錄（id、類型、版本）與來源位置 | 追溯 |
| `lineage_ids` | 這筆資料沿依據一路往上碰到的所有紀錄 id 與來源文件版本 id | 撤回時一個條件就能排除 |
| `retained` | 選填：內容有一部分來自畫面上看不到的地方（例如備忘稿） | 回傳時標示 |

（原設計還有 `classification`，依 2026-12-09 的決定拿掉，見第 9 節。）

另外隨資料保存、但由 pipeline 提供者給值的：`key` 與 `refs`（提案，3.3）。表格與關係圖部件放在 `items` 表的兩個新欄，檔案目錄部件放在 `index.json` 的每一項，檢索索引部件的 `key` 是 Milvus 的一個純量欄、`refs` 放在 `meta`。

### 3.5 發佈前檢查什麼、不合格會怎樣

檢查分兩個時點：

**提交時（逐筆）**：不合格的那一筆不提交，記一個錯誤，其他照常。

- 共通：payload 最上層不能有位置相關的鍵（位置由平台從依據算出）。
- 表格：表名、欄名只能是小寫英文、數字、底線（開頭為字母，最長 48 字元）；表名不能叫 `items`，欄名不能叫 `rid`（平台保留）。
- 檔案目錄：路徑不能以 `/` 開頭、不能有空段、`.`、`..`，總長不超過 512；`index.json` 保留給平台；`asset` 必須是該 project 已存在的檔案。
- 關係圖：節點要有 `key` 與 `kind`。
- `part`、`refs`、`key` 的形狀（提案）：`refs` 每項要有 `part` 與 `key`。

**發佈時（跨筆）**：不合格就**整次發佈被拒**，列出違反的地方，`current` 都不動。

- 表格：同一表同一欄的值型別要一致（例如不能有些是數字、有些是字串）。平台由值推出欄型別，不靜默轉型。
- 檔案目錄：同一版本內路徑不能重複。
- 關係圖：每條邊的兩端都要有同 key 的節點。
- **部件間引用**（已確認要檢查，D178）：每個引用指到的部件要在這份成品的宣告中，而且該部件這次要發佈的紀錄中至少有一筆是這個鍵（鍵可以重複，例如兩份文件都提到同一台機台）。在 GraphRAG 的例子裡，`communities` 指到的 `lot:LT-24107` 必須在 `entities` 中，`lot:LT-24107` 指到的 `v_9b1e74877dde/p1/r1` 必須在 `attributes` 中。任一不存在，整次發佈被拒（最小版本已實作這項檢查）。不能跨成品引用（提案，Q10）。
- 引用檢查在**寫入儲存之前**、只看工作區的紀錄；不合格時不建任何位置。

另外：有待處理的單位（pipeline 還沒跑完）時拒絕發佈；寫完後重算快照，與開始時不同（期間有新資料提交）就整次作廢。

### 3.6 宣告成品

pipeline 提供者要先宣告成品：名稱（`<project>/<自訂>`）與**部件清單**；每個部件有名稱、型別、由哪個 Compose plugin 產生，選填一個標籤。GraphRAG 的部件清單。宣告表（`artifact.define`）是提案。最小版本在發佈時直接傳部件清單：

```python
artifact.publish_parts("graphrag-demo", "graphrag-demo/graphrag", parts=[
    {"name": "entities",    "type": "graph",     "composer": "core.compose.graphrag"},
    {"name": "attributes",  "type": "rdb",       "composer": "core.compose.graphrag"},
    {"name": "passages",    "type": "retrieval", "composer": "core.compose.chunks"},
    {"name": "communities", "type": "retrieval", "composer": "core.compose.graphrag", "label": "communities"},
    {"name": "sources",     "type": "files",     "composer": "core.compose.graphrag"},
])
```

| 規則 | 狀態 |
|---|---|
| 一份成品可以有多個同型別的部件，各有名稱 | 已確認；最小版本已實作（`publish_parts`） |
| 不做樣板：平台不認識「graphrag」這個名稱，取用方以 `describe` 得知有哪些部件 | 已確認 |
| 部件名 `^[a-z][a-z0-9_]{0,23}$`，在成品內唯一 | 提案（Q17） |
| 一份成品的部件可以來自不同 Compose | 提案（Q15） |
| 新增、移除、改名部件自下次發佈生效；每個版本記自己的部件清單（鎖定舊版的人照樣看到舊清單） | 提案（Q13） |
| 沒有資料的部件也可以發佈，`describe` 回 0 | 提案（Q16） |
| 同一批紀錄可以被兩份成品各自的部件選到（例如公開版只含 `passages`，完整版含五個部件） | 提案（Q7） |
| 既有的 `<project>/chunks` 視為已宣告、只有一個檢索索引部件 `chunks`（內建切塊 plugin 產生）的成品，既有版本不重寫 | 提案（Q18） |

---

## 4. 系統內部的資料管理

### 4.1 版本、`current` 與 `released`

- 每次發佈產生成品的一個新**內容版本**，**包含全部部件**，內容不可變（唯一例外是安全性撤回，見 4.5）。
- 每份成品有兩個指標。`current` 指向最新發佈的內容版本，發佈時移動。`released` 指向取用方讀的加工版本，只有 `artifact.release` 移動它，每次移動都記一筆（D236）。
- `artifact.build` 從一個內容版本做出**加工版本**，寫法是 `<內容版本>-b<N>`（D235）。加工版本有各部件的存放位置與語意向量，完成後不再修改。換 embedding model 時做新的加工版本，不用重新發佈。
- 取用方預設「跟隨」`released`。需要可重現時用 `名稱@<內容版本>-b<N>` 鎖定某一個加工版本，只能鎖定 release 過的版本。回應裡的版本就是這個完整的寫法。退回舊版就是 release 舊的版本。部件不各自有版本，也不能只鎖其中一個部件。
- 版本記下：取材的快照、這個版本有哪些部件，以及每個部件的型別、存放位置、產生它的 Compose plugin 與版本、當時的設定。「每個部件一組 Compose 與設定」是提案（Q15，修正 D83 的版本身分）；`<project>/chunks` 只記一個位置與 embedding model。`publish_parts` 逐部件記型別、composer 名稱與標籤，不記 composer 的版本與設定。`build` 逐部件記位置與 embedding model。

### 4.2 同一份快照

**一份成品內**：全部部件從同一個快照取材、一起換版。這是 D178 選擇「成品是部件的組合」的直接理由之一，同時看 `entities` 與 `attributes` 的取用方不會看到一邊新、一邊舊的內容；引用檢查的對象也因此一致。

**同一個 project 的多份成品之間**：原設計（D165）是一次發佈把同一 project 宣告的全部成品一起發佈、同一快照、所有 `current` 在同一個資料庫交易內一起移動。D178 之後是否保留，**待需求方確認（Q5）**。規劃者建議保留：兩份成品共用同一批紀錄（例如公開版與完整版）時才不會不同步；代價是任一份成品的任一個部件寫入失敗或引用檢查不過，整個 project 這次都不換版。

平台能保證的只到「取材自同一快照」與「被引用的鍵存在」：內容是 pipeline 提供者定的，平台不解讀，所以兩個部件在語意上是否矛盾（例如圖上的屬性與段落的文字不一致）由 pipeline 提供者負責。

### 4.3 三個儲存各放什麼、怎麼命名

**每個部件版本一個位置**（提案，Q17），位置內部的切法沿用原設計：

| | Milvus | PostgreSQL | MinIO |
|---|---|---|---|
| 一個 project | collection 名稱前綴 `dp_<key>_` | 工作區 schema `dp_<key>`（既有） | bucket `dp-<key>`（既有） |
| 一個部件版本 | 檢索索引部件：collection `dp_<key>_<h>`：文字、關鍵字索引、選填的語意向量、必備欄位、`key`、`refs` | 表格部件：schema `dp_<key>_<h>`，資料表 `t_<表名>` 加 `items`；關係圖部件：schema `dp_<key>_<h>`，`nodes`、`edges` 加 `items`。`items` 放必備欄位、`key`、`refs` | 檔案目錄部件：前綴 `artifacts/<h>/`：各檔案與一份 `index.json`（列出每個檔案與它的必備欄位、`refs`） |

每個資料管理 project 有一個 key（名稱的雜湊前 12 碼），所有位置都以它開頭，不同 project 的資料不共用位置。`<h>` 在提案中是「成品名稱@版本/部件名」的雜湊前 10 碼，`<project>/chunks` 是「成品名稱@版本」。`artifact.build` 改用步驟的鍵（成品名稱、部件、內容、程式版本、embedding model 的雜湊）的前 10 碼，所以內容沒變的部件跨版本共用同一個位置（D235）。GraphRAG 的一個版本因此有五個位置：`entities` 與 `attributes` 各一個 PostgreSQL schema，`passages` 與 `communities` 各一個 Milvus collection，`sources` 一個 MinIO 前綴。兩個檢索索引可以用不同的 embedding model（提案；最小版本全部用同一個 model）。

為什麼不讓一個版本共用一個 schema、表名加部件前綴：PostgreSQL 的名稱上限 63 bytes，部件名加表名會超過；`items` 也要多一個部件欄，撤回過濾與 `describe` 都要多帶條件。

Control plane 記下每個部件版本的完整位置（`artifact_part_versions` 記每個內容版本有哪些部件，`artifact_build_parts` 記每個加工版本的部件位置，最小版本已實作。`artifact_parts` 記現行的部件宣告，是提案；表的欄位見 [`../data-model/data-model.md`](../data-model/data-model.md) 第 12 節）；取用介面只經這個紀錄找資料，不自己拼名稱。

### 4.4 舊版保留與清除

- 清除某個舊版：刪掉它**全部部件**在三個儲存的位置，記下清除時間。之後查這個版本回「已清除」，與「不存在」區分。
- 不能清除 `current`。不能只清一個部件。
- 保留多久、清除前通知鎖定的人：**先不做**，因為平台目前不知道誰鎖定了哪個版本。（取用紀錄記了每次解析到的版本，日後可以用來回答「最近誰還在用這一版」，見第 7 節。）

### 4.5 撤回如何生效

撤回有兩種：

1. **一般撤回**：查詢時排除。平台取該 project 已撤回的紀錄 id（隱藏集合），在儲存的查詢裡排除 `lineage_ids` 與它有交集的資料：PostgreSQL 用陣列交集條件、Milvus 用過濾式、MinIO 讀 `index.json` 後在程式中排除。**不改寫任何已發佈的版本**，所以立即生效，而且對鎖定的舊版同樣生效。每個部件各自套用，條件相同。
2. **安全性撤回**：除了查詢時排除，還要從每個未清除的版本的**每個部件**實際刪掉受影響的資料（Milvus 依條件刪、PostgreSQL 刪列、MinIO 刪物件並改寫 `index.json`）。這是「版本不可變」唯一的例外。Milvus 的刪除要等背景整理才真的從磁碟清除，時間未量測。

**引用的處理**（提案，Q9）：被引用的目標全部看不到（撤回或抹除）時，取用時從回傳的 `refs` 中拿掉，不透露被撤回的鍵；不改寫引用方。與關係圖的邊相同：一條邊只在另一端看得到時才回傳。發佈時的引用檢查只看「這次要發佈的紀錄中鍵存在」，發佈之後的撤回不會讓已上架的版本失效。

為什麼依出處而不是依「輸入」傳播：見第 8 節第 1 點。

已知限制：檔案的內容裡如果提到被撤回檔案的名稱，平台無法得知；撤回到不了已經交給取用方的副本。

### 4.6 發佈中途失敗

設計中的步驟是：檢查沒有待處理單位 → 算快照 → 依部件宣告分好紀錄、做跨筆檢查與引用檢查（不合格就停，不建任何位置）→ 逐部件寫三個儲存 → 再算快照、不同就刪掉這次建的全部位置 → 在一個資料庫交易內記版本、部件版本並移動 `current`。

**目前的缺口，照實寫：**

- 跨三個儲存的寫入**不是原子操作**。只有最後一步（記版本、移動 `current`）在一個交易內。一份成品的部件越多，一次要建的位置越多。
- 如果在寫入途中行程當掉（不是「快照變了」這種程式能處理的情況），已經建好的 collection、schema、MinIO 物件會留下來，而且**沒有任何紀錄指向它們**，之後也不會被清掉。設計沒有「寫入中」的登記與事後清理。
- 現行程式也有同樣的問題：`artifact.publish` 先建 Milvus collection、再寫 PostgreSQL；後者失敗時 collection 留下。由部件組成的成品沒有這個問題：`artifact.build` 先登記位置再寫，寫完才記完成。行程當掉時，下一次 `build` 清掉沒有寫完的位置再重寫，`artifact.drop` 也會清掉它。版本號取自計數器，不重複使用，兩次發佈同時進行不會撞號。
- 不會造成的後果：取用方不會讀到寫一半的版本，因為沒有完成的加工版本讀不到，也不能 release。

建議的最小補法（待討論）：寫入前先在 control plane 登記「寫入中」的位置，失敗或作廢時依登記清除，另有一個定期清理孤兒位置的工作。

---

## 5. 取用介面（讀取側）

### 5.1 固定操作

取用方不能送任意 SQL 或圖查詢語言，只能用下列操作。每個操作一次對一份成品的**一個部件**（檢索可以一次查多個檢索索引部件）。操作的形狀是提案（D168–D172）；請求加 `part`、新增 `follow` 是 D178 的修訂草案。

| 操作 | 用途 | 適用的部件型別 |
|---|---|---|
| `discover` | 查目錄：有哪些成品、各有哪些部件（名稱與型別，提案 Q12）、屬於哪個 project、我有沒有 grant。不回傳內容的形狀 | 不指定部件 |
| `describe` | 這份成品裡面有什麼：不指定部件時回部件清單與各部件的形狀；指定時只回該部件。表格的表與欄、關係圖的節點與關係種類、檔案數、段落數與自訂鍵。要有 grant，只算看得到的資料 | 全部 |
| `search` | 用一句話檢索最相關的幾段（現有的操作） | 檢索索引 |
| `select` | 對一張表篩選、分組、聚合（count、sum、avg、min、max）、排序；不支援 join | 表格 |
| `list` | 列出一層目錄 | 檔案目錄 |
| `read` | 讀一個檔案，大檔可分段讀 | 檔案目錄 |
| `match` | 依種類與屬性找節點 | 關係圖 |
| `traverse` | 從一個節點沿關係走，深度 1–5 | 關係圖 |
| `follow` | 沿一筆資料的 `refs` 走到另一個部件，或直接以鍵查某個部件（提案，Q11） | 全部 |
| `trace` | 由一筆回傳的資料追回上游紀錄與原文位置；找遍呼叫者有 grant 的成品的全部部件 | 全部 |

**怎麼指定部件**（提案）：

- `search`：`part` 可省略，省略時查該成品全部的檢索索引部件；不指定成品時查有 grant 的成品中全部的檢索索引部件。
- 其他操作：成品只有一個該型別的部件時可省略 `part`，否則必填；操作與部件的型別不符回「請求不合法」。
- `follow` 的兩種寫法：

  ```jsonc
  {"op": "follow", "part": "communities", "item_id": "<一筆的 rid>", "to": "entities"}  // 沿該筆的 refs
  {"op": "follow", "part": "entities", "key": "tool:T-01"}                              // 直接以鍵查
  ```

  為什麼要新增：既有查法拼不出「依鍵查」——檢索索引沒有依鍵查的操作，`select` 的條件只能用表的欄，`match` 只比對種類與屬性。

GraphRAG 的典型取用順序：`search`（`communities`）→ `follow`（到 `entities`）→ `traverse`（`entities`）→ `select`（`attributes`）。每一步都走完整的把關、各記一筆取用紀錄。

所有操作回傳同一個形狀：`{status, items: [...]}`，每筆項目帶 `item_id`、成品名稱與版本、**部件名**（提案）、內容、來源 project、審核狀態、`state`、原文位置；有引用時帶過濾後的 `refs`。聚合結果、目錄、`describe` 不是單一筆資料，以「合成項目」回傳，另帶 `based_on`（參與的資料 id，最多 1000 個）供追溯。

現況：`access.query` 只有 `search` 與 `trace`，只查 `<project>/chunks`。由部件組成的成品經 MCP server 可用上表的全部查法（含 `follow` 與 `trace`），但沒有權限把關，見第 6 節。查法的形狀仍是提案。

### 5.2 把關順序

每個操作都走同一條路、順序固定、都在取用介面的同一個函式內執行。原設計有十步，拿掉機密等級的兩步（等級取高、依等級的規則檢查點）後剩八步：

1. **身分與 grant**：呼叫者（及被代表的人）是調取 project 的成員，且該 project 對這份成品有 grant。Grant 涵蓋全部部件，沒有「只給其中一個部件」（已確認）。否則依成品是否列在目錄上回「沒有 grant」或「不存在」（不洩漏未上目錄的成品是否存在）。每次即時查，撤銷 grant 立即生效。
2. **解析版本**：跟隨 `released`、鎖定的版本、或翻頁時記下的版本；已清除回「已清除」。
3. **驗證請求**：部件是否存在於這個版本、操作是否屬於該部件的型別、名稱與參數是否合規。放在第 1 步之後，錯誤訊息（例如「沒有這個欄」「沒有這個部件」）才不會讓沒有 grant 的人探出內容。
4. **可見集合**：在儲存的查詢裡排除已撤回、被審核標為有問題的資料；呼叫者要求只看人工審核過的時再篩。
5. **呼叫者的條件**：篩選條件、目錄、節點種類、查詢文字、要找的鍵。
6. **分組、聚合、推目錄、`describe` 的統計**：只作用在第 4、5 步留下的資料上。
7. **排序、分頁、筆數上限**；回傳前從 `refs` 拿掉看不到的目標（提案，Q9）。
8. **寫取用紀錄**：被拒、出錯、逾時也記。寫不進去時該次取用失敗。

### 5.3 上限

值寫在程式裡，不做設定：

| 項目 | 上限 |
|---|---|
| 每頁筆數 | `select`、`list`、`match` 預設 20、上限 100；`search` 上限 50、不分頁 |
| 翻頁 | 不透明的 cursor，記下第一頁解析到的版本；跟隨 `released` 的翻頁不會中途換版本。每頁都重走全部把關 |
| `traverse` | 深度 1–5，走到的節點加邊最多 200 個，超過回「已截斷」 |
| `read` | 一次最多 10 萬字元；二進位檔只回中繼資料 |
| 單一回應 | 1 MB，超過回「太大」 |
| 時限 | 單次 10 秒 |

### 5.4 取用紀錄

每次呼叫一筆，存在 PostgreSQL 另立的 `access_log` schema，只追加：

- 記：時間、呼叫者、調取 project、被代表的人、操作、請求的成品與解析到的版本、**部件名與型別**（原設計記「格式」，改為部件是提案）、**請求本身（查詢文字與條件值，原樣）**、結果狀態、回傳項目的 id（一次查多個部件時每個 id 帶部件名，提案）、筆數、回應大小、耗時。
- 不記：回傳的內容本身（記了就成為不受撤回影響的副本）、錯誤訊息文字、憑證。
- 寫不進去：該次取用失敗、不回傳。
- （原設計另記「回傳項目的機密等級分布」，依 2026-12-09 的決定拿掉。）

為什麼 id 要帶部件：同一筆紀錄可以出現在兩個部件（提案 Q7，例如公開版與完整版共用段落），只記 id 分不出來源。

尚未決定：誰能讀、保留多久（第 7 節）。

---

## 6. 現況：已實作／已確認未實作／待確認

| 部分 | 狀態 | 說明 |
|---|---|---|
| 檢索索引的發佈（Milvus，每版本一個 collection，關鍵字加選填的語意向量，出處隨版本保存） | **已實作** | `artifact.publish`，只接受 `<project>/chunks` |
| 由部件組成的成品的發佈 | **已實作（最小版本）** | `artifact.publish_parts`：依部件清單選紀錄、檢查部件間引用（不過時整次拒絕）、檢查型別、存內容快照。`artifact.build`：每個部件一個位置、沿用沒有改變的部件、記 `control.artifact_build_parts`（D235）。已實跑三份成品：GraphRAG（5 個部件）、OKF（4 個）、AAS（4 個）。之後另有 Naive RAG、Hybrid Search RAG、通用 OKF Compose 轉出的兩份 OKF 成品（2026-12-17），以及統一 Hybrid Search RAG Compose 轉出的兩份檢索成品（2026-12-18）。有設定 embedding 服務時，`build` 為檢索索引部件另建語意向量，model 記在加工版本的部件上（D127、D235）。部件的 composer 是 `core.platform.report` 時，平台在發佈時寫入處理報告（D231） |
| 四種型別的寫入與查法 | **已實作（型別層）** | `formats.py`：寫入、檢索、`select`、`list`、`read`、`match`、`traverse`、`describe`、撤回的 `hidden` 過濾、`erase` |
| 取用經 MCP（D179） | **已實作，沒有把關** | `kmp_platform.mcp_server`（stdio，本機示範）：`discover`、`describe`、`search`、`select`、`list`、`read`、`match`、`traverse`、`follow`、`trace`。不檢查 grant、不寫取用紀錄、不做撤回與審核過濾 |
| `current` 與 `released` 指標、跟隨與鎖定、release 的紀錄 | **已實作** | `artifact.release`、`artifact.resolve`（D236）。`released` 指向完成的加工版本。取用方只讀得到 release 過的版本。撤回 release 沒有實作 |
| `search`：成員與 grant 每次即時查、不洩漏未上目錄的成品 | **已實作** | `access.query` |
| `trace`（MCP） | 已實作，提案待需求方確認 | 在一份成品的全部部件中找。只讀已發佈的 lineage 與處理報告。沒有處理報告的成品沒有檔名（D278） |
| `access.trace`（舊格式） | **已實作（只限檢索索引）** | 只在檢索索引中找：lineage 存在與 collection 同名的 PostgreSQL schema（D194），D194 之前的 collection 讀 Milvus 的 `meta`；不排除已撤回的資料 |
| 每次取用寫紀錄、寫不進去即失敗 | **已實作（舊位置、舊欄位）** | 寫 `control.audit`，沒有請求內容、版本、筆數、耗時 |
| 成品是部件的組合：同型別可多個部件、grant 只到成品、部件間引用且發佈時檢查、不做樣板 | 已確認；部件與引用檢查有最小版本 | D178（2026-12-10）。grant 只到成品：MCP 沒有接上 grant |
| publish 之後到 release 的平台流程：人工驗證、轉成 unified OKF、embedding 管理、ontology 管理、release | 已確認。publish 與 release 分開、內容版本與加工版本兩層已實作，其餘未實作 | D215（2026-12-23）。2026-12-25 確認了校驗沿用、交接、兩層版本與 release 指標（D233–D236）。見 [platform-flow.md](platform-flow.md) |
| 一份成品的全部部件同一快照、一起換版；版本記快照 | 已確認，未實作 | D165、D178 |
| 同一 project 的多份成品同一快照、一起發佈 | **待確認** | 原 D165；D178 之後是否保留（Q5） |
| 部件宣告與部件版本的兩張新表、逐部件的位置與命名、版本逐部件記 Compose 與設定 | 提案，待需求方確認；部件版本表與位置命名有最小版本 | D178 草案（Q13、Q15、Q17）；宣告表 `artifact_parts` 未實作；`<project>/chunks` 的過渡（Q18） |
| 紀錄對到部件的 `part` 標籤；引用的 `refs` 與 `key` | 提案，待需求方確認；最小版本照這個規則實作 | D178 草案（Q6、Q8）；`artifact._select`、`publish_parts` |
| 表格、檔案目錄、關係圖的容器與驗證 | 已確認；型別層與最小的發佈已實作 | `formats.py`；提案的細節（D167）待確認 |
| 必備欄位 `lineage_ids` 與依出處的撤回過濾 | 已確認；型別層已實作，發佈與取用的路徑未接上 | `formats` 的 `hidden`；MCP 傳空集合；撤回本身（把紀錄標為已撤回的操作）未實作 |
| 被引用者撤回後從 `refs` 拿掉 | 提案，待需求方確認 | Q9 |
| 安全性撤回的實際刪除 | 已確認，未實作 | 提案 |
| 舊版清除 | 提案，待需求方確認 | D167 尚未經需求方確認；保留期限與通知見 4.4 |
| `describe`、`select`、`list`、`read`、`match`、`traverse`、`discover`；分頁與上限 | 經 MCP 已實作（沒有把關）；操作形狀待需求方確認 | 提案；固定操作的原則已確認。MCP 以 `limit`／`offset` 分頁，沒有 1 MB 與 10 秒的上限 |
| 請求的 `part`、`follow`、`discover` 回部件清單、回傳項目帶部件名 | 經 MCP 已實作；提案，待需求方確認 | D178 草案（Q11、Q12） |
| 取用紀錄移到 `access_log`、新增欄位 | 已確認，未實作 | D174、D175 (1)–(5)；記部件名與型別是 D178 草案；誰能讀、保留多久（D175 (6)）待確認，見 `design-notes.html` 第 12 節（原 7.9） |
| 審核狀態過濾 | 未實作 | 審核整體未實作，所有資料為 `auto-passed` |
| Grant 的簽核流程、用途、到期日、撤銷操作 | **未實作** | 現在 grant 只有（調取 project, 成品）兩欄，由平台團隊直接寫入；沒有撤銷操作 |
| 取用介面的網路形式與身分驗證 | 形式已決定為 MCP（D179）；身分驗證**未實作** | MCP server 只走 stdio、沒有網路埠；`access.query` 的呼叫者身分是字串，沒有驗證 |
| 工具定義（給 agent 用）由誰維護 | 待確認 | MCP server 已有一組工具定義（帶 `part`）。由誰維護仍待確認（D171、D179） |
| 發佈中途失敗的清理 | **缺口，未設計** | 第 4.6 節 |
| 拿掉機密等級後的契約與欄位調整 | **待確認** | 第 9 節 |
| Milvus 的「排除陣列交集」過濾能否用在混合檢索；`lineage_ids` 的長度上限；刪除後多久實際清除 | 待查證 | 提案的檢驗項目 |

---

## 7. 待決題

原本的 7.1–7.10（每題的選項、建議與理由）與 7.11 的 Q5–Q23 表，已逐字搬到 `design-notes.html` 第 12 節「[成品管理系統的待決題](../../design-notes.html#s12-artifact)」。原編號保留，本文其他地方寫「7.x」時指那裡。7.3（取用介面的網路形式）已由 D179 決定為 MCP。Q5–Q23 的完整選項見「[D178 的待確認點](../../design-notes.html#s12-d178)」。

---

## 8. 設計中不合理或不連貫的地方

原本的 18 點已逐字搬到 `design-notes.html` 第 12 節「[架構審查](../../design-notes.html#s12-review)」，原編號 1–18 保留。

---

## 9. 拿掉機密等級後，受影響的機制

原本的對照表已逐字搬到 `design-notes.html` 第 12 節「[D177 的解讀](../../design-notes.html#s12-d177)」。

---

## 10. 一份成品（多個部件）怎麼新增、讀取、更新、刪除（CRUD 對照）

互動版在 `../architecture/explorer.html#crud`（工具列「成品 CRUD」），內容與本節相同，另附每格的步驟、限制、失敗時的行為與相關工程圖。

### 10.1 共同規則（先讀這段，這不是一般資料庫的 CRUD）

CRUD 的單位是**整份成品**，不是單一部件：

- **新增（C）＝整批發佈成一個新版本，包含全部部件。** pipeline 提供者先宣告部件清單，Compose 回傳紀錄，pipeline 提供者按下發佈；平台依宣告把紀錄分到各部件、檢查部件間的引用，逐部件寫進儲存。一份成品的全部部件取同一份快照、一起換版（已確認、未實作）；同一 project 的多份成品是否也一起換版待確認（Q5）（3、4.2 節）。
- **讀取（R）＝只能用固定查法，一次對一個部件（`search` 例外：可一次查多個檢索索引部件）。** 每次即時檢查取用許可（grant，涵蓋全部部件）、排除已撤回的資料、留一筆取用紀錄；請求指定部件，或沿引用走到另一個部件（提案）（5 節）。
- **更新（U）＝沒有就地修改，也沒有只換一個部件。** 改任何一個部件的內容就是重新發佈整份成品的新版本；舊版不動，鎖定「名稱@版本」的取用方照樣讀舊版的全部部件（4.1 節）。增減部件也自下次發佈生效（提案，Q13）。
- **刪除（D）分三種，都作用在全部部件：** 撤回＝查詢時依出處過濾，不改任何版本；清除舊版＝平台移除舊版本**全部部件**的存放位置，不能清目前版、不能只清一個部件；抹除（安全性撤回）＝必須實際刪掉的內容，從每個未清除的版本的每個部件刪除（4.4、4.5 節）。
- **取用方對全部部件都只有讀，沒有新增、更新、刪除。** pipeline 提供者也不直接連儲存，只經交付介面。

狀態標示：**已實作**（現行程式）、*已確認、未實作*、〔提案〕（待需求方確認）。「型別層已實作」指 `kmp_platform/formats.py` 能對單一存放位置做該操作。「最小版本」指 `artifact.publish_parts` 與 MCP server 已接上 `formats.py`：發佈有引用檢查，查詢沒有權限把關、沒有撤回過濾。

### 10.2 對照表（依部件型別）

同一份成品裡每個部件依它的型別落在下表的某一列；一份 GraphRAG 成品同時用到前、二、四列。每格：誰做｜用哪個操作｜系統實際對儲存做了什麼｜現況。

| | 新增 C | 讀取 R | 更新 U | 刪除 D |
|---|---|---|---|---|
| **檢索索引部件**（Milvus） | pipeline 提供者的加工流程經交付介面｜發佈整份成品（`artifact.publish`；Compose 回傳 `core/chunk@0`，同一個 Compose 餵兩個檢索索引部件時以 `part` 分開〔提案〕）｜為這個部件新建一個集合 `dp_<key>_<h>`，每段一筆：文字、關鍵字索引、選填的語意向量、必備欄位、`key`、`refs`〔提案〕。必備欄位的 `lineage` 存在同名的 PostgreSQL schema（D194）｜**已實作**：`<project>/chunks`（`artifact.publish`，有語意向量）；多部件成品：最小版本（`publish_parts` 與 `build`，有語意向量）；全部部件同一快照一起換版：*已確認、未實作*；`<h>` 依部件算〔提案〕，最小版本已照做 | 取用方經取用介面｜檢索 `search`（可不指定部件，查全部檢索索引部件〔提案〕）、追溯 `trace`；看概要 `describe`、沿引用 `follow`〔提案〕｜只讀：在該部件版本的集合做關鍵字檢索，有語意向量時再合併向量檢索｜**已實作**：`<project>/chunks` 經 `access.query`（有 grant 檢查）；多部件成品：最小版本（MCP 的 `search`、`describe`、`follow`，沒有權限把關）；排除已撤回：型別層已實作（`formats.search` 收 `hidden`），MCP 沒有接上；上限 50、`part`、`follow` 的形狀〔提案〕 | pipeline 提供者經交付介面｜重新發佈整份成品｜為新版本的這個部件建一個新集合、移動目前版；舊集合不動｜**已實作**（每次發佈建新集合）；多部件成品逐部件重建：最小版本；與其他部件同一快照一起換版：*已確認、未實作* | 撤回：平台在查詢時用 Milvus 的過濾條件排除，不改集合｜清除舊版：連同其他部件刪掉該版本的集合〔提案〕｜抹除：依條件刪掉受影響的資料｜撤回、抹除：型別層已實作（`formats.search` 的 `hidden`、`erase`）；發佈與取用的路徑沒有接上（MCP 不過濾）；清除舊版：〔提案〕 |
| **表格部件**（PostgreSQL） | 同上｜發佈（Compose 回傳 `core/row@0`：表名、一列的欄與值、選填的 `key`〔提案〕）｜建這個部件的版本 schema `dp_<key>_<h>`：每張表 `t_<表名>`，欄型別由值推得；必備欄位、`key`、`refs` 放 `items` 表｜最小版本（`publish_parts`、`build` 經 `formats.write`）；名稱規則與跨筆檢查〔提案〕 | 取用方經取用介面｜篩選統計 `select`、看概要 `describe`、依鍵查 `follow`〔提案〕｜只讀：在部件版本 schema 的子查詢裡先排除已撤回，再套條件、分組、聚合｜最小版本（MCP 經 `formats.select`、`describe`，沒有權限把關）；經 `access.query` 的路徑未實作；查法細節〔提案〕（只開固定查法的原則已確認） | 同上｜重新發佈整份成品｜建新 schema、移動目前版；舊 schema 不動｜寫到新位置：最小版本（`build`）；同一快照一起換版未實作 | 撤回：查詢時以 `items` 的 `lineage_ids` 排除｜清除舊版：刪掉整個部件版本 schema〔提案〕｜抹除：刪 `items` 與資料表中受影響的列｜撤回、抹除：型別層已實作（讀取的 `hidden` 過濾、`formats.erase`）；發佈與取用的路徑沒有接上（MCP 不過濾）；清除舊版：〔提案〕 |
| **檔案目錄部件**（MinIO） | 同上｜發佈（Compose 回傳 `core/file@0`：路徑、媒體類型、文字或既有檔案）｜在 bucket `dp-<key>` 的部件版本前綴 `artifacts/<h>/` 寫各檔與一份 `index.json`（每項可帶 `refs`〔提案〕）｜最小版本（`publish_parts`、`build` 經 `formats.write`）；路徑規則與不重複檢查〔提案〕 | 取用方經取用介面｜列目錄 `list`、讀檔 `read`、看概要 `describe`、依路徑查 `follow`〔提案〕｜只讀：讀 `index.json`，在程式中排除已撤回，再列出一層或讀出一個檔｜最小版本（MCP 經 `formats.list_files`、`read_file`、`describe`，沒有權限把關）；經 `access.query` 的路徑未實作；查法細節〔提案〕（原則已確認） | 同上｜重新發佈整份成品｜寫到新前綴、移動目前版；舊前綴不動｜寫到新位置：最小版本（`build`）；同一快照一起換版未實作 | 撤回：讀 `index.json` 後在程式中排除｜清除舊版：刪掉前綴下全部物件〔提案〕｜抹除：刪物件並改寫 `index.json`｜撤回、抹除：型別層已實作（讀取的 `hidden` 過濾、`formats.erase`）；發佈與取用的路徑沒有接上（MCP 不過濾）；清除舊版：〔提案〕 |
| **關係圖部件**（PostgreSQL） | 同上｜發佈（Compose 回傳 `core/graph.node@0`、`core/graph.edge@0`）｜在部件版本 schema 寫點表 `nodes`、邊表 `edges` 與 `items`；邊用 pipeline 提供者自訂的 `key` 連到點｜最小版本（`publish_parts`、`build` 經 `formats.write`）；邊兩端的檢查〔提案〕 | 取用方經取用介面｜找點 `match`、沿關係走 `traverse`、看概要 `describe`、依節點 key 查 `follow`〔提案〕｜只讀：用遞迴查詢在點表、邊表上走，每一步只經過看得到的點與邊｜最小版本（MCP 經 `formats.match`、`traverse`、`describe`，沒有權限把關）；經 `access.query` 的路徑未實作；查法細節〔提案〕（原則已確認） | 同上｜重新發佈整份成品｜建新 schema、移動目前版；舊 schema 不動｜寫到新位置：最小版本（`build`）；同一快照一起換版未實作 | 撤回：遞迴的每一步排除｜清除舊版：刪掉整個部件版本 schema〔提案〕｜抹除：刪受影響的點與邊｜撤回、抹除：型別層已實作（讀取的 `hidden` 過濾、`formats.erase`）；發佈與取用的路徑沒有接上（MCP 不過濾）；清除舊版：〔提案〕 |

每一格都成立、但尚未設計或未定的部分：

- 誰可以觸發發佈：契約寫「資料管理 project 的明確動作」，程式不檢查呼叫者，排程能否自動發佈也未定（7.10 第 2 點）。
- 清除舊版由誰執行、舊版保留多久、清除前是否通知鎖定的人：**尚未設計**（4.4）。抹除由誰觸發：撤回操作本身還沒實作（第 8 節第 12 點），**未定**。
- 表格、檔案目錄、關係圖部件的追溯 `trace`：MCP 已實作，提案待需求方確認（D278）。撤回過濾沒有接上（7.10 第 4 點）。
- 只改幾筆、或只換一個部件的增量寫入：**沒有設計**，建議本期不做（7.2）。

### 10.3 每種型別的部件的差異

**檢索索引部件。** 存在向量搜尋引擎 Milvus，每個部件版本一個集合（collection）。新增時只檢查每段要有文字（`text`）與依據；現行每段只索引前約 6 萬位元組，內容完整保存。讀取只有檢索（`text`、`top_k`）與追溯，加上提案的依鍵查（`follow`）；`top_k` 現行預設 5，上限 50 是提案；可一次查多個檢索索引部件，但分數尺度不一定可比（第 8 節第 11 點）。同一份成品的兩個檢索索引部件可以用不同的 embedding model（提案）。Milvus 的刪除要等背景整理才真的清掉，時間未量測；撤回用的過濾條件可用在混合檢索（本機 Milvus v2.6.27 已確認，`tests/test_formats.py`）。

**表格部件。** 存在關聯式資料庫 PostgreSQL，每個部件版本一個 schema，每張表 `t_<表名>`，必備欄位在 `items` 表。新增時，表名、欄名只能是小寫英文、數字、底線，開頭為字母，最長 48 字；表不能叫 `items`、欄不能叫 `rid`；同一表同一欄的值型別要一致，否則整次發佈被拒（不靜默轉型）。要被別的部件引用的列帶 `key`（提案）。讀取只有 `select`：選欄、條件（`=`、`!=`、`<`、`<=`、`>`、`>=`、`in`、`contains`、`is_null`）、分組、聚合（`count`、`sum`、`avg`、`min`、`max`）、排序；不支援 join、子查詢、運算式；每頁預設 20、上限 100。

**檔案目錄部件。** 存在物件儲存 MinIO，每個部件版本一個前綴，一份 `index.json` 列出每個檔與它的必備欄位。新增時，路徑是相對路徑，不以 `/` 開頭，不能有空段、`.`、`..`，總長不超過 512；同一版本內路徑不能重複；`index.json` 保留給平台；引用既有檔案時該檔必須已存在於該 project，發佈時複製到版本前綴下。別的部件以 `path` 指到檔案。讀取有 `list`（一層，看不到的檔連路徑都不出現；每頁預設 20、上限 100）與 `read`（一次最多 10 萬字元，用 `offset` 續讀；二進位檔只回中繼資料）；不發預簽名網址。已知限制：檔案內容裡提到被撤回檔案的名稱，平台無法得知。

**關係圖部件。** 存在 PostgreSQL，與表格同一種版本 schema，點表 `nodes`、邊表 `edges`。新增時點要有 `key` 與 `kind`；每條邊兩端都要有同 `key` 的點；同一個 `key` 可以有多個點（例如兩份文件都提到同一台機台），各自一列、各自可撤回，平台不合併屬性。節點的 `key` 也是別的部件指過來的鍵。讀取有 `match`（依種類與屬性找點；每頁預設 20、上限 100）與 `traverse`（深度 1–5，走到的點加邊最多 200 個，超過回「已截斷」；不分頁）；沒有路徑搜尋與模式比對。

四種共通的讀取上限（提案，D172）：單一回應 1 MB，單次 10 秒。

### 10.4 部件間引用在新增、讀取、更新、刪除時的行為

| | 行為 | 狀態 |
|---|---|---|
| 新增 C | 發佈時，每個引用指到的部件要在這份成品的宣告中，且該部件這次要發佈的紀錄中至少有一筆是這個鍵；任一不合格，整次發佈被拒、列出違反的引用、不建任何位置。不能跨成品引用 | 檢查本身：最小版本已實作（`publish_parts`）；寫法（`refs`、`key`）與不跨成品：〔提案〕（Q8、Q10） |
| 讀取 R | 回傳的每筆帶 `refs`，指向看不到的目標（已撤回、已抹除）的引用先拿掉；`follow` 沿引用或依鍵查到目標部件，走完整把關、記一筆取用紀錄；同一個鍵有多筆時都回 | 〔提案〕（Q9、Q11）；`follow` 經 MCP 已實作，看不到的目標尚未過濾 |
| 更新 U | 重新發佈時整份重新檢查；刪掉一個部件或改掉某個鍵，而別的部件仍指著它，新版本就發佈不了。舊版本的引用不受影響 | 已確認（「不合格整次不上架」）、未實作 |
| 刪除 D | 撤回：不改引用方，取用時過濾。清除舊版：全部部件一起清，不會留下懸空的引用。抹除：被刪資料的引用在取用時過濾，不改寫引用方 | 撤回、抹除：*已確認、未實作*；引用的過濾：〔提案〕（Q9） |

GraphRAG 的例子：pipeline 提供者想在下一版拿掉 `attributes`，但 `entities` 的節點仍帶 `refs` 指向 `attributes` 的列，發佈會被拒，要先讓 Compose 不再產生這些引用。某份來源文件被撤回後，`attributes` 中由它產生的列看不到了；`entities` 的節點照樣回傳，只是 `refs` 中指向那些列的項目被拿掉。

依據：3.3–3.6、4.1–4.6、5.1–5.4 節；`openspec/changes/define-artifact-formats/design.md` 第 2、4、5、8、9、11 節；`access-four-formats/design.md` 第 2、5、7 節；`record-access-usage/design.md`；A1 第 6、7 節；`design-notes.html` D178；`design-notes.html` 第 12 節「D178 的待確認點」；`artifact.py`（`publish`、`publish_parts`、`resolve`）、`formats.py`、`mcp_server.py`、`access.py`（`query`、`trace`）。

---

## 附錄：對照表（給我方查證用）

| 本文 | 依據 |
|---|---|
| 四種型別與三個服務 | `openspec/changes/define-artifact-formats/proposal.md`；design 1；`design-notes.html` D162 |
| 成品是部件的組合、同型別多部件、grant 只到成品、部件間引用與發佈時檢查、不做樣板 | `design-notes.html` D178（2026-12-10，需求方確認）；[../archive/composite-artifact-impact.md](../archive/composite-artifact-impact.md) 第 0、1 節（歷史紀錄） |
| 部件宣告、`part`、`refs`、`key`、`follow`、兩張新表、位置命名、Q5–Q23 | `openspec/changes/define-artifact-formats/`；`design-notes.html` 第 12 節「D178 的待確認點」（草案，待確認） |
| 取用方一律經 access layer；直接連的後果 | define-artifact-formats design 5；D163 |
| 內容由 pipeline 提供者決定、plugin 回傳紀錄不連儲存 | define-artifact-formats design 2；D164；`openspec/changes/host-plugin-services/design.md` 1 |
| 五種紀錄類型、驗證、必備欄位 | define-artifact-formats design 2、4；`specs/` |
| 一次發佈、同一快照、宣告 | define-artifact-formats design 7、8；D165（「一個 artifact 一種格式」已被 D178 取代） |
| 命名、清除 | define-artifact-formats design 9、11；D167 |
| 撤回依出處；安全性撤回 | define-artifact-formats design 5；`spec/A1-contract-and-interfaces.md` 1.6 |
| 固定操作 | D166；`openspec/changes/access-four-formats/design.md` 2；D168 |
| `discover` 與 `describe` 的分工 | access-four-formats design 8；D169 |
| 合成項目 | access-four-formats design 4；D170 |
| 把關順序、上限 | access-four-formats design 5、7；D172 |
| 工具定義、網路形式 | access-four-formats design 6；D171、D173、D179；`docs/interfaces/interface-agent-team.md` 第 7 節 |
| 取用紀錄 | `openspec/changes/record-access-usage/`；D174、D175；A1 7.3 第 6 點 |
| 平台不處理機密等級 | 需求方 2026-12-09 決定（本文前提）；D177 |
| 隔離行程拿掉 | D176 |
| 發佈屬 access layer 的原則 | `design-notes.html` 第 6.1 節 |
| Grant 的簽核、用途、到期日 | `design-notes.html` 第 2 節；`packages/kmp-platform/src/kmp_platform/control.py`（`control.grants` 只有兩欄） |
| 審核提案的候選版本 | `openspec/changes/review-before-publish/proposal.md`；`docs/architecture/diagrams/behavior/state-4-artifact-version.png` |
| 資料表與 ER 圖 | [`../data-model/data-model.md`](../data-model/data-model.md) 第 11、12 節 |
| 現行程式 | `packages/kmp-platform/src/kmp_platform/artifact.py`、`access.py` |
| 圖 | `docs/architecture/diagrams/c4/c4-2-container.png`、`docs/architecture/diagrams/behavior/sequence-5-publish-formats.png`、`docs/architecture/diagrams/behavior/state-4-artifact-version.png` |
