# GraphRAG 端到端示範：樣本 → pipeline → 五個部件 → MCP

| | |
|---|---|
| 狀態 | 可執行的示範（2026-12-10）；部件、`refs`、`follow` 等仍是提案，見 [`compose-guide-graphrag.md`](compose-guide-graphrag.md) |
| 讀者 | 想實際跑一次的 pipeline 提供者與平台開發者；想用 MCP 客戶端連上來看資料的取用方 |
| 程式 | [`samples/graphrag/e2e.py`](../../samples/graphrag/e2e.py)、`plugins/compose_graphrag/`、`packages/kmp-platform/src/kmp_platform/mcp_server.py`、`artifact.publish_parts` |
| 測試 | `tests/test_graphrag.py`（Compose 的單元測試；需要服務的端到端測試，連不到時略過） |

```text
sample-01.pptx ┐  extract_pptx → extract_blocks → densify_basic（頁單元，帶結構化表格）─┬─ core.compose.chunks  → passages（retrieval）
sample-02.pptx ┘          （都不呼叫 model）                                          └─ core.compose.graphrag → entities（graph）、attributes（rdb）、
                                                                                                                communities（retrieval）、sources（files）
artifact.publish_parts：引用與型別檢查 → 存內容快照（內容版本）
artifact.build：讀內容快照 → 每個部件寫進自己的位置 → control.artifact_build_parts 記「加工版本 → 部件 → 位置」
artifact.release：把 released 指標移到這個加工版本，取用方才讀得到
kmp_platform.mcp_server（stdio）：依登記解析「成品＋部件」→ formats 的固定查法
```

## 1. 怎麼跑

```text
docker compose -f deploy/compose.yaml up -d        # PostgreSQL、MinIO、Milvus（已在跑就略過）
uv sync                                             # 會裝上 MCP 的 Python SDK（mcp）
uv run python samples/graphrag/e2e.py               # 還沒建就先建（約 10 秒），再以 MCP 客戶端跑一輪查詢並印出
uv run python samples/graphrag/e2e.py clean         # 刪掉示範建的全部資料
```

也可以分開跑 `build`、`query`。`build` 建 data project `graphrag-demo`、上傳兩份樣本、跑完 pipeline、發佈並 release `graphrag-demo/graphrag`；重跑 `build` 時若已發佈就略過，要重建先 `clean`。同一支腳本也發佈 OKF 與 AAS 兩份成品（`graphrag-demo/okf`、`graphrag-demo/aas`）並各查一輪，見 [`okf-and-aas-artifacts.md`](okf-and-aas-artifacts.md)。它也發佈 Naive RAG 與 Hybrid Search RAG 兩份成品（`graphrag-demo/naive-rag`、`graphrag-demo/hybrid-rag`）。三種查法的比較由 `samples/graphrag/rag.py` 執行，見 [`naive-and-hybrid-rag-artifacts.md`](naive-and-hybrid-rag-artifacts.md)。它也跑通用 OKF Compose，發佈 `graphrag-demo/okf-graphrag`、`graphrag-demo/okf-aas`，見 [`generic-okf-compose.md`](generic-okf-compose.md)。連線設定照 `config.py` 的環境變數（`KMP_PG_DSN`、`KMP_S3_*`、`KMP_MILVUS_URI`）與預設值。

只用 `sample-01`、`sample-02`：`sample-03`、`sample-04` 是陷阱樣本，裡面的 `STYLE-46`、`MERGED-29` 等是測試標記，會被當成實體。

## 2. 用 MCP 客戶端連

Server 只走 stdio，由客戶端以子行程啟動，不開網路埠。**它沒有權限把關**（grant、取用紀錄、review 與撤回過濾都沒接上），能啟動它的人讀得到這台機器上所有已 release 的部件成品；只供本機示範。它只讀 release 過的版本。成品不存在與還沒有 release 時，回傳的訊息相同（D236）。

Claude Code：

```text
claude mcp add kmp-knowledge -- uv run --directory <repo 路徑> python -m kmp_platform.mcp_server
```

其他 MCP 客戶端（例如 `.mcp.json`、Claude Desktop 的設定檔）：

```json
{"mcpServers": {"kmp-knowledge": {"command": "uv",
  "args": ["run", "--directory", "<repo 路徑>", "python", "-m", "kmp_platform.mcp_server"]}}}
```

儲存不在預設位址時，在同一段設定加 `"env": {"KMP_PG_DSN": "…", "KMP_MILVUS_URI": "…"}`。`search` 要用向量查時，也要在這裡設定 `KMP_EMBED_URL`。沒有設定時只能用關鍵字查。

工具（請求都以 `artifact`（成品名，加 `@版本` 則鎖定）＋ `part`（部件名）指定；只有一個該型別的部件時 `part` 可省略）：

| 工具 | 型別 | 參數 |
|---|---|---|
| `discover` | — | `text`、`type`（選填） |
| `describe` | 全部 | `part`（選填，不給時列出全部部件的形狀） |
| `search` | retrieval | `text`、`top_k`（1–50）、`mode`（`keyword`、`vector`、`hybrid`）。不給 `mode` 時，要查的部件都有向量就用 `vector`，否則用 `keyword`（D264，見 [`naive-and-hybrid-rag-artifacts.md`](naive-and-hybrid-rag-artifacts.md) 第 5 節）。不給 `part` 時查 `rag_chunks`，沒有它的舊版本才查全部檢索索引部件。`vector`、`hybrid` 只用於有建向量的部件 |
| `select` | rdb | `table`、`columns`、`where`、`group_by`、`aggregate`、`order_by`、`limit`、`offset` |
| `list`、`read` | files | `prefix`、`limit`、`offset`；`path`、`offset` |
| `match`、`traverse` | graph | `kind`、`props`；`start`、`direction`、`edge_kinds`、`node_kinds`、`depth`（1–5） |
| `follow` | 全部 | `key`（在 `part` 中依鍵取），或 `item_id` 加 `to`（沿 `part` 中那一筆的 `refs` 走到 `to`） |
| `trace` | 全部 | `item_id`、`limit`、`offset`。不給 `part` 時找全部部件（D278，提案） |

`trace` 用於查出處，`follow` 用於走到同一份成品內的另一個部件。`trace` 的例子（合成資料）：

```json
{"status": "ok", "items": [{"item_id": "p_x/lot-1",
  "content": {"type": "core/row@0", "parts": ["attributes"],
    "sources": [{"source": "v_x", "filename": "手冊.pdf", "locators": [{"page": 3, "kind": "page"}], "locators_count": 1}], "sources_count": 1,
    "upstream": [{"id": "v_x/u-3", "type": "core/unit.page@0"}], "total": 1},
  "artifact": {"name": "demo-line/upkeep", "version": "2026-12-29.1-b1", "part": "attributes"}}]}
```

`total` 是上游的筆數。檔名讀自處理報告。成品沒有報告部件時沒有 `filename`，並多一個 `note` 說明原因。上游也發佈在同一份成品時，可以對它的 id 再呼叫一次 `trace`。

`match` 的第一頁沒有結果、或 `traverse` 找不到起點時，`items` 是空的，並多一個 `hint` 說明下一步（D275）。例如 `start` 只寫代號時，`hint` 列出相近的 key。`describe` 的每種節點有一個 key 的例子 `example_key`。部件的型別不符時，錯誤訊息列出該型別的部件。

不合規的請求回 `isError`，文字以 `bad_request:` 或 `not_found:` 開頭。Embedding 服務連不上時，明確指定 `vector`、`hybrid` 的 `search` 回 `unavailable:`。不給 `mode` 時改用關鍵字回答，並以 `mode_reason` 寫原因。

## 3. 從樣本導出了什麼

全部是 `core.compose.graphrag` 用規則從頁單元（`core/unit.page@0`）導出的，不呼叫 model；規則與鍵的格式寫在 `plugins/compose_graphrag/__init__.py` 開頭。

| 部件 | 筆數 | 規則 |
|---|---|---|
| `entities` | 18 個點（16 個實體、2 份文件）、43 條邊 | 實體：以連字號分段、同時含大寫字母與數字的代號（`EX-07`、`LT-24107`、`8D-2026-0412`；日期不算），種類由第一段查 `defaults.yaml` 的 `kinds`（`EX` → tool、`LT` → lot…）；另加 `terms` 列的詞（`O-ring`、`CH_PRESS`）。邊：`co_occurs`＝兩個實體出現在同一行（一句、一個項目符號或一列表格）。只在 `tables` 而不在頁文字的列也算（D276）；`mentioned_in`＝實體 → 文件 |
| `attributes` | 28 列、7 張表 | 頁單元的 `tables`（見下）的每個資料列一列。表頭相同（含順序）的表併成一張表 `tbl_<表頭的雜湊>`。每個表頭一欄：欄名是 `kmp.compose.column_names` 轉出的安全欄名，原表頭是欄的顯示名稱（`describe` 的 `label`）。另有 `source`、`page` 兩欄記出處 |
| `passages` | 19 段 | 內建切塊：一頁一段 |
| `communities` | 12 段 | 每頁一群：提到兩個以上實體的頁，拼一段摘要（實體清單加最多三行同時提到多個實體的原文），`refs` 指到那些點與文件點 |
| `sources` | 2 個檔 | 每份來源文件一個 `<來源 id>.md`：各頁文字依頁序串起來 |

點帶 `refs` 指到提到它的表格列（`attributes`，最多 200 列）與文件檔（`sources`）；文件點指到它的檔。

表格怎麼到 Compose：Compose 只讀得到上游最近一個有 plugin 的階段（Densify），讀不到 Extract 的表格節點。所以 `core.densify.basic`（0.5.0 起）在頁單元的 payload 多帶 `tables`。每張表帶三樣東西：

- `node`：哪一張表（Extract 的節點 id）。
- `headers`：表頭清單。多層表頭以「 / 」相連。
- `rows`：每個資料列各欄的值。合併儲存格的值放進它涵蓋的每一格。

出處是頁單元本身的位置。沒有表格的頁，payload 與之前相同。

```json
{"text": "受影響批號\n批號: LT-24091 | 日期: 10/02 | …",
 "tables": [{"node": "<Extract 表格節點的 id>", "headers": ["批號", "日期", "缺陷數", "良率", "處置"],
             "rows": [["LT-24091", "10/02", "51", "91.2%", "放行"], ["LT-24107", "10/09", "58", "88.5%", "重工"], …]}]}
```

欄名由 `kmp.compose.column_names` 轉出。同樣的表頭永遠得到同樣的欄名。規則：

- NFKC 之後取英數字小寫，以 `_` 相連：`Leak rate (mTorr/10 min) / W41` → `leak_rate_mtorr_10_min_w41`。
- 含英數以外的字時，加原表頭雜湊的前 6 碼：`批號` → `h_1efbb1`。
- 空表頭為 `col_<第幾欄>`。
- 不是字母開頭時加 `c_`：`8D No.` → `c_8d_no`。
- 撞名時加 `_2`、`_3`。

欄名仍要符合表格部件的欄名規則。顯示名稱可以是任何文字，平台存成欄的註解。每筆的 `support` 是它依據的頁單元。發佈時檢查每個 `refs` 的部件與鍵都存在，不合格整次不發佈、不建任何位置。

## 4. 實際輸出（節錄）

`uv run python samples/graphrag/e2e.py` 的輸出，每個工具一筆；長的內容以「…」截斷。來源版本 id 每次上傳都不同：多數節錄中 `v_19e3…` 是 `sample-01`、`v_7ade…` 是 `sample-02`；`describe`、表格的 `follow` 與 `select` 是表格改為真的欄之後重跑的，其中 `v_a9a3…` 是 `sample-01`、`v_9b1e…` 是 `sample-02`。

這次輸出早於 D235。現在的版本字串帶加工版本，例如 `2026-12-25.1-b1`。

```text
已發佈並 release graphrag-demo/graphrag@2026-12-10.1
  attributes（rdb）：dp_3591cf44de95_35be22b487
  communities（retrieval）：dp_3591cf44de95_294544c106
  entities（graph）：dp_3591cf44de95_f385d95fff
  passages（retrieval）：dp_3591cf44de95_855c6f36fd
  sources（files）：dp-3591cf44de95/artifacts/aa823b415e

>>> discover {}
{"status": "ok", "entries": [{"artifact": "graphrag-demo/graphrag", "version": "2026-12-10.1", "source_project": "graphrag-demo",
  "parts": [{"name": "attributes", "type": "rdb"}, {"name": "communities", "type": "retrieval"}, {"name": "entities", "type": "graph"},
            {"name": "passages", "type": "retrieval"}, {"name": "sources", "type": "files"}]}]}

>>> describe {"artifact": "graphrag-demo/graphrag"}
  {"content": {"parts": [{"name": "attributes", "type": "rdb", "tables": [{"table": "tbl_3ab82f58", "rows": 6, "columns": [{"name": "by", "type": "text", "label": "By"},
   {"name": "page", "type": "bigint"}, {"name": "time", "type": "text", "label": "Time"}, {"name": "event", "type": "text", "label": "Event"}, …]}, …,
   {"table": "tbl_55a617ae", "rows": 5, "columns": [{"name": "page", "type": "bigint"}, {"name": "source", "type": "text"},
   {"name": "h_1efbb1", "type": "text", "label": "批號"}, {"name": "h_62eb06", "type": "text", "label": "良率"}, …]}]},
   {"name": "communities", "type": "retrieval", "items": 12, "keys": ["key", "part", "refs"]}, {"name": "entities", "type": "graph", "node_kinds": […], …

>>> search {"artifact": "graphrag-demo/graphrag", "part": "communities", "text": "O-ring 更換週期", "top_k": 3}
  {"item_id": "p_3591cf44de95/a-f84591b6", "score": 3.3757, "content": {"key": "community:v_7adea0d429c0/p1", "part": "communities",
   "refs": [{"key": "alarm:ALM-2031", "part": "entities"}, {"key": "lot:LT-24107", "part": "entities"}, …],
   "text": "EX-07 CH-B Pressure OOC — RCA & CA Summary，涉及：tool EX-07、alarm ALM-2031、parameter CH_PRESS、lot LT-24107、part O-ring、…。
            同一行出現：「• 10/09 14:32 EX-07 CH-B 發生 CH_PRESS OOC（92 mTorr，UCL 85），FDC trigger ALM-2031」；…"}}

>>> follow {"artifact": "graphrag-demo/graphrag", "part": "communities", "item_id": "p_3591cf44de95/a-f84591b6", "to": "entities"}
  {"item_id": "p_3591cf44de95/a-9937a993", "content": {"key": "lot:LT-24107", "kind": "lot", "props": {"code": "LT-24107"}},
   "refs": [{"key": "v_19e3282f4e08/p4/r2", "part": "attributes"}, {"key": "v_7adea0d429c0/p1/r1", "part": "attributes"}, …]}
  …共 11 筆

>>> traverse {"artifact": "graphrag-demo/graphrag", "part": "entities", "start": "lot:LT-24107", "direction": "both"}
  {"item_id": "p_3591cf44de95/a-0fedc1a9", "depth": 1, "content": {"from": "lot:LT-24107", "to": "rule:R-117", "kind": "co_occurs", "props": {}},
   "locators": [{"kind": "slide", "page": 2, "source": "v_7adea0d429c0"}]}
  …共 13 筆

>>> follow {"artifact": "graphrag-demo/graphrag", "part": "entities", "item_id": "p_3591cf44de95/a-eb4398a3", "to": "attributes"}
  {"item_id": "p_3591cf44de95/a-e98b651e", "content": {"table": "tbl_4ee148b6", "values": {"lot": "LT-24107", "page": 1, "owner": "PIE Etch",
   "recipe": "PLY-ET-03", "source": "v_9b1e74877dde", "c_8d_no": "8D-2026-0412", "tool_ch": "EX-07 / B"}}, "locators": [{"kind": "slide", "page": 1, …}]}
  {"item_id": "p_3591cf44de95/a-d0f83fa6", "content": {"table": "tbl_55a617ae", "values": {"page": 4, "source": "v_a9a3a961b709", "h_1efbb1": "LT-24107",
   "h_62eb06": "88.5%", "h_b6fed9": "10/09", "h_d1843c": "58", "h_dccdc0": "重工"}}, "locators": [{"kind": "slide", "page": 4, "source": "v_a9a3a961b709"}]}
  …共 4 筆

>>> select {"artifact": "graphrag-demo/graphrag", "part": "attributes", "table": "tbl_55a617ae", "where": [["h_1efbb1", "contains", "LT-"]], "limit": 3}
  {"status": "ok", "next_offset": 3}
  {"content": {"table": "tbl_55a617ae", "values": {"page": 4, "source": "v_a9a3a961b709", "h_1efbb1": "LT-24091", "h_62eb06": "91.2%", "h_b6fed9": "10/02",
   "h_d1843c": "51", "h_dccdc0": "放行"}}, …}
  …共 3 筆

>>> match {"artifact": "graphrag-demo/graphrag", "part": "entities", "kind": "tool"}
  {"item_id": "p_3591cf44de95/a-8f1aa769", "content": {"key": "tool:EX-07", "kind": "tool", "props": {"code": "EX-07"}}, "refs": […]}
  …共 4 筆（EX-05、EX-06、EX-07、EX-08）

>>> search {"artifact": "graphrag-demo/graphrag", "part": "passages", "text": "leak rate", "top_k": 2}
  {"item_id": "p_3591cf44de95/a-0d1a1243", "score": 2.9484, "content": {"text": "Verification — Leak Rate / Defect / Yield\nPIE Etch Weekly | W45 | p.6\n…", "unit": "page"}}

>>> list {"artifact": "graphrag-demo/graphrag", "part": "sources"}
  {"item_id": "p_3591cf44de95/a-22bf8d50", "content": {"path": "v_19e3282f4e08.md", "media_type": "text/markdown", "size": 2341}}
  {"item_id": "p_3591cf44de95/a-e5469cd3", "content": {"path": "v_7adea0d429c0.md", "media_type": "text/markdown", "size": 10173}}

>>> read {"artifact": "graphrag-demo/graphrag", "part": "sources", "path": "v_19e3282f4e08.md"}
  {"content": {"path": "v_19e3282f4e08.md", "media_type": "text/markdown", "text": "# 蝕刻機台 EX-07 腔體壓力異常分析\n\n## 第 1 頁\n\n…", "offset": 0, "total": …}}

>>> select {"artifact": "graphrag-demo/graphrag", "part": "attributes", "table": "no_such_table"}
{"error": "Error executing tool select: bad_request: 沒有這個表：no_such_table"}
```

## 5. 目前的限制

- **平台端的限制**：MCP server 直接讀登記與儲存，不經 `access.query`，沒有權限把關（`hidden` 固定為空）。發佈是最小版本（`artifact.publish_parts`）：部件清單在呼叫時傳入，`artifact.drop` 是整個刪掉（給示範與測試清除用），composer 只記名稱。還缺的宣告表、同一快照的比對、待處理單位檢查、一起換版、purge、grant、取用紀錄、撤回過濾，見 [`artifact-management.md`](../artifact/artifact-management.md) 第 6 節。
- **實體是規則抽的**：只認代號形狀的字串與設定裡的詞，抽不到「腔體上蓋」這類一般名詞，也分不出 `EX-07` 與 `EX-07 / B`。關係只有「同一行出現」與「出現在哪份文件」，沒有方向與語意（例如「LT-24107 在 EX-07 上跑」）。
- **群組是每頁一群**：以「同一行出現」連起來的圖，在這兩份樣本上是一個大群加幾個孤點（批號各在表格的不同列），連通塊當群組沒有意義，所以改為每頁一群；摘要是拼接原文，不是 model 寫的。真正的 GraphRAG 要社群偵測（如 Leiden）加 model 摘要。
- **檔名用來源版本 id**：Compose 只讀得到頁單元，看不到來源檔名，所以 `sources` 的路徑與文件點都以 `v_…` 命名，標題取第一頁第一行。
- **表格只帶儲存格的文字**：Extract 記下的底色（「綠底」「紅底」這類狀態標示）沒有進 `tables`，表格部件裡看不到。值一律是文字，沒有轉成數字。
- **中文表頭的欄名是雜湊**：`h_1efbb1` 這種名字只能從 `describe` 的 `label` 對回原表頭；表名 `tbl_<雜湊>` 也沒有顯示名稱。
- 分頁用 `limit`／`offset`（提案是 cursor）；沒有 1 MB 回應上限與 10 秒時限。
