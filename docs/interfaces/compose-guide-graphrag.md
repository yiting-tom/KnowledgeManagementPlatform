# 用四種基本型別寫自己的 Compose：以 GraphRAG 為例

| | |
|---|---|
| 狀態 | 草稿（2026-12-10） |
| 讀者 | 要寫自己 Compose 的資料負責人團隊（工程師） |
| 可執行的範例 | [`samples/graphrag/`](../../samples/graphrag/)：`python3 samples/graphrag/demo.py` |
| 依據 | `design-notes.html` D178；[`composite-artifact-impact.md`](../artifact/composite-artifact-impact.md)；`openspec/changes/define-artifact-formats/`、`access-four-formats/`；[`artifact-management.md`](../artifact/artifact-management.md) 第 3、10 節；[`plugin-service-onboarding.md`](plugin-service-onboarding.md)；`spec/A1-contract-and-interfaces.md` 第 3、5、6 節 |

> **先講清楚現在的狀態。**
>
> - **已確認、未實作**（需求方 2026-12-10）：成品（artifact）是若干**部件**的組合，四種基本型別是部件的型別；同一型別可以有多個部件；取用許可只到整份成品；部件之間可以互相引用，發佈時平台檢查，不合格整次不上架；不做成品樣板。
> - **提案，待確認**：宣告的形狀 `artifact.define(..., parts=[...])`、三個保留鍵 `part`／`refs`／`key`、紀錄怎麼對到部件、每個部件一個位置的命名、`follow` 查法等細節。本文標 **【提案】** 的地方都屬這類，可能改。
> - **現行平台只會發佈一個檢索索引**（`<project>/chunks`）。部件的宣告、發佈、查詢都還不能實際跑。
>
> 所以這份教學講的是「照目前的設計，Compose 該怎麼寫」。Compose 本身的寫法（`run` 回傳 `type`、`payload`、`support`）是現行契約，不會因為部件而改；改的只是 payload 裡要多放什麼。範例程式可以在本機跑，它在本機做提案中的檢查，並模擬發佈與取用的結果。

---

## 1. 你要做出什麼

一份 GraphRAG 成品 `demo-fab/graphrag` 由四個部件組成：

```text
                      成品 demo-fab/graphrag（一個名稱、一次授權、一起換版）
 ┌──────────────────────┬──────────────────────┬──────────────────────┬──────────────────────┐
 │ entities   關係圖     │ attributes  表格      │ passages   檢索索引   │ communities 檢索索引  │
 │ 機台、零件與 uses 邊  │ 表 tools：型號、區域  │ 原文的每一句          │ 每一群的摘要          │
 │ ← 你的 Compose        │ ← 你的 Compose        │ ← 內建切塊            │ ← 你的 Compose        │
 └──────────▲───────────┴──────────▲───────────┴──────────────────────┴──────────┬───────────┘
            │  tool:T-01 ──refs──▶ T-01                                          │
            └──────────────────────────────── refs（摘要指到點）─────────────────┘
```

四種型別各適合放什麼：

| 我的資料像什麼 | 用哪種型別（`type`） | 紀錄類型 | 取用方能怎麼查 |
|---|---|---|---|
| 一段段文字，要用一句話找相關的 | 檢索索引（`retrieval`） | `core/chunk@0` | `search`（相似度與關鍵字）；【提案】`follow` 以鍵找 |
| 一列列有固定欄位的資料，要下條件、分組統計 | 表格（`rdb`） | `core/row@0` | `select`（篩選、分組、聚合，不能 join） |
| 一份份完整的文件，要像資料夾一樣一層層翻 | 檔案目錄（`files`） | `core/file@0` | `list`、`read` |
| 東西與東西之間的關係，要從一點往外找 | 關係圖（`graph`） | `core/graph.node@0`、`core/graph.edge@0` | `match`、`traverse`（最多 5 層） |
| 以上任一種，都可以 | | | `describe`（看形狀）；【提案】`follow`（沿引用走） |

查法只有這幾種固定的（D166，已確認），取用方不能下任意 SQL 或圖查詢。選型別時先想「取用方會怎麼問」，而不是「我的資料原本存成什麼」。

## 2. 輸入長什麼樣

Compose 的處理單位是整個 project（`unit_of_work: project`），每次收到 project 內全部現行的上游紀錄。範例的輸入在 [`upstream.json`](../../samples/graphrag/upstream.json)：三份虛構文件經 Densify 拆成的 13 筆原子事實（`core/unit.fact@0`）。前 3 筆是「機台清單」表格逐列拆出來的（`origin: program`），其餘是一句一件事的事實。

```json
{"id": "v_000000000d01/u-000000a1", "type": "core/unit.fact@0", "payload": {"origin": "program", "text": "機台清單：機台編號：T-01；型號：DEMO-X；區域：示範區 A；啟用年份：2021", "topic": "機台清單"}, "version": {"rev": 1}, "state": "active", "lineage": {"locators": [{"source": "v_000000000d01", "page": 1}]}}
{"id": "v_000000000d02/u-000000b1", "type": "core/unit.fact@0", "payload": {"origin": "model", "text": "T-01 更換了零件 P-9。", "topic": "維修紀錄"}, "version": {"rev": 1}, "state": "active", "lineage": {"locators": [{"source": "v_000000000d02", "page": 1}]}}
{"id": "v_000000000d03/u-000000c1", "type": "core/unit.fact@0", "payload": {"origin": "model", "text": "零件 P-9 是示範用的墊片。", "topic": "零件說明"}, "version": {"rev": 1}, "state": "active", "lineage": {"locators": [{"source": "v_000000000d03", "page": 1}]}}
```

真實的紀錄另有 `lineage.support`、`acl`、`version.producer` 等欄位，Compose 用不到，範例省略。你要用到的只有 `id`、`version.rev`（寫 `support` 用）與 `payload`。

注意：表格到 Compose 時已經是一句文字（「表頭：值；表頭：值」），不是儲存格。要做表格部件，得把這句話拆回欄位（見 4.2）。

## 3. 第一步：設計部件

先列出部件清單：每個部件一個名稱、一種型別、由哪個 Compose 產生。**【提案】** 宣告的形狀：

```python
artifact.define("demo-fab", "demo-fab/graphrag", parts=[
    {"name": "entities",    "type": "graph",     "composer": "demo.compose.graph"},
    {"name": "attributes",  "type": "rdb",       "composer": "demo.compose.graph"},
    {"name": "passages",    "type": "retrieval", "composer": "core.compose.chunks"},
    {"name": "communities", "type": "retrieval", "composer": "demo.compose.graph", "label": "communities"},
])
```

（範例程式中是 `demo.py` 的 `PARTS`。`demo.compose.graph` 是虛構的 Compose 名稱。）

設計時要決定的事：

| 要決定 | 規則 | 狀態 |
|---|---|---|
| 需要幾個部件、各是什麼型別 | 從取用方的問法反推（第 1 節的表） | 已確認：同型別可以有多個 |
| 部件名 | `^[a-z][a-z0-9_]{0,23}$`，成品內不重複 | 【提案】Q17 |
| 每個部件由哪個 Compose 產生 | 可以混用：`passages` 用內建切塊，其餘用自己的 | 【提案】Q15 |
| 要不要 `label` | 同一個 Compose 要餵**兩個同型別**的部件時，至少一個要有 `label`；紀錄以 payload 的 `part` 帶同一個標籤 | 【提案】Q6 |
| 誰能拿 | 整份成品一次授權；要給不同對象不同範圍，就拆成兩份成品 | 已確認 |

本例 `passages` 與 `communities` 都是檢索索引，但來自不同 Compose，其實不帶 `label` 也分得開；`communities` 仍帶 `label`，是為了日後 `demo.compose.graph` 若也產生一般段落時不會混進來。建議 `label` 直接取與部件名相同的字，免得 `part` 這個字在不同地方指不同東西（見第 10 節）。

## 4. 第二步：寫 Compose

完整程式在 [`compose_graphrag.py`](../../samples/graphrag/compose_graphrag.py) 的 `run(inputs, cfg)`：只用標準函式庫，回傳 `{type, payload, support}` 的清單。接到平台時的寫法在檔尾（包成 `Draft`、把沒用到的輸入列進 `dropped`）。

每一筆都要帶 **`support`**：依據哪幾筆上游紀錄（`{"id", "rev"}`）。這不能省：

- 平台由它算出處（`locators`、`lineage`、`lineage_ids`），取用方靠它引用原文；
- 撤回一份文件時，平台靠 `lineage_ids` 把依據它的資料濾掉；
- `support` 是空的紀錄不提交（A1 3.1）。

```python
def sup(r):  # support 的一項：依據哪一筆上游紀錄
    return {"id": r["id"], "rev": r["version"]["rev"]}
```

另外兩條框架規則會影響寫法（A1 第 3 節）：

- **交代**（3.2）：每筆輸入要嘛被某筆輸出的 `support` 用到，要嘛列進 `dropped` 並寫理由。本例有兩句沒提到機台或零件，要列進 `dropped`：

  ```text
  沒用到、要列進 dropped 的上游： ['v_000000000d02/u-000000b5', 'v_000000000d03/u-000000c3']
  ```

- **數字**（3.3）：payload 裡的數字必須出現在它 `support` 所指的輸入中，否則記 warning。摘要裡不要自己算「共 2 台」這種數，除非那個數字出現在依據裡。

### 4.1 關係圖：點與邊（`entities`）

- 點：`core/graph.node@0`，`key`（同一部件內用來連邊與被引用的名字）、`kind`（種類）、`props`（屬性，選填）。
- 邊：`core/graph.edge@0`，`from`、`to` 是點的 `key`，加 `kind`、`props`。邊不能帶 `refs`。
- `key` 怎麼取：要穩定、可預測，取用方會拿它來查。本例用「種類:代號」，例如 `tool:T-01`、`part:P-9`，兩種東西的代號撞名也分得開。
- 同一個 `key` 可以有多筆點（例如每份文件各一筆），平台不合併 `props`（D167）。本例把提到同一台機台的事實合成一筆點，`support` 列出全部依據；取捨見第 10 節。

```python
        for t in tools:
            nodes.setdefault(f"tool:{t}", {"kind": "tool", "props": {}, "support": []})["support"].append(sup(r))
```

產出的一個點與一條邊：

```json
{"type": "core/graph.node@0", "payload": {"key": "tool:T-01", "kind": "tool", "props": {}, "refs": [{"part": "attributes", "key": "T-01"}]}, "support": [{"id": "v_000000000d02/u-000000b1", "rev": 1}, {"id": "v_000000000d02/u-000000b3", "rev": 1}]}
{"type": "core/graph.edge@0", "payload": {"from": "tool:T-01", "to": "part:P-9", "kind": "uses", "props": {}}, "support": [{"id": "v_000000000d02/u-000000b1", "rev": 1}, {"id": "v_000000000d02/u-000000b3", "rev": 1}]}
```

### 4.2 表格：列（`attributes`）

- `core/row@0`：`table`（表名）、`values`（這一列的欄與值）。表名與欄名只能是小寫英數與底線、字母開頭、最長 48 字；表名不能叫 `items`，欄名不能叫 `rid`。
- **同一表同一欄的值型別要一致**（字串、整數、小數、布林、物件或陣列）。平台由值推出欄的型別，不幫你轉；有一列寫成字串 `"2021"`、其他列是整數 `2021`，整次發佈被拒。本例把「啟用年份」整欄轉成整數。
- **【提案】** 要被別的部件指到的列，帶 `key`。`key` 不是欄位：`select` 不能用它當條件，所以本例同時把機台編號放在 `tool_id` 欄。

表頭是中文，欄名要英文，所以用設定把表頭對到欄名：

```python
CFG = {"table_topic": "機台清單",  # 哪個主題的表格事實要變成表格部件
       "columns": {"機台編號": "tool_id", "型號": "model", "區域": "area", "啟用年份": "since"},
       "ints": ["since"]}  # 欄位型別要一致：整欄都轉成整數
```

```python
        if r["payload"].get("topic") == cfg["table_topic"]:  # 表格列：「主題：表頭：值；表頭：值」
            cells = dict(c.split("：", 1) for c in text.split("：", 1)[1].split("；"))
            values = {cfg["columns"][h]: (int(v) if cfg["columns"][h] in cfg["ints"] else v) for h, v in cells.items()}
```

產出的一列：

```json
{"type": "core/row@0", "payload": {"table": "tools", "key": "T-01", "values": {"tool_id": "T-01", "model": "DEMO-X", "area": "示範區 A", "since": 2021}}, "support": [{"id": "v_000000000d01/u-000000a1", "rev": 1}]}
```

### 4.3 檢索索引：段落（`passages`、`communities`）

- `core/chunk@0`：`text` 必填；其他鍵原樣附在取用結果的 `content` 上。
- `passages` 由內建的 `core.compose.chunks` 產生：一個上游單元一段，只有 `{text, unit}`，你不必寫。範例用 `chunks(inputs)` 代表它：

  ```json
  {"type": "core/chunk@0", "payload": {"text": "T-02 也使用零件 P-9。", "unit": "fact"}, "support": [{"id": "v_000000000d02/u-000000b2", "rev": 1}]}
  ```

- `communities` 由你的 Compose 產生：把關係圖上連在一起的一群拼成一段摘要（本例用規則拼字串，不呼叫 model）。**【提案】** 因為部件宣告了 `label`，每筆要帶 `"part": "communities"`；要被指到就帶 `key`。

  ```json
  {"type": "core/chunk@0", "payload": {"part": "communities", "key": "community:T-01", "text": "機台 T-01、T-02 透過零件 P-9 相連；型號 DEMO-X、DEMO-Y；區域 示範區 A。", "refs": [{"part": "entities", "key": "part:P-9"}, {"part": "entities", "key": "tool:T-01"}, {"part": "entities", "key": "tool:T-02"}]}, "support": [{"id": "v_000000000d02/u-000000b1", "rev": 1}, {"id": "v_000000000d02/u-000000b2", "rev": 1}, {"id": "v_000000000d02/u-000000b3", "rev": 1}, {"id": "v_000000000d02/u-000000b6", "rev": 1}, {"id": "v_000000000d03/u-000000c1", "rev": 1}, {"id": "v_000000000d01/u-000000a1", "rev": 1}, {"id": "v_000000000d01/u-000000a2", "rev": 1}]}
  ```

  摘要的 `support` 是這一群裡全部點與列的依據：摘要裡的型號、區域來自表格那幾句，所以那幾句也要列進來。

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

本例有兩種連結：

- 點 → 列：`tool:T-01` 指到 `attributes` 的 `T-01`。只在那一列真的存在時才寫：

  ```python
        if n["kind"] == "tool" and key[5:] in rows:  # 點指到表格的列：只在那一列真的存在時才寫
            payload["refs"] = [{"part": "attributes", "key": key[5:]}]
  ```

- 摘要 → 點：每段摘要指到它那一群的全部點：

  ```python
                                "refs": [{"part": "entities", "key": k} for k in group]},
  ```

常見錯誤：

| 錯誤 | 結果 | 怎麼避免 |
|---|---|---|
| 指到不存在的鍵（打錯字、那一列這次沒產生） | 整次發佈被拒 | 引用的兩端由同一個 Compose 產生，寫 `refs` 前先確認目標已經在這次的輸出裡（如上面的 `if`） |
| `part` 寫成另一份成品的部件名 | 整次發佈被拒；【提案】不能跨成品引用（Q10） | 只指同一份成品宣告中的部件 |
| 用平台配發的 id（`rid`）當鍵 | 做不到：id 在提交時才配發，Compose 回傳時拿不到 | 用你自己給的 `key`／`path` |
| 指到內建切塊產生的 `passages` | 做不到：它的段落沒有 `key`（Q20） | 需要被指到的段落由你的 Compose 自己產生 |
| 指到另一個 Compose 產生的部件 | 能寫，但對方的輸出變了（例如來源被撤回）你的引用就懸空，下次發佈被拒（Q21） | 能由同一個 Compose 產生兩端就由同一個產生 |

## 6. 第四步：自己先檢查

發佈時平台會查下列各項（條件出自提案 `define-artifact-formats` design 2、7、13 與其 spec；平台端都還沒實作）。範例的 [`check_parts.py`](../../samples/graphrag/check_parts.py) 實作了最小版本，交出去之前先在本機跑一遍。

**宣告時**【提案】

1. 部件名合規則、成品內不重複；型別是四種之一；`label` 合規則。
2. 兩個部件的（Compose、型別、`label`）不能相同，否則分不開。

**提交時（逐筆，不合格的那一筆不提交）**

3. `support` 不能是空的（A1 3.1，現行）。
4. payload 最上層不能有位置鍵（`page`、`bbox`、`region`、`shape_id`、`locator`；現行）。
5. 各型別的必填欄位：段落有 `text`；列的表名、欄名合規則；檔案的 `path` 合規則、有 `media_type`、`text` 與 `asset` 二擇一；點有 `key`、`kind`；邊有 `from`、`to`、`kind`（提案 design 2）。
6. 【提案】保留鍵的形狀：`part` 是字串；`key` 是非空字串；`refs` 是 `[{part, key}]`；邊不帶 `refs`。

**發佈時（跨筆，任一不合格整次不上架）**

7. 表格：同一表同一欄的值型別一致。
8. 檔案目錄：同一部件內 `path` 不重複。
9. 關係圖：每條邊的兩端都有同 `key` 的點。
10. 部件間引用（已確認要檢查；條件為【提案】）：`refs` 的 `part` 在這次宣告中，且該部件這次要發佈的紀錄中至少一筆是這個鍵。鍵可以重複，不檢查唯一。

範例檢查器另外提醒一件提案沒有規定的事：紀錄的 `part` 標籤對不到任何部件時，它不會被發佈，平台也不報錯（第 10 節）。

在本機跑：

```text
python3 samples/graphrag/demo.py
```

正常資料的結果（每個部件幾筆、沒有錯誤）：

```text
{"counts": {"entities": 8, "attributes": 3, "passages": 13, "communities": 2}, "errors": [], "warnings": []}
```

故意把一段摘要的引用改成不存在的 `tool:T-09`：

```text
["communities：community:T-01 指到 entities 中不存在的鍵 tool:T-09"]
```

`test_graphrag_sample.py` 另外驗證了懸空的邊、欄型別不一致、`support` 為空、標籤打錯字、兩個部件分不開。

## 7. 發佈之後存成什麼樣

以下是 `demo.py` 照提案模擬的結果，平台端尚未實作。每個部件一個位置（【提案】Q17），名稱為 `dp_<project key>_<sha1("成品名@版本/部件名") 前 10 碼>`；`rid`、`lineage_ids` 等必備欄位由平台填，Compose 設定不了。資料關係見 [`data-model.md`](../data-model/data-model.md) 11.4 與 ER 圖 [`er-4-artifact-formats.png`](../data-model/er/er-4-artifact-formats.png)。

```text
entities：dp_9b70d9e0c742_dc1d3e212c
attributes：dp_9b70d9e0c742_b562f851f6
passages：dp_9b70d9e0c742_6873c1dec8
communities：dp_9b70d9e0c742_0b559ac841
```

**`entities`**（PostgreSQL schema，表 `nodes`、`edges`、`items`）

nodes 表：

| rid | key | kind | props |
|---|---|---|---|
| p_9b70d9e0c742/a-ea49914b | tool:T-01 | tool | {} |
| p_9b70d9e0c742/a-83d01ffc | tool:T-02 | tool | {} |
| p_9b70d9e0c742/a-5693ed07 | tool:T-03 | tool | {} |

edges 表：

| rid | from | to | kind |
|---|---|---|---|
| p_9b70d9e0c742/a-74ab08e2 | tool:T-01 | part:P-9 | uses |
| p_9b70d9e0c742/a-20c1bbcf | tool:T-02 | part:P-9 | uses |

items 表（必備欄位，節選）：

| rid | key | refs | lineage_ids |
|---|---|---|---|
| p_9b70d9e0c742/a-ea49914b | "tool:T-01" | [{"part": "attributes", "key": "T-01"}] | ["p_9b70d9e0c742/a-ea49914b", "v_000000000d02/u-000000b1", "v_000000000d02/u-000000b3", "v_000000000d02"] |
| p_9b70d9e0c742/a-83d01ffc | "tool:T-02" | [{"part": "attributes", "key": "T-02"}] | ["p_9b70d9e0c742/a-83d01ffc", "v_000000000d02/u-000000b2", "v_000000000d02/u-000000b3", "v_000000000d02/u-000000b6", "v_000000000d02"] |

**`attributes`**（PostgreSQL schema，表 `t_tools`、`items`）

t_tools 表：

| rid | tool_id | model | area | since |
|---|---|---|---|---|
| p_9b70d9e0c742/a-f7df347a | T-01 | DEMO-X | 示範區 A | 2021 |
| p_9b70d9e0c742/a-2cf12374 | T-02 | DEMO-Y | 示範區 A | 2022 |
| p_9b70d9e0c742/a-60b2508e | T-03 | DEMO-X | 示範區 B | 2023 |

items 表（必備欄位，節選）：

| rid | key | refs | lineage_ids |
|---|---|---|---|
| p_9b70d9e0c742/a-f7df347a | "T-01" | [] | ["p_9b70d9e0c742/a-f7df347a", "v_000000000d01/u-000000a1", "v_000000000d01"] |
| p_9b70d9e0c742/a-2cf12374 | "T-02" | [] | ["p_9b70d9e0c742/a-2cf12374", "v_000000000d01/u-000000a2", "v_000000000d01"] |

**`passages`**（Milvus collection；向量欄位由平台算，省略）

| rid | text | key | meta.refs | lineage_ids |
|---|---|---|---|---|
| p_9b70d9e0c742/a-84a95078 | T-02 也使用零件 P-9。 | null | [] | ["p_9b70d9e0c742/a-84a95078", "v_000000000d02/u-000000b2", "v_000000000d02"] |
| p_9b70d9e0c742/a-b838f2cf | T-01 上的 P-9 磨耗比 T-02 上的快。 | null | [] | ["p_9b70d9e0c742/a-b838f2cf", "v_000000000d02/u-000000b3", "v_000000000d02"] |

**`communities`**（Milvus collection）

| rid | text | key | meta.refs | lineage_ids |
|---|---|---|---|---|
| p_9b70d9e0c742/a-e4bd626e | 機台 T-01、T-02 透過零件 P-9 相連；型號 DEMO-X、DEMO-Y；區域 示範區 A。 | "community:T-01" | [{"part": "entities", "key": "part:P-9"}, {"part": "entities", "key": "tool:T-01"}, {"part": "entities", "key": "tool:T-02"}] | ["p_9b70d9e0c742/a-e4bd626e", "v_000000000d01/u-000000a1", "v_000000000d01/u-000000a2", "v_000000000d02/u-000000b1", "v_000000000d02/u-000000b2", "v_000000000d02/u-000000b3", "v_000000000d02/u-000000b6", "v_000000000d03/u-000000c1", "v_000000000d01", "v_000000000d02", "v_000000000d03"] |
| p_9b70d9e0c742/a-9d55d30f | 機台 T-03 透過零件 P-4 相連；型號 DEMO-X；區域 示範區 B。 | "community:T-03" | [{"part": "entities", "key": "part:P-4"}, {"part": "entities", "key": "tool:T-03"}] | ["p_9b70d9e0c742/a-9d55d30f", "v_000000000d01/u-000000a3", "v_000000000d02/u-000000b4", "v_000000000d03/u-000000c2", "v_000000000d03/u-000000c4", "v_000000000d01", "v_000000000d02", "v_000000000d03"] |

`lineage_ids` 含該筆的 `rid`、沿 `support` 走到的上游紀錄與來源文件版本（範例只走到 `upstream.json` 這一層；真實的會一路走到 Extract 的節點）。撤回任一份來源，凡 `lineage_ids` 含它的資料在查詢時都被濾掉。

## 8. 取用方怎麼用

一次典型的 GraphRAG 查詢走四步，每步各是一次獨立的請求，各走完整的關卡（身分、許可、版本、撤回過濾）、各留一筆取用紀錄。以下是 `demo.py` 在記憶體裡模擬的請求與回傳；回傳只印 envelope 的 `item_id`、`artifact`、`content` 三個欄位（其餘如 `locators`、`review`、`state` 省略）。`part` 參數與 `follow` 是【提案】（`access-four-formats` design 1、10）。

**① search：用一句話找摘要**（`communities`）

```text
search 請求： {"op": "search", "part": "communities", "text": "P-9 機台", "top_k": 1}
search 回傳： {"item_id": "p_9b70d9e0c742/a-e4bd626e", "artifact": {"name": "demo-fab/graphrag", "version": "1", "part": "communities"}, "content": {"part": "communities", "key": "community:T-01", "text": "機台 T-01、T-02 透過零件 P-9 相連；型號 DEMO-X、DEMO-Y；區域 示範區 A。", "refs": [{"part": "entities", "key": "part:P-9"}, {"part": "entities", "key": "tool:T-01"}, {"part": "entities", "key": "tool:T-02"}]}}
```

**② follow：沿摘要的 `refs` 到關係圖**（【提案】Q11）

```text
follow 請求： {"op": "follow", "part": "communities", "item_id": "p_9b70d9e0c742/a-e4bd626e", "to": "entities"}
follow 回傳： [{"item_id": "p_9b70d9e0c742/a-8907d1c7", "artifact": {"name": "demo-fab/graphrag", "version": "1", "part": "entities"}, "content": {"key": "part:P-9", "kind": "part", "props": {"desc": "示範用的墊片"}}}] …共 3 筆
```

**③ traverse：從 `tool:T-01` 沿邊往外走兩層**（`entities`）

```text
traverse 請求： {"op": "traverse", "part": "entities", "start": "tool:T-01", "direction": "both", "depth": 2}
traverse 回傳： [{"item_id": "p_9b70d9e0c742/a-74ab08e2", "artifact": {"name": "demo-fab/graphrag", "version": "1", "part": "entities"}, "content": {"from": "tool:T-01", "to": "part:P-9", "kind": "uses", "props": {}}}, {"item_id": "p_9b70d9e0c742/a-20c1bbcf", "artifact": {"name": "demo-fab/graphrag", "version": "1", "part": "entities"}, "content": {"from": "tool:T-02", "to": "part:P-9", "kind": "uses", "props": {}}}] ＋節點 ['part:P-9', 'tool:T-02']
```

（真的 `traverse` 把走到的點也各回一筆；範例只列出點的 `key`。）

**④ select：查這幾台機台的屬性**（`attributes`）

```text
select 請求： {"op": "select", "part": "attributes", "table": "tools", "columns": ["tool_id", "model", "area"], "where": [["tool_id", "in", ["T-01", "T-02"]]]}
select 回傳： [{"item_id": "p_9b70d9e0c742/a-f7df347a", "artifact": {"name": "demo-fab/graphrag", "version": "1", "part": "attributes"}, "content": {"table": "tools", "values": {"tool_id": "T-01", "model": "DEMO-X", "area": "示範區 A"}}}, {"item_id": "p_9b70d9e0c742/a-2cf12374", "artifact": {"name": "demo-fab/graphrag", "version": "1", "part": "attributes"}, "content": {"table": "tools", "values": {"tool_id": "T-02", "model": "DEMO-Y", "area": "示範區 A"}}}]
```

取用方不知道「GraphRAG」這個名字（不做樣板，已確認），先以 `describe` 看這份成品有哪些部件與形狀，再決定怎麼查。

## 9. 換成你的案例

同一套四步（設計部件 → 寫 Compose → 接上連結 → 本機先檢查）套到另外兩個組合。程式在 [`other_cases.py`](../../samples/graphrag/other_cases.py)，共用同一個檢查器。

**一般問答 = 一個檢索索引**。不必寫 Compose，內建切塊就夠：

```python
QA_PARTS = [{"name": "passages", "type": "retrieval", "composer": "core.compose.chunks"}]
```

```text
一般問答： {"counts": {"passages": 13}, "errors": [], "warnings": []}
```

**SOP 文件庫 = 檔案目錄＋檢索索引**。兩個部件都由自己的 Compose（虛構的 `demo.compose.sop`）產生：每個主題一份 Markdown，每句一段，段落指回它所在的檔案（檔案目錄的鍵是 `path`）。

```python
SOP_PARTS = [{"name": "docs", "type": "files", "composer": "demo.compose.sop"},
             {"name": "passages", "type": "retrieval", "composer": "demo.compose.sop"}]
```

```text
SOP 文件庫： {"counts": {"docs": 3, "passages": 13}, "errors": [], "warnings": []}
```

一個檔案與一段：

```json
{"type": "core/file@0", "payload": {"path": "sop/機台清單.md", "media_type": "text/markdown", "text": "# 機台清單\n\n- 機台清單：機台編號：T-01；型號：DEMO-X；區域：示範區 A；啟用年份：2021\n- 機台清單：機台編號：T-02；型號：DEMO-Y；區域：示範區 A；啟用年份：2022\n- 機台清單：機台編號：T-03；型號：DEMO-X；區域：示範區 B；啟用年份：2023"}, "support": [{"id": "v_000000000d01/u-000000a1", "rev": 1}, {"id": "v_000000000d01/u-000000a2", "rev": 1}, {"id": "v_000000000d01/u-000000a3", "rev": 1}]}
{"type": "core/chunk@0", "payload": {"text": "機台清單：機台編號：T-01；型號：DEMO-X；區域：示範區 A；啟用年份：2021", "refs": [{"part": "docs", "key": "sop/機台清單.md"}]}, "support": [{"id": "v_000000000d01/u-000000a1", "rev": 1}]}
```

這裡 `docs` 與 `passages` 型別不同，所以不用 `label`。取用方可以 `search` 找到一句，再 `follow` 到它所在的檔案、`read` 整份。

到這裡四種型別都出現過：關係圖、表格（GraphRAG）、檢索索引（三個例子都有）、檔案目錄（SOP）。

## 10. 檢查清單與常見問題

**交出去之前**

- [ ] 部件清單：每個部件的名稱、型別、Compose；同一個 Compose 餵兩個同型別部件時有 `label`。
- [ ] 每筆都有 `support`，而且只指向這次的輸入；沒用到的輸入列進 `dropped`。
- [ ] 表格：表名、欄名是小寫英數；同一欄的值型別一致。
- [ ] 關係圖：每條邊的兩端都有點；`key` 穩定、可預測。
- [ ] 帶 `part` 的紀錄，標籤與宣告的 `label` 一字不差。
- [ ] 每個 `refs` 指到的鍵，這次的輸出裡真的有。
- [ ] payload 沒有頁碼、座標；摘要裡沒有依據中找不到的數字。
- [ ] `python3 samples/graphrag/demo.py` 式的本機檢查沒有錯誤。

**常見問題**

- **一個點要合成一筆，還是每份文件各一筆？** 兩種都合法（同一個 `key` 可以有多筆）。差別在撤回：撤回是「`lineage_ids` 與已撤回的 id 有交集就整筆濾掉」，所以合成一筆時，撤回其中任一份文件，這個點整筆看不到，連到它的邊與引用也跟著被濾掉；每份文件各一筆時只少掉那一筆。本例為了簡單合成一筆；資料常被撤回的話，建議每份來源各產生一筆。
- **為什麼 `passages` 不能被指到？** 內建切塊只輸出 `{text, unit}`，沒有 `key`（Q20）。段落與實體的關聯可以經出處找：兩者的 `lineage` 指向同一個上游單元，用 `trace` 查得到。
- **`part` 到底是什麼？** 在紀錄的 payload 裡，`part` 是**標籤**（對到部件宣告的 `label`）；在 `refs` 裡與取用請求、回傳的 `artifact.part` 中，`part` 是**部件名**。標籤與部件名取同一個字最不容易出錯。
- **可以讓一份文件撤回後，引用自動消失嗎？** 取用時會：目標看不到的引用從回傳中拿掉（【提案】Q9）。但下次發佈時若你的 Compose 還寫著指向已不存在的鍵，整次發佈被拒（Q21）。在 Compose 裡只對這次真的產生的目標寫 `refs`，就不會發生。
- **要給不同團隊不同範圍？** 拆成兩份成品，各自宣告部件、各自授權（已確認）。同一批紀錄可以被兩份成品的部件選到（【提案】Q7）。
- **一次 GraphRAG 查詢要四趟，會不會慢？** 會，每趟各有 10 秒時限、各留一筆紀錄；這是只開固定查法的取捨（Q23）。

**還在待確認的規則**（題號見 [`composite-artifact-impact.md`](../artifact/composite-artifact-impact.md) 第 5 節）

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
| 撤回使引用檢查擋下發佈；是否提供只檢查不寫入的預檢 | Q21 |
| 一次查詢多趟的取用紀錄怎麼串起來 | Q23 |
