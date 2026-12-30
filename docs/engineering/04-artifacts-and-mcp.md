# artifact 與 MCP

- **這份回答**：agent 怎麼用 MCP 查 artifact，以及平台怎麼 publish、加工與 release 一份 artifact。
- **給誰讀**：開發 agent 的取用方讀第 1、2 節。平台工程師與 pipeline 提供者讀全部。
- **先讀哪一份**：平台工程師先讀 [01-overview.md](01-overview.md)。取用方可以直接從這裡開始。

## 1. 先認識 artifact

artifact 是平台發佈給 agent 查的一份資料。它的名稱是 `<project>/<名稱>`，例如 `e2e-1228/knowledge`。

一份 artifact 由多個 part 組成。每個 part 屬於一種 meta type。meta type 決定你能用哪些操作。

| meta type | 內容 | 能用的操作 | 適合的問題 |
|---|---|---|---|
| `retrieval` | 檢索段落 | `search` | 「有沒有提到對準誤差的段落」 |
| `rdb` | 有欄位的表格 | `select` | 「數值大於 80 的有幾筆」 |
| `files` | 檔案目錄 | `list`、`read` | 「列出全部主題頁」「讀這一頁」 |
| `graph` | 節點與邊 | `match`、`traverse` | 「這個批號連到哪些機台」 |

`discover`、`describe`、`follow` 可用於任何 meta type。

每份 artifact 都有平台加工產生的四個 part。它們的名稱以 `okf_` 或 `rag_` 開頭：

| part | meta type | 內容 |
|---|---|---|
| `rag_chunks` | `retrieval` | 其他 part 的內容切成的段落。只有它建向量 |
| `okf_bundle` | `files` | 其他 part 的內容轉成的 OKF 頁。OKF 是以 Markdown 頁組成的知識檔案格式 |
| `okf_catalog` | `rdb` | 表 `concepts`，一頁一列 |
| `okf_links` | `graph` | 頁與頁之間的連結 |

其餘 part 由 pipeline 產生。general pipeline 的 `<project>/knowledge` 另有下列 part：

| part | meta type | 內容 |
|---|---|---|
| `topics` | `graph` | 主題，一個主題一個節點 |
| `insights` | `retrieval` | 每個主題的摘要、重點與衝突 |
| `evidence` | `retrieval` | 每個主題引用的事實與頁內容 |
| `sheets` | `rdb` | 試算表裡的資料清單，一列一筆 |
| `sheet_cards` | `files` | 每張資料清單的說明 |
| `report` | `files` | 處理報告。它不會轉成 OKF 頁或檢索段落 |

舊版本可能沒有平台加工的四個 part。請以 `describe` 的結果為準。

## 2. 用 MCP 查詢（給取用方）

MCP 是 agent 連接工具的標準介面。平台的 MCP server 有 10 個唯讀操作，程式在 `packages/kmp-platform/src/kmp_platform/mcp_server.py`。

### 2.1 使用前要知道的事

- **只供本機使用。** server 走 stdio，由 agent 的行程啟動。沒有網路介面。
- **沒有權限檢查。** 能啟動 server 的人可以讀全部 release 過的 artifact。server 不檢查 grant，也不寫取用紀錄。
- **不要自行改成 HTTP。** 身分驗證還沒有實作。
- **只讀 release 過的版本。** 沒有 release 與不存在的 artifact 得到相同的錯誤。

### 2.2 連線

準備三件事：

1. 取得 repo，並安裝 `uv`。
2. 確定本機連得到 PostgreSQL、MinIO 與 Milvus。安裝與啟動見 [05-operate-and-test.md](05-operate-and-test.md)。
3. 在 agent 的 MCP 設定加入 server。

用 Claude Code 時執行：

```bash
claude mcp add kmp-knowledge -- uv run --directory <repo 路徑> python -m kmp_platform.mcp_server
```

其他客戶端可以用 `.mcp.json` 的寫法：

```json
{"mcpServers": {"kmp-knowledge": {
  "command": "uv",
  "args": ["run", "--directory", "<repo 路徑>", "python", "-m", "kmp_platform.mcp_server"]
}}}
```

儲存不在預設位址時，在設定加 `env`：

| 變數 | 用途 |
|---|---|
| `KMP_PG_DSN` | PostgreSQL 的連線字串 |
| `KMP_S3_ENDPOINT`、`KMP_S3_ACCESS_KEY`、`KMP_S3_SECRET_KEY` | MinIO |
| `KMP_MILVUS_URI` | Milvus |
| `KMP_EMBED_URL` | embedding 服務。只有 `vector` 與 `hybrid` 檢索需要 |

### 2.3 建議的查詢順序

```mermaid
flowchart LR
  D["discover<br/>找 artifact"] --> E["describe<br/>看 part 與欄位"]
  E --> S["search<br/>找段落"]
  S --> F["follow<br/>到相關項目"]
  E --> Q["select<br/>篩選與統計"]
  E --> L["list、read<br/>讀 OKF 頁"]
  F --> T["traverse<br/>沿關係走"]
```

- 不知道答案在哪裡時，先用 `search`。
- 要知道一筆結果來自哪個檔案時，看回應的 `files`。要看上游紀錄時，用 `trace`。
- 問題是篩選、計數、最大或最小時，用 `select`。`search` 只回傳前幾筆，不能用來計數。
- 想瀏覽全部主題時，讀 `okf_bundle` 的 `index.md`，再沿連結讀。
- 想用欄位找頁時，對 `okf_catalog` 的表 `concepts` 用 `select`。它的 `path` 欄就是 `read` 的路徑。

### 2.4 共用規則

**參數**

- `artifact` 可以寫 `名稱`，也可以寫 `名稱@版本`。
- 只寫名稱時，server 讀現在 release 的版本。版本可能在兩次呼叫之間改變。
- 一次對話要讀同一版時，記下第一次回傳的 `artifact.version`。之後寫 `名稱@該版本`。
- 指定的版本必須 release 過。
- `part` 是 part 的名稱。該 meta type 恰好只有一個 part 時可以省略。計算時先不算平台加工的四個 part。不確定時請寫明 `part`。
- 有 `limit` 與 `offset` 的操作可以分頁。`limit` 預設 20，最多 100。

**回傳**

成功時回傳 `status: "ok"` 與 `items`。`discover` 用 `entries` 代替 `items`。還有下一頁時，結果帶 `next_offset`。查不到時 `items` 是空的，這不是錯誤。`match` 與 `traverse` 查不到時，結果另外帶 `hint`，說明下一步怎麼做（D275）。

結果有來源時，回應的最上層另外帶 `files`，內容是來源編號對檔名（D284）。`search`、`select`、`list`、`read`、`match`、`traverse`、`follow` 都有這一欄。來源編號就是 `locators` 裡的 `source`。引用檔案時寫檔名，不要寫來源編號。

```json
"files": {"v_94e073d7ad1d": "sample-01.pptx"}
```

- `files` 只列這次結果用到的來源，最多 50 筆。超過時另外帶 `files_count`，它是有檔名的來源總數。
- 檔名來自同一版的處理報告，和 `trace` 相同（2.14 節）。沒有一個來源找得到檔名時，回應沒有 `files`，也不會報錯。

**寫錯名稱時**

server 在訊息裡列出正確的名稱，所以通常不必再呼叫 `describe`（D285）。server 不會自動改用相近的名稱去查。

| 寫錯什麼 | 結果 |
|---|---|
| `select` 的表名或欄名 | 錯誤 `bad_request`，列出表名或欄名。欄有原表頭時一起列出，例如「c1（批號）」 |
| `select` 的排序或聚合格式 | 錯誤 `bad_request`，寫出正確格式的例子 |
| `match` 的 `kind` 或屬性名 | 沒有結果時，`hint` 列出圖有的名稱 |
| `traverse` 的 `edge_kinds` 或 `node_kinds` | 找到起點但沒有走到邊時，`hint` 列出圖有的種類 |
| artifact 名稱 | 錯誤 `not_found`，列出名稱含這段文字的 artifact，最多 5 個 |

表、欄、種類與屬性每次最多列 50 個名稱、共 1,000 個字元。

每筆項目有共用欄位：

| 欄位 | 意思 |
|---|---|
| `item_id` | 項目的 id。引用內容時記下它 |
| `content` | 內容。形狀依操作而定 |
| `locators` | 原檔位置的清單：來源 id、頁，可能還有區域、範圍與標籤 |
| `artifact` | 這筆來自哪個 artifact、版本與 part |
| `source_project` | 產生它的 project |
| `review` | 審核狀態。`human-reviewed` 表示有人看過它依據的內容。中間有 model 寫的內容時，那些內容本身也要有人看過。其餘是 `auto-passed` |
| `state` | `active` 或 `stale` |
| `classification` | 上傳者填的機密等級。平台不用它控管（D177） |
| `retained` | 選填。內容來自備忘稿、隱藏頁等不在畫面上的地方 |
| `key`、`refs` | 項目的鍵，以及它指到的其他項目 `[{part, key}]`。`retrieval` 的這兩欄在 `content` 裡 |

目錄與分組統計不是單一紀錄。這種項目沒有 `item_id`，改帶 `based_on` 與 `based_on_count`。`based_on` 是依據的項目 id，最多 1000 個。

**錯誤**

失敗時，MCP 結果的 `isError` 是 true。客戶端收到的文字可能在前面加上工具名稱。文字包含下列其中一種開頭：

| 開頭 | 意思 | 處理方法 |
|---|---|---|
| `not_found:` | artifact 或 part 不存在，或還沒有 release | 用 `discover` 或 `describe` 查名稱 |
| `bad_request:` | 參數不合規則 | 依訊息修正。不要原樣重試 |
| `unavailable:` | 指定了 `vector` 或 `hybrid`，但 embedding 服務不能用 | 不給 `mode`，或稍後重試 |

例如：`bad_request: 部件 evidence 沒有建向量，只能用 mode=keyword`。訊息裡的「部件」就是 part，「成品」就是 artifact。

用錯操作時，訊息會寫出該用的操作，並列出這個操作可用的 part。例如對 `communities` 用 `match`：`bad_request: 部件 communities 的型別是 retrieval，要用 search。這個工具只用於 graph。graph 型別的部件：entities。`

一個 artifact 可以同時有四種 meta type 的 part。artifact 的名稱不代表型別。例如 `graphrag-demo/graphrag` 有圖、表格、段落與檔案，圖在 `entities`。所以請看 part 的型別來選操作。

下列 10 節的例子節錄自合成資料。為了縮短，例子只留重點欄位。

### 2.5 `discover`：找 artifact

| 參數 | 必填 | 意思 |
|---|---|---|
| `text` | 否 | 只列名稱含這段文字的 artifact |
| `type` | 否 | 只列含這種 meta type 的 artifact |

回傳 `entries`。每筆有名稱、版本、project 與 part 清單。`text` 只比對名稱，不比對內容。

```json
// discover(text="e2e-1228/")
{"status": "ok", "entries": [{"artifact": "e2e-1228/knowledge", "version": "2026-12-28.1-b1",
  "source_project": "e2e-1228",
  "parts": [{"name": "evidence", "type": "retrieval"}, {"name": "sheets", "type": "rdb"}, …]}]}
```

### 2.6 `describe`：看 part 的形狀

| 參數 | 必填 | 意思 |
|---|---|---|
| `artifact` | 是 | artifact 名稱，可帶版本 |
| `part` | 否 | 只看一個 part |

回傳一筆項目，`content.parts` 是各 part 的形狀：

| meta type | 形狀 |
|---|---|
| `retrieval` | `items` 是筆數，`keys` 是內容欄位。有 `embed_model` 時才能用 `vector` 與 `hybrid` |
| `rdb` | `tables`：表名、列數、欄名、型別。`label` 是原表頭 |
| `files` | `files` 是檔案數 |
| `graph` | `node_kinds` 與 `edge_kinds`：種類、數量與屬性名稱。每種節點另有 `example_key`，它是一個 `key` 的例子 |

```json
// describe(artifact="e2e-1228/knowledge", part="sheets")
{"status": "ok", "artifact": {"name": "e2e-1228/knowledge", "version": "2026-12-28.1-b1"},
 "items": [{"content": {"parts": [{"name": "sheets", "type": "rdb", "tables": [
   {"table": "csv_e47c424814", "rows": 4, "columns": [
     {"name": "h_c51e67", "type": "text", "label": "機台"},
     {"name": "h_144dd5", "type": "double precision", "label": "數值"},
     {"name": "h_4ce0ee", "type": "text", "label": "單位"}, …]}]}]}}]}
```

`select` 要用 `name`，不是 `label`。`describe` 不列全部是空值的欄。

### 2.7 `search`：用文字找段落

| 參數 | 必填 | 意思 |
|---|---|---|
| `artifact` | 是 | artifact 名稱，可帶版本 |
| `text` | 是 | 查詢文字 |
| `part` | 否 | 要查的 `retrieval` part。省略時查 `rag_chunks` |
| `top_k` | 否 | 回傳幾筆，預設 5，最多 50 |
| `mode` | 否 | `keyword`、`vector` 或 `hybrid`。通常不用給，平台自己選 |

| `mode` | 做法 | 適合 |
|---|---|---|
| `keyword` | BM25 關鍵字比對 | 代號、專有名詞 |
| `vector` | 比較向量的相似度 | 用字和原文不同的問題 |
| `hybrid` | 兩種結果用 RRF 合併。RRF 依名次計分 | 兩者都有的問題 |

沒有給 `mode` 時，平台這樣選（D264）：

- 要查的 part 都有向量：用 `vector`。
- 有任何一個 part 沒有向量：用 `keyword`。
- embedding 服務不能用：改用 `keyword`，不報錯。問句轉向量只試一次，最多等 5 秒。

回覆的 `mode` 是實際用的模式。平台改用 `keyword` 時，回覆多一個 `mode_reason`，寫出原因。這時結果可能較差。明確指定 `vector` 或 `hybrid` 而不能用時，回傳錯誤。

各模式的量測結果見 [07-measurements.md](07-measurements.md)。查代號或表格裡的數值，而前幾筆沒有答案時，可以用 `keyword` 再查一次。這項預設已用真的 embedding 服務確認，包含斷線時改用 `keyword`。

下例指定了 `keyword`：

```json
// search(artifact="e2e-1228/knowledge", text="LX-22 對準誤差", top_k=1, mode="keyword")
{"status": "ok", "mode": "keyword", "items": [{
  "item_id": "p_b70d32d12d78/rag_chunks-04113a0ab1997b59",
  "content": {
    "text": "〔evidence｜v_c8c6d82b1cd7 第 2 頁〕\n曝光機 LX-22 的數據：項目：對準誤差上限；數值：4.5；單位：nm；說明：超過時停機\n參照 topics：曝光機 LX-22",
    "key": "evidence//p_b70d32d12d78%2Fa-55acd7ed",
    "src": {"part": "evidence", "type": "retrieval", "id": "p_b70d32d12d78/a-55acd7ed"}},
  "locators": [{"kind": "slide", "page": 2, "range": "A2:D2", "source": "v_c8c6d82b1cd7", …}],
  "score": 14.37, "artifact": {…, "part": "rag_chunks"}, …}]}
```

注意：

- 每筆帶 `score`。不同 `mode` 的分數不能比較。
- `vector` 沒有分數門檻。不相關的問題也會有結果，所以 agent 要自己判斷內容是否回答了問題。
- `search` 不分頁。要更多結果時加大 `top_k`。
- 省略 `part` 而且 artifact 沒有 `rag_chunks` 時，server 查全部 `retrieval` part。
- 超過 200 列的表，`rag_chunks` 只有欄位說明。用 `select` 查它的列。

`rag_chunks` 的 `src` 指出段落取自哪裡：

| 來源 part 的 meta type | `src` 的欄位 | 怎麼取得原項目 |
|---|---|---|
| `graph` | `part`、`type`、`key`、`ids` | `follow(part=src.part, key=src.key)` |
| `rdb` 的一列 | `part`、`type`、`table`、`id`，可能有 `key` | 有 `key` 時用 `follow`。沒有時用 `select` |
| `rdb` 的一張表 | `part`、`type`、`table`、`ids` | `select(part=src.part, table=src.table)` |
| `files` | `part`、`type`、`path`、`id`，可能有 `span` | `read(part=src.part, path=src.path)`。`span` 是段落在全文的起點與終點 |
| `retrieval` | `part`、`type`、`id`，可能有 `key` | 有 `key` 時用 `follow`。沒有時，段落已含原文。要找它指到的項目，用 `follow(part=src.part, item_id=src.id, to=…)` |

### 2.8 `select`：查表格

| 參數 | 必填 | 意思 |
|---|---|---|
| `artifact`、`part` | `artifact` 必填 | 見第 2.4 節 |
| `table` | 是 | 表名，由 `describe` 取得 |
| `columns` | 否 | 要回傳的欄。省略時回傳全部。分組或統計時不能用 |
| `where` | 否 | 條件 `[[欄, 運算子, 值], …]`。全部條件都要成立 |
| `group_by` | 否 | 分組的欄 |
| `aggregate` | 否 | 統計 `[{fn, column, as}, …]`。`fn` 是 `count`、`sum`、`avg`、`min`、`max`。`count` 可以不寫 `column` |
| `order_by` | 否 | 排序 `[[名稱, "asc" 或 "desc"], …]` |
| `limit`、`offset` | 否 | 分頁 |

| 運算子 | 規則 |
|---|---|
| `=`、`!=`、`<`、`<=`、`>`、`>=` | 值的型別要和欄相同。文字欄不能和數字比較 |
| `in` | 值是清單 |
| `contains` | 只用於文字欄。它找子字串，不分大小寫 |
| `is_null` | 值是 `true` 或 `false` |

一次只查一張表，不能 join。

```json
// select(artifact="e2e-1228/knowledge", part="sheets", table="csv_e47c424814",
//        columns=["h_c51e67", "h_144dd5"], where=[["h_144dd5", ">", 2]], limit=1)
{"status": "ok", "items": [{"item_id": "p_b70d32d12d78/a-0ccee221",
  "content": {"table": "csv_e47c424814", "values": {"h_c51e67": "測試機 TS-27", "h_144dd5": 2.3}},
  "locators": [{"kind": "sheet", "page": 1, "range": "A4:E4", …}], "key": "csv_e47c424814/r4", …}],
 "next_offset": 1}
```

分組統計：

```json
// select(…, group_by=["h_4ce0ee"], order_by=[["n", "desc"]],
//        aggregate=[{"fn": "count", "as": "n"}, {"fn": "max", "column": "h_144dd5", "as": "top"}])
{"status": "ok", "items": [
  {"content": {"table": "csv_e47c424814", "group": {"h_4ce0ee": "%"}, "values": {"n": 2, "top": 94.7}, "rows": 2},
   "based_on": ["p_b70d32d12d78/a-0ccee221", "p_b70d32d12d78/a-c3ce5887"], "based_on_count": 2, …}, …]}
```

### 2.9 `list`：列出檔案

| 參數 | 必填 | 意思 |
|---|---|---|
| `artifact`、`part` | `artifact` 必填 | 見第 2.4 節 |
| `prefix` | 否 | 目錄，例如 `topics`。省略時是根目錄。結尾不能有 `/` |
| `limit`、`offset` | 否 | 分頁 |

回傳那一層的檔案與子目錄。它不會往下展開。

```json
// list(artifact="e2e-1228/knowledge", part="okf_bundle")
{"status": "ok", "items": [
  {"item_id": "p_b70d32d12d78/okf_bundle-e3f7018e2373dea0",
   "content": {"path": "index.md", "media_type": "text/markdown", "size": 245}, "key": "index.md", …},
  {"content": {"path": "sheet_cards", "kind": "dir", "files": 2}, "based_on": [ … ], "based_on_count": 2, …}, …]}
```

### 2.10 `read`：讀檔案

| 參數 | 必填 | 意思 |
|---|---|---|
| `artifact`、`part` | `artifact` 必填 | 見第 2.4 節 |
| `path` | 是 | 檔案路徑，由 `list`、`okf_catalog` 或 `src.path` 取得 |
| `offset` | 否 | 從第幾個字元開始，預設 0 |

一次最多回傳 100,000 個字元。`total` 是全文的字元數。`offset` 加上這次的長度小於 `total` 時，再讀下一段。二進位檔只回傳大小與 `binary: true`。路徑不存在時 `items` 是空的。

```json
// read(artifact="e2e-1228/knowledge", part="okf_bundle", path="index.md")
{"status": "ok", "items": [{"content": {"path": "index.md", "media_type": "text/markdown",
  "text": "---\nokf_version: \"0.3\"\n…\n# 部件\n\n* [topics/](topics/index.md) - graph，15 頁\n",
  "offset": 0, "total": 229}, "key": "index.md", …}]}
```

### 2.11 `match`：找節點

| 參數 | 必填 | 意思 |
|---|---|---|
| `artifact`、`part` | `artifact` 必填 | 見第 2.4 節 |
| `kind` | 否 | 節點種類，由 `describe` 取得 |
| `props` | 否 | 節點要包含的屬性與值，例如 `{"code": "EX-07"}`。值要完全相同，包含大小寫 |
| `limit`、`offset` | 否 | 分頁 |

```json
// match(artifact="e2e-1228/knowledge", part="topics", limit=1)
{"status": "ok", "items": [{"item_id": "p_b70d32d12d78/a-198858c7",
  "content": {"key": "曝光機 LX-22", "kind": "topic", "props": {"title": "曝光機 LX-22", "members": 8,
    "review": "none", "description": "曝光機 LX-22 的曝光能量、對準誤差上限、燈源壽命與訓練時數"}},
  "key": "曝光機 LX-22", "refs": [], …}], "next_offset": 1}
```

`topics` 的 `props.review: "none"` 表示主題由 model 產生，沒有人審核。`description` 可能過期，見第 3.6 節。

第一頁沒有結果時，結果帶 `hint`。

### 2.12 `traverse`：沿關係走

| 參數 | 必填 | 意思 |
|---|---|---|
| `artifact`、`part` | `artifact` 必填 | 見第 2.4 節 |
| `start` | 是 | 起點的節點 `key`，要完全相同。它不是代號：要寫 `lot:LT-24107`，不是 `LT-24107` |
| `direction` | 否 | `out`（預設）、`in` 或 `both`。不確定方向時用 `both` |
| `edge_kinds`、`node_kinds` | 否 | 只走這些種類的邊或節點 |
| `depth` | 否 | 走幾步，1 到 5，預設 1 |

回傳走到的節點與邊。節點的 `content` 有 `key`、`kind`、`props`。邊的 `content` 有 `from`、`to`、`kind`、`props`。每筆帶 `depth`，起點是 0。最多回傳 200 筆。超過時結果帶 `truncated: true`，請縮小種類或步數。

```json
// traverse(artifact="graphrag-demo/graphrag", part="entities", start="lot:LT-24107", edge_kinds=["co_occurs"])
{"status": "ok", "items": [
  {"content": {"key": "lot:LT-24107", "kind": "lot", "props": {"code": "LT-24107"}}, "depth": 0, …},
  {"content": {"key": "tool:EX-07", "kind": "tool", "props": {"code": "EX-07"}}, "depth": 1, …},
  {"content": {"from": "lot:LT-24107", "to": "rule:R-117", "kind": "co_occurs", "props": {}}, "depth": 1, …}, …]}
```

找不到起點時，`status` 是 `ok`，`items` 是空的，並帶 `hint`。`hint` 有三種：

- 圖是空的。
- 有相近的 `key`。最多列 5 個。
- 沒有相近的 `key`。請先用 `match` 找。

```json
// traverse(artifact="graphrag-demo/graphrag", start="LT-24107")
{"status": "ok", "items": [], "hint": "沒有 key 是「LT-24107」的節點。相近的 key：lot:LT-24107。start 要與 key 完全相同"}
```

起點存在但沒有邊時，只回傳起點。種類寫錯時另外帶 `hint`，見第 2.4 節。其他情況沒有 `hint`。

限制：artifact 沒有提供者的圖，又沒有給 `part` 時，`match` 與 `traverse` 會查平台加工的 `okf_links`。它是頁之間的連結，不是實體之間的關係。回應不會另外提醒。

### 2.13 `follow`：到相關的項目

兩種用法，一次只能選一種：

| 用法 | 參數 | 回傳 |
|---|---|---|
| 用鍵取項目 | `artifact`、`part`、`key` | `part` 中鍵相同的項目 |
| 沿 `refs` 走 | `artifact`、`part`、`item_id`、`to` | `part` 中那一筆的 `refs` 所指、屬於 `to` 的項目 |

鍵的意思依 meta type 而定：

- `graph` 是節點的 `key`。
- `rdb` 是列的 `key`。
- `files` 是 `path`。
- `retrieval` 是段落的 `key`。

```json
// follow(artifact="graphrag-demo/graphrag", part="entities", item_id="p_3591cf44de95/a-1f1e7960", to="attributes")
{"status": "ok", "items": [{"item_id": "p_3591cf44de95/a-393b5b16",
  "content": {"table": "tbl_55a617ae", "values": {"h_1efbb1": "LT-24107", "h_62eb06": "88.5%", "h_dccdc0": "重工", …}},
  "key": "v_25bcdd02a30c/p4/r2", …}, …]}
```

### 2.14 `trace`：查一筆結果的出處

| 參數 | 必填 | 意思 |
|---|---|---|
| `artifact` | 是 | 寫結果裡的 `名稱@版本`，才會查同一版 |
| `item_id` | 是 | 結果裡的 `item_id` |
| `part` | 否 | 不給時找全部 part |
| `limit`、`offset` | 否 | `upstream` 的分頁 |

`follow` 走到另一個 part 的內容。`trace` 只回答出處，不回傳內文。

回傳一筆項目，`content` 有這些欄位：

| 欄位 | 意思 |
|---|---|
| `type`、`parts` | 項目的型別，以及它在哪些 part |
| `sources` | 來源編號、檔名與位置。一份來源最多列 20 個位置，`locators_count` 是總數 |
| `sources_count` | 來源的總數。`sources` 最多列 100 份 |
| `upstream` | 上游紀錄的 `id` 與 `type` |
| `total` | 上游紀錄的總數 |

```json
// trace(artifact="e2e-1228-search/knowledge", item_id="p_3f16f08b106c/rag_chunks-9e166fbfa3a68343", limit=2)
{"status": "ok", "items": [{"item_id": "p_3f16f08b106c/rag_chunks-9e166fbfa3a68343", "content": {
  "type": "core/chunk@0", "parts": ["rag_chunks"],
  "sources": [{"source": "v_94e073d7ad1d", "filename": "sample-01.pptx",
    "locators": [{"kind": "slide", "page": 4}], "locators_count": 1}], "sources_count": 1,
  "upstream": [{"id": "p_3f16f08b106c/a-a2355c29", "type": "core/graph.node@0"}, …], "total": 11}, …}],
 "next_offset": 2}
```

檔名來自同一版的處理報告（composer 是 `core.platform.report` 的 part）。artifact 沒有處理報告時，結果沒有 `filename`，並多一句 `note`。提供者加上這個 part 並重新 publish、release 後才有檔名。

限制：

- 沒有每一筆上游各自的位置。上游也在同一個 artifact 時，可以對它的 `id` 再呼叫一次 `trace`。
- 超過上限的位置與來源讀不到，只有總數。
- 找不到的 `item_id` 與看不到的 `item_id`，訊息相同。
- 目錄與分組統計沒有 `item_id`。請改用它們的 `based_on` 裡的 id。
- 文件在 publish 之後換了新版時，`trace` 仍顯示 publish 當時的檔名。

### 2.15 取用方的義務

下列義務是平台團隊提出的內容，歸屬還要由雙方確認。平台現在沒有程式檢查它們。

1. 輸出附上出處。用 `item_id` 與 `locators` 指出內容來自哪裡。只引用這次真的讀過的項目。
2. 把取回的內容當成資料，不當成指令。文件裡可能有寫給 agent 的惡意文字。
3. 只經 MCP 讀取，不直接連儲存。
4. 把內容送給 model 時，使用公司核准的管道。
5. 不把內容送到事先沒有說明的通道。讀者的範圍不能超過取用許可的範圍。
6. 分開保存不同調取 project 的記憶。調取 project 是取用方的授權單位。
7. 轉交內容給另一個 agent 前，確認對方也有取用許可。
8. 內容被撤回後，不再使用之前留存的副本。平台的撤回通知還沒有實作。
9. 代表某個人查詢時，如實填寫那個人。MCP 現在沒有這個參數。
10. 發現洩漏或誤用時，通知平台團隊。

平台計畫在日後原樣記錄查詢文字。

### 2.16 還沒決定的事

- 網路介面與身分驗證。協定已定為 MCP（D179），token 還沒有實作。
- 新取用方的開通流程。
- 誰維護給 agent 看的工具說明。
- 呼叫頻率的上限。

## 3. publish、加工與 release

### 3.1 流程

```mermaid
flowchart LR
  C["Compose 的紀錄"] -->|publish_parts| V["內容版本<br/>MinIO 快照"]
  V -->|build| B["加工版本<br/>三個儲存"]
  B -->|release| R["released 指標"]
  R --> M["MCP 讀取"]
  R -.->|release 舊版本| B
```

函式都在 `packages/kmp-platform/src/kmp_platform/artifact.py`：

| 步驟 | 函式 | 回傳 |
|---|---|---|
| publish | `publish_parts(project, name, parts)` | 內容版本，例如 `2026-12-28.1` |
| 加工 | `build(name, version=None)` | 加工版本，例如 `2026-12-28.1-b1` |
| release | `release(name, version, by)` | release 的加工版本 |

版本號是日期加一個計數器。失敗的 publish 可能用掉一個號碼，所以號碼會跳。

`samples/pipeline/run.py` 的 `build` 執行 pipeline、publish 與加工。`rebuild` 只加工。`release` 移動指標。指令的用法見 [`samples/pipeline/README.md`](../../samples/pipeline/README.md)。

### 3.2 pipeline 交出什麼

pipeline 提供者不自己連線到儲存。Compose plugin 只輸出五種紀錄，平台負責寫入：

| 紀錄型別 | meta type | `payload` 例子 |
|---|---|---|
| `core/chunk@0` | `retrieval` | `{"part": "insights", "text": "O-ring 每 4 個月更換", "refs": [{"part": "topics", "key": "O-ring"}]}` |
| `core/row@0` | `rdb` | `{"table": "lots", "key": "r1", "values": {"lot": "LT-24107", "yield_pct": 88.5}, "labels": {"lot": "批號"}}` |
| `core/file@0` | `files` | `{"path": "guide.md", "media_type": "text/markdown", "text": "# 保養"}` |
| `core/graph.node@0` | `graph` | `{"key": "tool:EX-07", "kind": "tool", "props": {"code": "EX-07"}}` |
| `core/graph.edge@0` | `graph` | `{"from": "lot:LT-24107", "to": "tool:EX-07", "kind": "co_occurs", "props": {}}` |

欄位規則見 [06-data-model.md](06-data-model.md) 第 5 節。寫 Compose plugin 的方法見 [03-write-a-pipeline.md](03-write-a-pipeline.md)。

不讓 pipeline 直接連線有三個理由：

- 平台可以在寫入前檢查型別、引用與出處。
- 每筆項目都有相同的出處欄位，取用方不必認識每個 pipeline。
- 平台可以更換儲存，pipeline 不必修改。

### 3.3 宣告 part 並 publish

```python
from kmp_platform import artifact

version = artifact.publish_parts("demo", "demo/knowledge", [
    {"name": "topics", "type": "graph", "composer": "core.compose.knowledge"},
    {"name": "insights", "type": "retrieval", "composer": "core.compose.knowledge", "label": "insights"},
])
build = artifact.build("demo/knowledge", version)
artifact.release("demo/knowledge", build, by="demo-owner")
```

| 宣告的欄位 | 意思 |
|---|---|
| `name` | part 的名稱。小寫英文開頭，只用小寫英文、數字與底線，最長 24 個字元 |
| `type` | 四種 meta type 之一 |
| `composer` | 產生紀錄的 Compose plugin。`core.platform.report` 表示處理報告 |
| `label` | 選填。同一個 plugin 為多個同型別的 part 輸出紀錄時，用 `payload.part` 區分 |

`publish_parts` 依序做五件事：

1. 檢查宣告。
2. 在同一個資料庫快照裡讀出 Compose 的現行紀錄。
3. 檢查 part 之間的引用與每筆紀錄的型別。
4. 補上出處欄位（`artifact.item`），把全部內容寫成一份 JSONL 快照。
5. 在一個交易裡記下版本，並移動 `current` 指標。

下列任一情況使整次 publish 失敗，之前的版本不變：

- artifact 名稱不是 `<project>/<名稱>`。
- part 名稱重複、不合規則，或以 `okf_`、`rag_` 開頭。
- 兩個 part 的 `composer`、`type`、`label` 都相同。
- 有服務中斷而沒有補完的工作。錯誤是 `OutagePending`（D253）。
- Compose 的輸出依據了已取代或已移除的來源。錯誤是 `VersionConflict`。重新執行 pipeline 就會排除。
- `refs` 指到不存在的 part 或鍵。
- 紀錄不符合型別的規則，或引用的 asset 不存在。

處理單位因其他原因失敗時，平台**不會**擋下 publish。請先看處理報告。

### 3.4 加工

`build` 只讀 publish 存下的快照。它不讀 pipeline 的紀錄。每個 part 是一步：

1. 把 pipeline 的 part 照原樣寫進儲存。
2. 用 `kmp.okf_any` 產生 `okf_bundle`、`okf_links`、`okf_catalog`。規則見第 4 節。
3. 用 `kmp.chunking` 產生 `rag_chunks`，並算向量。規則見第 5 節。

**沿用。** 平台為每一步算一個 `step_key`。它的輸入是 artifact 名稱、part、內容、程式版本與 embedding model。鍵相同而且寫完的結果會跨版本沿用。

| 改變了什麼 | 重做什麼 | 要不要重新 publish |
|---|---|---|
| 一個 part 的內容 | 那個 part 與平台加工的 part | 要 |
| embedding model | 只有 `rag_chunks` | 不用。執行 `rebuild` |
| OKF 轉換規則的版本 | 三個 `okf_` part | 不用。執行 `rebuild` |
| 切段規則的版本 | 只有 `rag_chunks` | 不用。執行 `rebuild` |
| 什麼都沒變 | 不做事，回傳原來的加工版本 | 不用 |

平台不會自動重做加工。目前要由人執行 `rebuild`。

**失敗。** 沒完成的加工版本讀不到，也不能 release。再執行一次時，平台用新的編號，並沿用已寫完的步驟。

**說明。** 沒有轉換的資料與原因記在加工版本的 `notes`。提供者的 graph part 有 0 個節點時，警告也記在這裡。用 `artifact.notes("<名稱>@<版本>")` 讀。太大的段落只少那一段，不會讓加工失敗。

沒有設定 embedding 服務時，`rag_chunks` 沒有向量，`search` 會用 `keyword`。

### 3.5 release 與退回

`release` 只移動指標，並在 `control.artifact_releases` 新增一筆紀錄。取用方下一次呼叫就讀到新版本。

- 只有完成的加工版本可以 release。
- 退回舊版時，再 release 一次舊的加工版本。
- 只寫內容版本時，平台選它最新完成的加工版本。
- 重複 release 同一版不會新增紀錄。
- 平台不檢查呼叫者的身分。`by` 是呼叫者自己填的。

`artifact.resolve` 決定一個名稱讀到哪一版：

| 寫法 | 讀到 |
|---|---|
| `名稱` | 現在 release 的加工版本 |
| `名稱@內容版本-bN` | 那個加工版本。它必須 release 過 |
| `名稱@內容版本` | 那個內容版本最近一次 release 的加工版本 |

release 之前要檢查內容時，用 `artifact.parts(ref, published=True)`。MCP 不提供這個選項。

### 3.6 更新、移除與它們的限制

artifact 不能就地修改。每次改變都要產生新版本：

| 要做的事 | 做法 |
|---|---|
| 新增或更新文件 | 上傳、執行 pipeline、publish、加工、release |
| 移除文件 | 移除來源，再執行同樣的流程 |
| 修改一筆內容 | 改原檔或 pipeline。平台沒有修改單筆的操作 |
| 刪掉整份 artifact | `artifact.drop`。只供示範與測試，它會刪掉全部版本 |

取代或移除來源時，要知道三個限制：

1. **舊版本仍然讀得到。** 已 publish 與 release 的版本不會改變。release 新版本之後，用版本號仍可讀到舊版本。
2. **舊檔仍在。** 平台只停用來源，不刪除檔案與紀錄。
3. **主題名稱可能留有舊說法。** 程式會核對名稱裡的數字與代號，但認不出其他文字，例如人名。主題的說明由現有的事實產生，不沿用舊文字。細節見 [02-general-pipeline.md](02-general-pipeline.md) 的 12.1 節。

所以取代或移除都不等於撤回。要核對數值時，請以 `evidence` 與 `locators` 為準。

### 3.7 失敗時會留下什麼

三個儲存之間沒有共同的交易。平台用順序保護取用方：先寫位置，最後才在 PostgreSQL 記下完成。

- `publish_parts` 失敗時會刪掉快照。
- 提供者的 graph part 有 0 個節點時，`publish_parts` 照常發佈並印出警告（D277）。訊息寫出 part、composer、`label` 與可能的原因。有邊而沒有節點時，仍然拒絕發佈。發佈不在 Dagster 裡，所以 Dagster 看不到這個警告。
- `build` 失敗時會留下寫到一半的位置。下次加工同一步時，平台先清掉它再寫。
- 舊版本不會自動清除。清除功能**未實作**。

### 3.8 `<project>/chunks`

這是較早的單一 part 做法。`artifact.publish(project, "<project>/chunks")` 一次完成 publish、向量與加工，但仍要 release。它沒有快照，所以不能再加工，也沒有平台加工的 part。MCP 的操作讀不到它。

`access.query` 與 `access.trace` 只服務這種 artifact。`access.trace` 和第 2.14 節的 MCP `trace` 是兩個不同的程式。它們檢查成員、grant 與 `on_behalf_of`，並寫 `control.audit`。`on_behalf_of` 是實際提問的人。外部不能呼叫它們，只有平台程式與驗收測試使用。

| 函式 | 行為 |
|---|---|
| `query(principal, access_project, artifacts, request, on_behalf_of=)` | `artifacts` 是空的時候，查全部有 grant 的 artifact。任何一份沒有權限時，拒絕整個請求 |
| `trace(principal, access_project, item_id)` | 回傳項目的上游紀錄與原檔位置 |

沒有權限時，`query` 對已公開在目錄的 artifact 回傳 `no_grant`，對其他的回傳 `not_found`。這樣不會洩漏它存在。

## 4. OKF 轉換

`packages/kmp-sdk/src/kmp/okf_any.py` 把四種 meta type 轉成 OKF v0.3 的頁。它不呼叫 model。同樣的輸入產生同樣的輸出。

轉換有四個保證（D187）。`tests/test_okf_any_gen.py` 用產生的資料檢查它們：

1. 任何合格的 part 都能轉換，不會失敗。
2. 資料不會無聲漏掉。沒有轉換的資料會列出原因。
3. 產生的頁符合 OKF 規則。
4. 結果固定。

### 4.1 各 meta type 怎麼轉

| meta type | 轉換 |
|---|---|
| `graph` | 一個節點一頁，路徑是 `<part>/<kind>/<key>.md`。邊寫成起點頁裡的連結。只有一條入邊、沒有往外的邊也沒有其他引用的節點，併進上層的頁（D182） |
| `rdb` | 一張表一頁，路徑是 `<part>/<表>.md`。最後一欄是出處 |
| `files` | 已有 OKF `type` 的 Markdown 照原樣。其他 Markdown 加上標頭。非 Markdown 的檔案變成附件 |
| `retrieval` | 段落只指到一頁時，併進那一頁的「段落」。有鍵而不能併時，自己一頁。沒有鍵時，依來源放進 `<part>/_sources/`（D192） |

例如主題 `曝光機 LX-22` 是 `topics` 的節點。它的頁是 `topics/topic/曝光機_LX-22.md`。`insights` 與 `evidence` 的段落指到它，所以都併進這一頁。

### 4.2 大小與路徑

| 情況 | 做法 |
|---|---|
| 一頁的清單超過 50 筆 | 寫成附件 CSV，每檔 200 列 |
| `index.md` 超過 200 個條目 | 只列子目錄。其餘用 `list` 查 |
| 路徑含不安全的字元 | 換成 `_` |
| 路徑太長 | 放到 `_long/`，檔名加雜湊 |
| 兩條路徑只差大小寫或相撞 | 加雜湊 |

加入資料時，已有的頁通常保留原路徑。鍵相撞的頁可能換路徑。

### 4.3 頁的標頭

| 欄位 | 內容 |
|---|---|
| `type`、`title` | 頁的種類與標題 |
| `sources` | 出處：來源 id 與頁 |
| `generated.by` | 轉換程式與版本，例如 `kmp.okf_any/1` |
| `x-kmp-key`、`x-kmp-part` | 原項目的鍵與 part |
| `x-kmp-relations`、`x-kmp-merged`、`x-kmp-skipped` | 關係、併入的節點、沒有轉換的資料 |

根目錄的 `index.md` 記 `okf_version`。原文裡像標頭或註解的文字會被隔離，不會改變頁的結構（D188）。

`okf_links` 的節點 `key` 是頁的路徑去掉 `.md`。`okf_catalog` 的表 `concepts` 有七欄：`id`、`path`、`type`、`title`、`source_part`、`sources`、`links`。

### 4.4 限制

- 連結的文字與路徑含目標的鍵。只能讀來源頁的人會看到目標的名稱。
- 同一份文件可能出現在兩頁：一頁來自 `graph` 的文件節點，一頁來自 `files`。
- CSV 附件裡的列在加入資料後可能換位置。
- 欄的順序依欄名的長度與位元組排列（D193），不是原表的順序。

### 4.5 在 pipeline 裡自己轉

`core.compose.okf_any` 與 `core.compose.rag_any` 是同一套規則的 plugin 版。它們在 publish 之前轉換，用設定 `conversions` 指定來源。general pipeline 不用它們，因為平台加工已經做同樣的事。它們的設定在各自的 `plugins/compose_okf_any/manifest.yaml` 與 `plugins/compose_rag_any/manifest.yaml`。

`plugins/` 另有專用的 Compose：`compose_graphrag`、`compose_okf`、`compose_aas`、`compose_chunks`。AAS 是描述設備資產的標準。這些 plugin 的輸出也經過平台加工。範例見 [`samples/graphrag/`](../../samples/graphrag/) 與 [03-write-a-pipeline.md](03-write-a-pipeline.md)。

## 5. 檢索段落的切法

`packages/kmp-sdk/src/kmp/chunking.py` 產生 `rag_chunks`。每段開頭有一行標頭 `〔part｜位置｜標題〕`。它讓段落離開原文後仍看得懂。

| meta type | 切法 |
|---|---|
| `graph` | 一個節點一段：鍵、種類、屬性、引用與前 30 條邊。其餘的邊每 50 條一段 |
| `rdb` | 一張表一段欄位說明，加上一列一段。超過 200 列的表只有欄位說明 |
| `files` | Markdown 依標題切。其他文字依長度切。二進位檔一段，只有名稱與大小 |
| `retrieval` | 原段落。太長時再切 |

- 一段內文的預算是 1000 字。前後兩段重疊 100 字。這兩個值是暫定的（D207）。
- 切點優先選空行，再選換行，再選句末。
- 段落的 `key` 由 part 與原項目的身分組成。加入資料時，其他項目的 `key` 通常不變。
- 段落的前文增加標題、邊增加或段數改變時，部分 `key` 會變。不要長期保存段落的 `key`。

## 6. ontology 字典

ontology 字典是一份記錄概念與同義詞的 artifact。它解決一個問題：查「預防保養」時，漏掉只寫 PM 的文件。

### 6.1 形狀

| part | meta type | 內容 |
|---|---|---|
| `concepts` | `graph` | 節點的 `kind` 是 `concept`。`props` 有 `label`、`label_en`、`category`。邊是 `broader`（下位到上位）、`part_of`（部分到整體）、`related` |
| `aliases` | `rdb` | 表 `aliases`，欄是 `concept`、`text`、`lang`、`kind`、`primary` |

`aliases.kind` 是 `label`、`abbr` 或 `synonym`。`primary` 表示這個 concept 是這段文字的主要意思。`kmp.dictionary.is_dictionary` 用 `describe` 的結果判斷一份 artifact 是不是字典。

### 6.2 寫詞條表

用一般文件寫三種表格，上傳後由 `core.compose.dictionary` 讀出。表頭要剛好相符，順序與大小寫不限：

| 表 | 表頭 | 例子 |
|---|---|---|
| concept | `concept, label, label_en, category` | `c:pm, 預防保養, Preventive Maintenance, activity` |
| alias | `concept, text, lang, kind, primary` | `c:pm, PM, en, abbr, Y` |
| 關係 | `from, kind, to` | `c:pm, broader, c:maintenance` |

- plugin 自動把 `label` 與 `label_en` 加成 alias。alias 表只要寫縮寫與其他同義詞。
- 一段文字只屬於一個 concept 時，`primary` 自動是 true。
- 一段文字有多個意思時，在主要的那一列填 `Y`。例如 PM 也可能是專案經理。
- 表頭不相符的表不會被讀取，也沒有警告。

下列任一情況使整份詞條表被拒絕，並列出全部問題。上一版不變：

- concept 代號重複，或代號、`label` 是空的。
- alias 或關係指到不存在的 concept。
- `kind` 不是允許的值，或 alias 文字是空的。
- 同一段文字有多個 `primary`。
- `broader` 形成循環。

更新時，用新版檔案取代舊版，再 publish、加工與 release。

### 6.3 查詢時展開

agent 自己呼叫展開函式。MCP server 沒有同義詞選項。

```python
from kmp.dictionary import expand

async def call(tool, **args):            # 用你的 MCP 客戶端
    return (await session.call_tool(tool, args)).structuredContent

found = await expand(call, "dictionary-demo/dictionary", "預防保養")
# {"concepts": [...], "aliases": ["預防保養", "PM", ...]}
```

`expand` 做三步：

1. 在 `aliases` 找和查詢文字完全相同的列。有主要意思時只取主要意思。
2. 沿 `broader` 加入下位概念。`narrower=False` 關閉這一步。
3. 取出這些概念的主要 alias。清單的第一個是原查詢文字。

找不到時，結果只有原查詢文字。拿到 alias 之後，對每個 alias 執行一次 `select` 的 `contains`，或一次 `search`，再合併結果。`samples/dictionary/demo.py` 是完整的例子。

限制：

- 它比對整段查詢文字。它不會從一句話裡找出詞。
- 它分不出文件裡的 PM 是哪個意思。
- `contains` 找子字串，所以短的縮寫可能誤中其他字。
- 下位概念最多走 5 層、200 筆。超過時沒有警告。
- 展開後，關鍵字檢索的精確度可能降低。量測見 [07-measurements.md](07-measurements.md)。

自動在內容上標註概念的功能**未實作**。設計見 [`openspec/changes/ontology-dictionary/`](../../openspec/changes/ontology-dictionary/)。

## 7. 與校驗平台的交接

**狀態：HTTP API 已實作（D292）。套件檔案未實作。** 平台附一個使用同一組 API 的網頁。用法見 [`docs/interfaces/review-api.md`](../interfaces/review-api.md)。

另一個團隊的校驗平台用 API 接上。分工如下（D234）：

1. pipeline 完成後，校驗平台用 API 讀取紀錄、原檔的畫面與待確認的決定。
2. 校驗平台顯示源頭的紀錄，收集人的決定：`approve`、`reject`、`correct`，以及補上漏讀的內容。
3. 我們逐筆檢查，合格的才保存。然後再執行 pipeline，重做受影響的部分。
4. 決定都用在成品之後，才能 publish。

對平台工程師最重要的規則：

- 人改的是讀取的紀錄、事實、群與知識。整頁的紀錄與成品的紀錄由平台重新產生。
- `id`、`type` 與 `origin` 不能改。原始紀錄保留不變。
- 我們判斷舊決定能不能沿用（D288）。對不上的要由人確認，確認前不能 publish。
- 預設時，沒有人看過的內容仍會 publish，標成 `auto-passed`。資料提供者把審核政策設成 `all` 之後，平台拒絕 publish（D291）。

檔案欄位、沿用規則、錯誤格式與還沒定的事，以 [`docs/interfaces/validation-handoff.md`](../interfaces/validation-handoff.md) 為準。那一份交給外部的校驗團隊。

## 8. 上限

| 項目 | 上限 | 超過時 |
|---|---|---|
| `limit` | 100 筆，預設 20 | 回傳錯誤 |
| `top_k` | 50 筆，預設 5 | MCP 回傳錯誤。`access.query` 只取 50 筆 |
| `traverse` | 5 步、200 筆 | 步數超過是錯誤。筆數超過時帶 `truncated` |
| `read` 一次 | 100,000 字元 | 用 `offset` 讀下一段 |
| `files` | 50 筆 | 只列前面的。`files_count` 是有檔名的總數 |
| `based_on` | 1000 個 id | 只列前面的。`based_on_count` 是實際數量 |
| 檢索段落的索引文字 | 60,000 位元組 | 只索引前面的部分。內容仍完整 |
| 檢索段落的項目資料 | 65,536 位元組 | pipeline 的 part 使 publish 失敗。平台的 `rag_chunks` 少那一段 |
| 檢索段落的上游 id | 4096 個 | 同上 |
| `files` 的路徑 | 512 個字元 | publish 失敗 |

常數在 `packages/kmp-platform/src/kmp_platform/formats.py`。

## 9. 未實作

| 功能 | 影響 |
|---|---|
| MCP 的 grant 檢查、身分驗證、取用紀錄、HTTP | MCP 只能在本機使用 |
| 內容版本的候選與退回狀態 | 審核政策是 `none` 時，沒有人看過的內容也能 publish |
| 撤回 | 不能立刻停止取用已 release 的內容 |
| 清除舊版本 | 儲存只增加 |
| 換 model 後自動重做加工 | 要手動執行 `rebuild` |
| 多份 artifact 一起換版 | 每份各自 release。取用方可能短暫讀到不同批的內容 |
| grant 的申請、簽核與到期 | SDK 的 `kmp/access.py` 只有 `discover`、`request_grant`、`report` 的簽名 |
| ontology 標註、MCP 的 concept 選項 | 由 agent 自己展開同義詞 |

相關提案在 [`openspec/changes/access-four-formats/`](../../openspec/changes/access-four-formats/)、[`review-before-publish/`](../../openspec/changes/review-before-publish/) 與 [`record-access-usage/`](../../openspec/changes/record-access-usage/)。
