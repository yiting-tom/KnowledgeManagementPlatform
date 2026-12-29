# 用四種型別寫自己的 Compose：以 GraphRAG 為例

| | |
|---|---|
| 狀態 | 草稿（2026-12-10）。範例是平台實跑的 `core.compose.graphrag` |
| 讀者 | 要寫自己 Compose 的 pipeline 提供者（工程師） |
| 先讀 | [`pipeline-provider-quickstart.md`](pipeline-provider-quickstart.md)：範本、服務、註冊、Dagster、發佈、MCP 的整條路。本文只講 Compose 怎麼寫 |
| 範例程式 | [`plugins/compose_graphrag/`](../../plugins/compose_graphrag/)（Compose）、`packages/kmp-sdk/src/kmp/compose.py`（共用規則）、[`samples/graphrag/e2e.py`](../../samples/graphrag/e2e.py)（實跑）。`samples/graphrag/` 的其他檔是虛構資料的本機檢查器，見[該目錄的 README](../../samples/graphrag/README.md) |
| 依據 | `design-notes.html` D178；`openspec/changes/define-artifact-formats/`、`access-four-formats/`；[`artifact-management.md`](../artifact/artifact-management.md) 第 3、10 節；[`plugin-service-onboarding.md`](plugin-service-onboarding.md)；`spec/A1-contract-and-interfaces.md` 第 3、5、6 節 |

> **現在的狀態**
>
> - **已確認**（需求方 2026-12-10，D178）：成品是若干部件的組合。四種型別是部件的型別。同一型別可以有多個部件。grant 只到整份成品。部件之間可以互相引用，發佈時平台檢查，不合格整次不上架。不做成品樣板。
> - **提案，待確認**：部件清單的形狀、三個保留鍵 `part`／`refs`／`key`、紀錄怎麼對到部件、位置的命名、`follow` 查法。本文標 **【提案】** 的地方都屬這類，可能改。平台的最小版本已照這些提案實作，所以範例跑得起來。
> - 平台端做到哪裡、還缺什麼，見 [`artifact-management.md`](../artifact/artifact-management.md) 第 6 節。
>
> Compose 本身的寫法（`run` 回傳 `type`、`payload`、`support`）是現行契約，不因部件而改。改的只是 payload 裡要多放什麼。

---

## 1. 你要做出什麼

一份 GraphRAG 成品由 5 個部件組成。這是平台以 `sample-01.pptx`、`sample-02.pptx` 實跑的結果（[`graphrag-end-to-end.md`](graphrag-end-to-end.md) 第 3 節）：

```text
                               成品 graphrag-demo/graphrag（一個名稱、一次 grant、一起換版）
 ┌───────────────────┬───────────────────┬───────────────────┬───────────────────┬───────────────────┐
 │ entities  關係圖   │ attributes 表格    │ passages 檢索索引  │ communities 檢索索引│ sources 檔案目錄   │
 │ 實體與文件的點、   │ 頁裡的表格列       │ 一頁一段           │ 每頁一段摘要        │ 每份文件一個       │
 │ co_occurs 等邊     │ 7 張表、28 列      │ 19 段              │ 12 段               │ Markdown 檔        │
 │ ← GraphRAG Compose │ ← GraphRAG Compose │ ← 內建切塊         │ ← GraphRAG Compose  │ ← GraphRAG Compose │
 └──────┬──────▲─────┴─────────▲─────────┴───────────────────┴─────────┬─────────┴─────────▲─────────┘
        │      └──── refs（摘要指到點）──────────────────────────────────┘                   │
        ├── refs（點指到列）──▶ attributes                                                    │
        └── refs（點指到檔）─────────────────────────────────────────────────────────────────┘
```

四種型別各適合放什麼：

| 我的資料像什麼 | 用哪種型別（`type`） | 紀錄類型 | 取用方能怎麼查 |
|---|---|---|---|
| 一段段文字，要用一句話找相關的 | 檢索索引（`retrieval`） | `core/chunk@0` | `search`（相似度與關鍵字）；【提案】`follow` 以鍵找 |
| 一列列有固定欄位的資料，要下條件、分組統計 | 表格（`rdb`） | `core/row@0` | `select`（篩選、分組、聚合，不能 join） |
| 一份份完整的文件，要像資料夾一樣一層層翻 | 檔案目錄（`files`） | `core/file@0` | `list`、`read` |
| 東西與東西之間的關係，要從一點往外找 | 關係圖（`graph`） | `core/graph.node@0`、`core/graph.edge@0` | `match`、`traverse`（最多 5 層） |
| 以上任一種，都可以 | | | `describe`（看形狀）；【提案】`follow`（沿引用走） |

查法只有這幾種固定的（D166，已確認）。取用方不能下任意 SQL 或圖查詢。選型別時先想「取用方會怎麼問」，不要先想「我的資料原本存成什麼」。

## 2. 輸入長什麼樣

Compose 的處理單位是整個 project（`unit_of_work: project`）。它每次收到 project 內全部現行的上游紀錄。GraphRAG Compose 讀頁單元（`core/unit.page@0`），由 `core.densify.basic` 一頁產生一筆。頁單元的 payload 有兩樣東西：

- `text`：這一頁的文字。
- `tables`（`core.densify.basic` 0.5.0 起）：這一頁的結構化表格。每張表帶 `node`（Extract 的表格節點）、`headers`（表頭）、`rows`（各列的值）。沒有表格的頁沒有這個鍵。

形狀與實例見 [`graphrag-end-to-end.md`](graphrag-end-to-end.md) 第 3 節。

Compose 讀不到 Extract 的節點，只讀得到上游最近一個有 plugin 的階段（Densify）。所以表格要由 Densify 帶過來。你要用到的欄位只有 `id`、`version.rev`（寫 `support` 用）、`payload` 與 `lineage.locators`（出處）。`kmp.compose` 的 `where(r)` 回傳（來源版本 id, 頁），`documents(pages)` 把頁單元依文件與頁序排好，並取每份文件的標題。

## 3. 第一步：設計部件

先列出部件清單：每個部件一個名稱、一種型別、由哪個 Compose 產生。**【提案】** 部件清單的形狀，平台實跑用的是這份（[`samples/graphrag/e2e.py`](../../samples/graphrag/e2e.py) 的 `PARTS`）：

```python
PARTS = [
    {"name": "entities",    "type": "graph",     "composer": "core.compose.graphrag"},
    {"name": "attributes",  "type": "rdb",       "composer": "core.compose.graphrag"},
    {"name": "passages",    "type": "retrieval", "composer": "core.compose.chunks"},
    {"name": "communities", "type": "retrieval", "composer": "core.compose.graphrag", "label": "communities"},
    {"name": "sources",     "type": "files",     "composer": "core.compose.graphrag"},
]
```

平台目前沒有宣告表。部件清單在發佈時直接傳給 `artifact.publish_parts(project, 成品名, PARTS)`。發佈存內容版本，`artifact.build(成品名)` 再從它寫出各部件的位置（D235）。架成服務時，`composer` 是服務的名稱（例如 `graphrag.compose.graphrag`）。

設計時要決定的事：

| 要決定 | 規則 | 狀態 |
|---|---|---|
| 需要幾個部件、各是什麼型別 | 從取用方的問法反推（第 1 節的表） | 已確認：同型別可以有多個 |
| 部件名 | `^[a-z][a-z0-9_]{0,23}$`，成品內不重複 | 【提案】Q17 |
| 每個部件由哪個 Compose 產生 | 可以混用：`passages` 用內建切塊，其餘用自己的 | 【提案】Q15 |
| 要不要 `label` | 同一個 Compose 要餵**兩個同型別**的部件時，至少一個要有 `label`。紀錄以 payload 的 `part` 帶同一個標籤 | 【提案】Q6 |
| 誰能拿 | 整份成品一次 grant。要給不同對象不同範圍，就拆成兩份成品 | 已確認 |

本例 `passages` 與 `communities` 都是檢索索引，但來自不同 Compose，其實不帶 `label` 也分得開。`communities` 仍帶 `label`，免得日後 GraphRAG Compose 也產生一般段落時混進來。建議 `label` 直接取與部件名相同的字，免得 `part` 這個字在不同地方指不同東西（見第 10 節）。

平台怎麼選紀錄（`artifact._select`，【提案】define-artifact-formats design 2）：取 `composer` 現行產生、`active`、屬於該型別的紀錄。部件宣告了 `label` 時，只取 payload 的 `part` 等於它的。沒有 `label` 時，只取不帶 `part` 的。兩個部件的（composer、型別、`label`）相同時，發佈被拒。

## 4. 第二步：寫 Compose

完整程式在 [`plugins/compose_graphrag/__init__.py`](../../plugins/compose_graphrag/__init__.py)。全部用規則，不呼叫 model。下面的程式碼是節錄，省略了超過上限時的處理（4.5 節）。`compose(inputs, cfg)` 回傳 `Draft(type, payload, support)` 的清單，`run` 把它包成 `StageResult`。

每一筆都要帶 **`support`**：依據哪幾筆上游紀錄（`{"id", "rev"}`）。這不能省：

- 平台由它算出處（`locators`、`lineage`、`lineage_ids`），取用方靠它引用原文。
- 撤回一份文件時，平台靠 `lineage_ids` 把依據它的資料濾掉。
- `support` 是空的紀錄不提交（A1 3.1）。

```python
sup = lambda r: {"id": r["id"], "rev": r["version"]["rev"]}   # support 的一項：依據哪一筆上游紀錄
```

另外兩條框架規則會影響寫法（A1 第 3 節）：

- **交代**（3.2）：每筆輸入要嘛被某筆輸出的 `support` 用到，要嘛列進 `dropped` 並寫理由。GraphRAG Compose 把每一頁都放進 `sources` 的檔案，所以沒有要列進 `dropped` 的輸入。
- **數字**（3.3）：payload 裡的數字必須出現在它 `support` 所指的輸入中，否則記 warning。摘要裡不要自己算「共 2 台」這種數，除非那個數字出現在依據裡。

實體由 `kmp.compose.entities` 以規則找出：

- 代號：以連字號分段、同時含大寫字母與數字的字串（`EX-07`、`LT-24107`、`8D-2026-0412`）。日期沒有字母，不算。
- 種類：代號的第一段查設定 `kinds`（`EX` → tool、`LT` → lot）。查不到時為 `code`。
- 設定 `terms` 列的詞（`O-ring`、`CH_PRESS`），不分大小寫。

實體從兩處找：頁單元的 `text` 與 `tables` 的每一列（D276）。試算表的清單在 `text` 只留前段，其餘的列只在 `tables`。一列先寫成「表頭: 值 | 表頭: 值」再找，和 `text` 裡的寫法相同。

`kinds` 與 `terms` 寫在 [`defaults.yaml`](../../plugins/compose_graphrag/defaults.yaml)。它們是 pipeline 提供者對自己文件的了解，換一批文件時要改。

### 4.1 關係圖：點與邊（`entities`）

- 點：`core/graph.node@0`，`key`（同一部件內用來連邊與被引用的名字）、`kind`（種類）、`props`（屬性，選填）。
- 邊：`core/graph.edge@0`，`from`、`to` 是點的 `key`，加 `kind`、`props`。邊不能帶 `refs`。
- `key` 要穩定、可預測，取用方會拿它來查。本例用「種類:代號」（`lot:LT-24107`、`tool:EX-07`），文件點用 `doc:<來源 id>`。兩種東西的代號撞名也分得開。
- 同一個 `key` 可以有多筆點（例如每份文件各一筆），平台不合併 `props`（D167）。本例把提到同一個實體的各頁合成一筆點，`support` 列出全部依據。取捨見第 10 節。
- 邊有兩種：`co_occurs`（兩個實體出現在同一行或表格的同一列）、`mentioned_in`（實體 → 文件）。

```python
    for key, n in sorted(nodes.items()):
        refs = [{"part": "attributes", "key": k} for k in sorted(n["rows"])] + [{"part": "sources", "key": f"{d}.md"} for d in sorted(n["docs"])]
        out.append(Draft("core/graph.node@0", {"key": key, "kind": n["kind"], "props": {"code": n["code"]}, "refs": refs},
                         list(n["support"].values())))
```

實跑產生的一個點（取自 MCP 的回傳，`refs` 節錄）：

```json
{"key": "lot:LT-24107", "kind": "lot", "props": {"code": "LT-24107"},
 "refs": [{"key": "v_19e3282f4e08/p4/r2", "part": "attributes"}, {"key": "v_7adea0d429c0/p1/r1", "part": "attributes"}, …]}
```

### 4.2 表格：列（`attributes`）

- `core/row@0`：`table`（表名）、`values`（這一列的欄與值）、選填的 `labels`（欄的顯示名稱）。表名與欄名只能是小寫英數與底線、字母開頭、最長 48 字。表名不能叫 `items`，欄名不能叫 `rid`。
- **同一表同一欄的值型別要一致**（字串、整數、小數、布林、物件或陣列）。平台由值推出欄的型別，不幫你轉。有一列寫成字串 `"2021"`、其他列是整數 `2021`，整次發佈被拒。GraphRAG Compose 的值一律是文字。
- **【提案】** 要被別的部件指到的列，帶 `key`。`key` 不是欄位，`select` 不能用它當條件。

GraphRAG Compose 的做法：

- 表頭相同（含順序）的表併成一張表，表名是 `tbl_<表頭的雜湊>`。
- 欄名由 `kmp.compose.column_names` 從原表頭轉出：英數字小寫以 `_` 相連，含中文時加雜湊（`批號` → `h_1efbb1`）。完整規則見 [`graphrag-end-to-end.md`](graphrag-end-to-end.md) 第 3 節。
- 原表頭放進 `labels`，平台存成欄的註解，`describe` 回傳為 `label`。
- 每張表另有 `source`、`page` 兩欄記出處。
- 列的 `key` 是 `<來源 id>/p<頁>/r<序>`。

```python
        for t in tables(r):
            cols = column_names(t["headers"], FIXED)
            for values in t["rows"]:
                nrow += 1
                row_key = f"{src}/p{page}/r{nrow}"
                values = [v if v is None or isinstance(v, str) else str(v) for v in values]
                rows.append((row_key, table_name(t["headers"]), dict(zip(FIXED, (src, page))) | dict(zip(cols, values)),
                             dict(zip(cols, t["headers"])), r))
```

實跑產生的一列（取自 MCP 的回傳）：

```json
{"table": "tbl_55a617ae", "values": {"page": 4, "source": "v_a9a3a961b709", "h_1efbb1": "LT-24107",
 "h_62eb06": "88.5%", "h_b6fed9": "10/09", "h_d1843c": "58", "h_dccdc0": "重工"}}
```

### 4.3 檢索索引：段落（`passages`、`communities`）

- `core/chunk@0`：`text` 必填。其他鍵原樣附在取用結果的 `content` 上。
- `passages` 由內建的 `core.compose.chunks` 產生：一個上游單元一段，只有 `{text, unit}`。你不必寫。本例的上游是頁單元，所以一頁一段。
- `communities` 由 GraphRAG Compose 產生：提到兩個以上實體的頁，拼一段摘要（實體清單加最多三行同時提到多個實體的原文），不呼叫 model。**【提案】** 因為部件宣告了 `label`，每筆帶 `"part": "communities"`。要被指到就帶 `key`（`community:<來源 id>/p<頁>`）。

```python
        out.append(Draft("core/chunk@0", {"part": "communities", "key": f"community:{src}/p{page}", "text": text,
                                          "refs": [{"part": "entities", "key": k} for k in sorted(shown)] + [{"part": "entities", "key": f"doc:{src}"}]},
                         [sup(r)]))
```

摘要的 `support` 是那一頁的頁單元。

### 4.4 檔案目錄：檔案（`sources`）

- `core/file@0`：`path`、`media_type`，`text` 與 `asset` 二擇一。同一部件內 `path` 不重複。
- GraphRAG Compose 為每份來源文件產生一個 `<來源 id>.md`：各頁文字依頁序串起來。Compose 看不到來源檔名，所以路徑用來源版本 id，標題取第一頁第一行。

### 4.5 資料很多時的上限

檢索索引一筆的 `meta` 上限是 65,536 位元組。超過時整次發佈失敗。關係圖沒有這種上限，但是太長的 `refs` 會讓取用方的一次回應很大。GraphRAG Compose 用固定的規則截斷，並記 warning 級的 check（D276）：

| 對象 | 上限 | 取哪些 | check |
|---|---|---|---|
| 一行或一列用來建 `co_occurs` 的實體 | 50 個 | 依鍵排序的前 50 個。其餘的實體仍有點與 `mentioned_in` | `graph_pairs_truncated` |
| 一個點指到的表格列 | 200 列 | 依文件、頁、列的順序。點的 `props` 另有 `rows_truncated: true`。全部的列用 `select` 查 | `graph_row_refs_truncated` |
| 一段摘要列的實體 | 30,000 位元組（文字加 `refs`） | 依出現的順序。摘要的文字寫明只列前面的 | `graph_community_truncated` |
| 摘要引用的標題與每一行 | 1,000 字 | 開頭，結尾是「…」 | 沒有 |

## 5. 第三步：接上連結

**【提案】** 一筆紀錄要指到同一份成品中另一個部件的某一筆，就在 payload 最上層寫 `refs`：

```json
"refs": [{"part": "<部件名>", "key": "<目標的鍵>"}]
```

目標的鍵依型別而定：

| 目標部件的型別 | 鍵是 |
|---|---|
| 關係圖 | 點的 `key` |
| 表格 | 列的 `key` |
| 檔案目錄 | 檔案的 `path` |
| 檢索索引 | 段落的 `key` |

本例有三種連結：

- 點 → 列：實體指到提到它的表格列（`attributes`）。只有儲存格的值裡的實體指到那一列，表頭裡的不指。
- 點 → 檔：實體與文件點指到它所在文件的檔（`sources`）。
- 摘要 → 點：每段摘要指到那一頁的全部實體與文件點（`entities`）。

常見錯誤：

| 錯誤 | 結果 | 怎麼避免 |
|---|---|---|
| 指到不存在的鍵（打錯字、那一列這次沒產生） | 整次發佈被拒 | 引用的兩端由同一個 Compose 產生，寫 `refs` 前先確認目標已經在這次的輸出裡 |
| `part` 寫成另一份成品的部件名 | 整次發佈被拒。【提案】不能跨成品引用（Q10） | 只指同一份成品宣告中的部件 |
| 用平台配發的 id（`rid`）當鍵 | 做不到：id 在提交時才配發，Compose 回傳時拿不到 | 用你自己給的 `key`／`path` |
| 指到內建切塊產生的 `passages` | 做不到：它的段落沒有 `key`（Q20） | 需要被指到的段落由你的 Compose 自己產生 |
| 指到另一個 Compose 產生的部件 | 能寫，但對方的輸出變了（例如來源被撤回）你的引用就懸空，下次發佈被拒（Q21） | 能由同一個 Compose 產生兩端就由同一個產生 |

## 6. 第四步：自己先檢查

發佈時平台查下列各項。條件出自提案 `define-artifact-formats` design 2、7、13 與其 spec。

**宣告時**【提案】（`artifact.publish_parts` 已做）

1. 部件名合規則、成品內不重複。型別是四種之一。`label` 合規則。
2. 兩個部件的（Compose、型別、`label`）不能相同，否則分不開。

**提交時（逐筆，不合格的那一筆不提交）**

3. `support` 不能是空的（A1 3.1，現行）。
4. payload 最上層不能有位置鍵（`page`、`bbox`、`region`、`shape_id`、`locator`。現行）。
5. 各型別的必填欄位：段落有 `text`。列的表名、欄名合規則。檔案的 `path` 合規則、有 `media_type`、`text` 與 `asset` 二擇一。點有 `key`、`kind`。邊有 `from`、`to`、`kind`（提案 design 2）。
6. 【提案】保留鍵的形狀：`part` 是字串。`key` 是非空字串。`refs` 是 `[{part, key}]`。邊不帶 `refs`。

5 與 6 寫在 `kmp.types` 的 payload schema，框架在提交前驗證。

**發佈時（跨筆，任一不合格整次不上架；`artifact.publish_parts` 與 `formats` 已做）**

7. 表格：同一表同一欄的值型別一致。同一欄的顯示名稱一致。
8. 檔案目錄：同一部件內 `path` 不重複。
9. 關係圖：每條邊的兩端都有同 `key` 的點。
10. 部件間引用（已確認要檢查。條件為【提案】）：`refs` 的 `part` 在這次的部件清單中，而且該部件這次要發佈的紀錄中至少一筆是這個鍵。鍵可以重複，不檢查唯一。

圖部件沒有節點時，平台照常發佈，但會警告（D277）。`publish_parts` 用 Python 的 `warnings` 顯示，`artifact.notes(<名稱>@<版本>)` 也有同一句。有邊而沒有節點時，第 9 項不過，整次拒絕。

紀錄的 `part` 標籤對不到任何部件時，它不會被發佈，平台也不報錯。提案沒有規定這一點（第 10 節）。

在本機先跑：

- `tests/test_graphrag.py`：GraphRAG Compose 的單元測試，不需要任何服務。
- `uv run python samples/graphrag/e2e.py`：在本機的 PostgreSQL、MinIO、Milvus 上建成品，再以 MCP 查一輪（[`graphrag-end-to-end.md`](graphrag-end-to-end.md) 第 1 節）。

引用不合格時，發佈整次被拒，訊息列出每一個壞的引用：

```text
部件間引用不存在，整次不發佈：
<部件> 的 <紀錄 id> 指到 <部件> 的 <鍵>：沒有這個鍵
```

只想檢查規則、不想起儲存服務時，[`samples/graphrag/check_parts.py`](../../samples/graphrag/check_parts.py) 是只用標準函式庫的本機檢查器。它用虛構的資料示範，用法見 [`samples/graphrag/README.md`](../../samples/graphrag/README.md)。

## 7. 發佈之後存成什麼樣

每個部件一個位置（【提案】Q17）。`rid`、`lineage_ids` 等必備欄位由平台填，Compose 設定不了。實跑的位置：

```text
attributes（rdb）：dp_3591cf44de95_35be22b487
communities（retrieval）：dp_3591cf44de95_294544c106
entities（graph）：dp_3591cf44de95_f385d95fff
passages（retrieval）：dp_3591cf44de95_855c6f36fd
sources（files）：dp-3591cf44de95/artifacts/aa823b415e
```

名稱是 `dp_<project key>_<步驟的鍵前 10 碼>`。步驟的鍵是成品名、部件、內容、程式版本與 embedding model 的雜湊。檔案目錄是 `dp-<project key>/artifacts/<同樣的雜湊>`。`control.artifact_build_parts` 記「成品 → 加工版本 → 部件 → 位置」。

| 型別 | 儲存 | 位置裡有什麼 |
|---|---|---|
| 關係圖 | PostgreSQL schema | `items`（每筆的必備欄位、`key`、`refs`）、`nodes`、`edges` |
| 表格 | PostgreSQL schema | `items`、每張表一個 `t_<表名>`（原表頭存成欄的註解） |
| 檢索索引 | Milvus collection | 每段的文字、關鍵字索引、必備欄位。有設定 embedding 服務時加上向量索引 |
| 檔案目錄 | MinIO 的前綴 | 每個檔一個物件，加 `index.json`（每檔的必備欄位、`key`＝`path`、`refs`） |

`lineage_ids` 含該筆的 `rid`、沿 `support` 走到的上游紀錄與來源文件版本。撤回任一份來源時，凡 `lineage_ids` 含它的資料在查詢時都要被濾掉。查詢端已能接受已撤回的 id，但撤回過濾還沒有接上。資料關係見 [`data-model.md`](../data-model/data-model.md) 與 ER 圖 [`er-4-artifact-formats.png`](../data-model/er/er-4-artifact-formats.png)。

## 8. 取用方怎麼用

發佈並做出加工版本之後，取用方還讀不到。資料提供者呼叫 `artifact.release(成品名, 版本, by=...)` 選擇一個加工版本，取用方才讀得到（D236）。

取用方的 agent 用 MCP 查：先 `discover` 列出成品與部件，`describe` 看形狀，再用該型別的查法，`follow` 沿 `refs` 走到另一個部件。一次典型的 GraphRAG 查詢是 `search`（找摘要）→ `follow`（到點）→ `traverse`（沿邊往外）→ `follow` 或 `select`（到表格列）。每步是一次獨立的請求。依設計，每步各走完整的關卡（身分、grant、版本、撤回過濾），各留一筆取用紀錄。現在的 MCP server 沒有這些關卡。工具清單與實際的請求、回傳見 [`graphrag-end-to-end.md`](graphrag-end-to-end.md) 第 2、4 節。

取用方不知道「GraphRAG」這個名字（不做樣板，已確認）。它先以 `describe` 看這份成品有哪些部件與形狀，再決定怎麼查。

## 9. 換成你的案例

同一套四步（設計部件 → 寫 Compose → 接上連結 → 先檢查）套到另外兩個組合。兩個都在平台上實跑，見 [`okf-and-aas-artifacts.md`](okf-and-aas-artifacts.md)：

| 成品 | 部件 |
|---|---|
| OKF | `bundle`（檔案目錄）、`links`（關係圖）、`search`（檢索索引）、`catalog`（表格） |
| AAS | `structure`（關係圖）、`properties`（表格）、`documents`（檔案目錄）、`descriptions`（檢索索引） |

**一般問答 = 一個檢索索引**。不必寫 Compose，內建切塊就夠：

```python
QA_PARTS = [{"name": "passages", "type": "retrieval", "composer": "core.compose.chunks"}]
```

現行的 `<project>/chunks` 就是這種成品（【提案】Q18）。

## 10. 檢查清單與常見問題

**交出去之前**

- [ ] 部件清單：每個部件的名稱、型別、Compose。同一個 Compose 餵兩個同型別部件時有 `label`。
- [ ] 每筆都有 `support`，而且只指向這次的輸入。沒用到的輸入列進 `dropped`。
- [ ] 表格：表名、欄名是小寫英數。同一欄的值型別一致。
- [ ] 關係圖：每條邊的兩端都有點。`key` 穩定、可預測。
- [ ] 帶 `part` 的紀錄，標籤與宣告的 `label` 一字不差。
- [ ] 每個 `refs` 指到的鍵，這次的輸出裡真的有。
- [ ] payload 沒有頁碼、座標。摘要裡沒有依據中找不到的數字。
- [ ] 單元測試與 `e2e.py` 式的本機發佈沒有錯誤。

**常見問題**

- **一個點要合成一筆，還是每份文件各一筆？** 兩種都合法（同一個 `key` 可以有多筆）。差別在撤回：撤回是「`lineage_ids` 與已撤回的 id 有交集就整筆濾掉」。所以合成一筆時，撤回其中任一份文件，這個點整筆看不到，連到它的邊與引用也跟著被濾掉。每份文件各一筆時只少掉那一筆。本例為了簡單合成一筆。資料常被撤回的話，建議每份來源各產生一筆。
- **為什麼 `passages` 不能被指到？** 內建切塊只輸出 `{text, unit}`，沒有 `key`（Q20）。段落與實體的關聯可以經出處找：兩者的 `lineage` 指向同一個上游單元，用 `trace` 查得到。
- **`part` 到底是什麼？** 在紀錄的 payload 裡，`part` 是**標籤**（對到部件宣告的 `label`）。在 `refs` 裡與取用請求、回傳的 `artifact.part` 中，`part` 是**部件名**。標籤與部件名取同一個字最不容易出錯。
- **可以讓一份文件撤回後，引用自動消失嗎？** 依設計，取用時目標看不到的引用從回傳中拿掉（【提案】Q9）。但下次發佈時若你的 Compose 還寫著指向已不存在的鍵，整次發佈被拒（Q21）。在 Compose 裡只對這次真的產生的目標寫 `refs`，就不會發生。
- **要給不同團隊不同範圍？** 拆成兩份成品，各自宣告部件、各自 grant（已確認）。同一批紀錄可以被兩份成品的部件選到（【提案】Q7）。
- **一次 GraphRAG 查詢要四趟，會不會慢？** 會。依設計每趟各有 10 秒時限、各留一筆紀錄。這是只開固定查法的取捨（Q23）。

**還在待確認的規則**（題號見 [`design-notes.html` 第 12 節「D178 的待確認點」](../../design-notes.html#s12-d178)）

| 規則 | 題號 |
|---|---|
| 同一 project 的多份成品是否一起發佈、同一快照 | Q5 |
| 紀錄怎麼對到部件：`label` 與 payload 的 `part` | Q6 |
| 同一筆紀錄能否進多個部件或多份成品 | Q7 |
| 引用的表示法 `refs: [{part, key}]`、各型別的鍵、表格列與段落的 `key` | Q8 |
| 被引用者撤回後，回傳時拿掉引用 | Q9 |
| 不能跨成品引用 | Q10 |
| 取用時沿引用走的 `follow` 查法 | Q11 |
| `discover` 是否列出部件名與型別 | Q12 |
| 部件清單能否在版本之間改變 | Q13 |
| 一份成品的部件可來自不同 Compose | Q15 |
| 沒有資料的部件能否發佈 | Q16 |
| 部件名規則、每個部件一個位置的命名 | Q17 |
| 內建切塊不產生 `key`、`refs` | Q20 |
| 撤回使引用檢查擋下發佈。是否提供只檢查不寫入的預檢 | Q21 |
| 一次查詢多趟的取用紀錄怎麼串起來 | Q23 |
