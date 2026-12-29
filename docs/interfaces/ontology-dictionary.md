# ontology 字典：字典 artifact 與 query 時展開

| | |
|---|---|
| 狀態 | 第 1 期與第 2 期已實作（2026-12-23）。示範的 rdb 路徑（PostgreSQL）與 retrieval 路徑（Milvus）都實跑過（第 7 節） |
| 讀者 | 維護字典的中央團隊。想讓 Agent 用字典改善 query 的開發團隊 |
| 程式 | `plugins/compose_dictionary/`（`core.compose.dictionary`）、`packages/kmp-sdk/src/kmp/dictionary.py`（形狀檢查與展開） |
| 測試 | `tests/test_dictionary.py`（不需儲存服務） |
| 示範 | `samples/dictionary/demo.py`，合成資料在 `samples/dictionary/terms.py` |
| 決策 | `design-notes.html` D212–D214、D215。設計提案：`slides-ontology.html`（2026-12-23 依 D215 更新）。變更：`openspec/changes/ontology-dictionary/` |
| 之後的方向 | 平台在 publish 之後做 ontology 管理（annotation）。這部分還沒實作，見 [`platform-flow.md`](https://github.com/yiting-tom/KnowledgeManagementPlatform/blob/b7acd51/docs/artifact/platform-flow.md)（舊版） |

## 0. 名詞

- ontology：一個領域裡有哪些事、彼此有什麼關係的定義。
- concept：字典裡的一件事。每個 concept 有固定的代號，例如 `c:pm`（預防保養）。
- alias：同一個 concept 的一種寫法，例如 `PM`、`Preventive Maintenance`、`保養`。
- artifact：pipeline 最後產出、給取用方讀的資料。artifact 有版本。
- part：artifact 的組成部分。每個 part 屬於一種 meta type。
- meta type：part 的四種型別。retrieval 是可搜尋的 chunk，rdb 是表格，graph 是關係圖，files 是檔案目錄。
- chunk：retrieval part 裡的一段文字。
- pipeline：把文件一段一段處理成 artifact 的流程。
- plugin：pipeline 裡做一件事的程式。
- Compose：pipeline 的最後一個階段。Compose 把紀錄組成 artifact 的 part。
- publish：平台把 artifact 的一個版本寫進 storage 的動作。
- project：平台上一組資料與 pipeline 設定的單位。
- MCP：Agent 連接平台的標準介面。
- Agent：向平台查資料的 AI 程式。
- query：向平台查資料的一次請求。
- annotation：記下原文某一段字對到哪個 concept 的紀錄。這兩期不做 annotation。

## 1. 字典解決什麼問題

同一件事常有好幾種寫法。保養紀錄可能寫「預防保養」、`PM`、`Preventive Maintenance` 或「保養」。Agent 用「預防保養」query 時，只找得到寫「預防保養」的資料。寫成 `PM` 的資料找不到。

字典記下每個 concept 的全部 alias。Agent 先查字典，把「預防保養」展開成全部的 alias，再用每個 alias 去 query。這樣寫成 `PM` 的資料也找得到。

同一個 alias 可能有多個意思。`PM` 也可能指專案經理。字典用 `primary` 標明一個 alias 的主要意思（第 5 節）。

## 2. 分期

設計提案分五期。這份文件只講前兩期。兩期都不改平台核心。

| 期 | 內容 | 狀態 |
|---|---|---|
| 1 | 中央團隊把詞條表做成字典 artifact | 已實作 |
| 2 | Agent 讀字典，把 alias 加進 query | 已實作 |
| 3 | 用人工標記的題目量效果 | 未做 |
| 4 | annotation 與 MCP 的 concept 選項 | 未做。原本的條件是「第 3 期量過效果再決定」（D212）。2026-12-23 的新方向取代這個條件：ontology 管理要實作（D215） |
| 5 | 字典的 grant、受限的字典 | 未做 |

## 3. 字典 artifact 的形狀

一份字典 artifact 有兩個 part（D213，提案）。

| part | meta type | 內容 |
|---|---|---|
| `concepts` | graph | 每個 concept 一個 node。concept 之間的關係是 edge |
| `aliases` | rdb | 一張表 `aliases`。每個 alias 一列 |

### 3.1 `concepts` 的欄位

| 項目 | 欄位 | 意義 |
|---|---|---|
| node | `kind` | 一律是 `concept` |
| node | `key` | concept 代號，例如 `c:pm` |
| node | `props.label` | 中文名稱，例如「預防保養」 |
| node | `props.label_en` | 英文名稱，例如 `Preventive Maintenance` |
| node | `props.category` | 分類，例如 `activity`、`role`。字典不限制分類的值 |
| edge | `from`、`to` | 兩端的 concept 代號 |
| edge | `kind` | `broader`（下位 → 上位）、`part_of`（部分 → 整體）、`related`（相關） |

### 3.2 `aliases` 的欄位

| 欄位 | 型別 | 意義 |
|---|---|---|
| `concept` | text | 這個 alias 屬於哪個 concept |
| `text` | text | alias 的文字，例如 `PM` |
| `lang` | text | 語言，例如 `zh`、`en` |
| `kind` | text | `label`（名稱）、`abbr`（縮寫）、`synonym`（同義詞） |
| `primary` | boolean | true 表示這個 concept 是這個 alias 文字的主要意思（第 5 節） |

發佈時的 part 清單：

```python
[{"name": "concepts", "type": "graph", "composer": "core.compose.dictionary"},
 {"name": "aliases", "type": "rdb", "composer": "core.compose.dictionary"}]
```

### 3.3 形狀檢查

`kmp.dictionary.is_dictionary(parts)` 回答一份 artifact 是不是字典。`parts` 是 MCP `describe` 回傳的 `items[0].content.parts`。

```python
shape = await call("describe", artifact="dictionary-demo/dictionary")
is_dictionary(shape["items"][0]["content"]["parts"])   # True
```

條件：

1. 有 graph part `concepts`。node 只有 `concept` 一種。edge 的 kind 都是 `broader`、`part_of`、`related` 之一。
2. 有 rdb part `aliases`。它有表 `aliases`。表的欄位與型別包含第 3.2 節的五欄。

`describe` 只列有值的欄。所以每一欄至少要有一列有值。形狀檢查放在 SDK 裡。平台核心不認得字典。

## 4. 詞條表：Compose 的輸入

中央團隊用一般文件寫詞條表。詞條表是文件裡的表格。平台照一般文件處理它：

```text
詞條表文件（pptx 或 pdf）→ Extract → Densify（頁單元帶著頁上的表格 tables）→ core.compose.dictionary → publish
```

為什麼用文件裡的表格：Compose 只讀得到最近一個有 plugin 的上游階段。它讀不到 Acquire 上傳的原始檔案。Densify 的頁單元帶著表格。這是現有 Compose 讀表格的慣例（`core.compose.graphrag`、`core.compose.aas` 也這樣讀）。

### 4.1 三種表

`core.compose.dictionary` 依表頭認出三種表。表頭不分大小寫，也不管順序。表頭要剛好是下列欄位，不能多也不能少。一種表可以分在很多頁，每頁都要有表頭。表頭對不上的表，plugin 不讀。全部欄位都空白的列，plugin 跳過。

**concept 表**：一列是一個 concept。

| 欄 | 必填 | 意義 |
|---|---|---|
| `concept` | 是 | concept 代號。整份詞條表不能重複 |
| `label` | 是 | 中文名稱 |
| `label_en` | 否 | 英文名稱 |
| `category` | 否 | 分類 |

**alias 表**：一列是一個 alias。

| 欄 | 必填 | 意義 |
|---|---|---|
| `concept` | 是 | 這個 alias 屬於哪個 concept。要是 concept 表裡有的代號 |
| `text` | 是 | alias 的文字 |
| `lang` | 否 | 語言 |
| `kind` | 是 | `label`、`abbr` 或 `synonym` |
| `primary` | 否 | 填 `Y`、`yes`、`true` 或「是」表示主要的意思。其他值或空白表示不是 |

**關係表**：一列是一條關係。

| 欄 | 必填 | 意義 |
|---|---|---|
| `from` | 是 | 起點的 concept 代號 |
| `kind` | 是 | `broader`、`part_of` 或 `related` |
| `to` | 是 | 終點的 concept 代號 |

Compose 自動把每個 concept 的 `label` 與 `label_en` 加成 kind 為 `label` 的 alias。所以 alias 表只要列縮寫與同義詞。

### 4.2 完整的小例子

這個例子取自 `samples/dictionary/terms.py` 的一部分。資料是合成的。

concept 表：

| concept | label | label_en | category |
|---|---|---|---|
| c:maintenance | 設備維護 | Equipment Maintenance | activity |
| c:pm | 預防保養 | Preventive Maintenance | activity |
| c:pm-person | 專案經理 | Project Manager | role |

alias 表：

| concept | text | lang | kind | primary |
|---|---|---|---|---|
| c:pm | PM | en | abbr | Y |
| c:pm | 保養 | zh | synonym | |
| c:pm-person | PM | en | abbr | |

關係表：

| from | kind | to |
|---|---|---|
| c:pm | broader | c:maintenance |

Compose 輸出：

- `concepts`：3 個 node、1 條 edge。
- `aliases`：9 列。6 列是自動加的 label，3 列來自 alias 表。

`aliases` 的 `primary` 值：

| concept | text | primary | 原因 |
|---|---|---|---|
| c:pm | PM | true | alias 表標了 `Y` |
| c:pm-person | PM | false | `PM` 有兩個意思，這一列沒有標 |
| c:pm | 保養 | true | 「保養」只對到一個 concept |
| c:pm | 預防保養 | true | 自動加的 label，只對到一個 concept |

其他 label 也都只對到一個 concept，所以 `primary` 都是 true。

### 4.3 檢查

Compose 在下列任一情況拒絕整份詞條表：

- concept 代號重複，或代號、label 是空的。
- alias 指到不存在的 concept。
- alias 的 kind 不是 `label`、`abbr`、`synonym` 之一，或 alias 文字是空的。
- 同一個 alias 文字在 alias 表裡有多個 `primary`。
- 關係的一端不存在，或關係的 kind 不是 `broader`、`part_of`、`related` 之一。
- `broader` 有循環。

拒絕時，Compose 丟出 `ValueError`，列出全部問題。平台把這一次執行記為失敗。上一版的紀錄不變。

專案裡沒有任何詞條表時，Compose 不輸出紀錄。所以裝上它不影響其他 project。它是選用的 plugin，project 可以關掉它。有詞條表時，沒有詞條表的頁記為略過，原因寫「這一頁沒有詞條表」。

### 4.4 更新詞條表

詞條表用一般文件的規則改版（D250–D252）。兩版的詞條表並存時，concept 代號重複，Compose 會拒絕。所以改版時選「取代」。

```python
new = pipeline.upload("dictionary-demo", "詞條表.pptx", classification="C", owner="me", supersedes=舊版的來源id)
# 跑完 pipeline、publish、release 之後，Agent 才讀到新的字典
pipeline.restore("dictionary-demo", 舊版的來源id)          # 還原舊版。同樣要再跑一次
```

- 詞條表分成好幾個檔時，每個檔各自取代自己的舊版。
- 同名、內容不同的檔沒有給 `supersedes` 或 `keep_both=True` 時，`upload` 丟出 `VersionConflict`，說明兩個選項。
- 第 4.3 節的檢查在 Compose 做，這時舊版已經停用。Compose 拒絕新的詞條表時，publish 也拒絕。已 release 的字典不變。請上傳修正的檔取代它，或還原舊版。修正之前，同一個字典 project 的其他更新也不能 publish。
- 詞條表的 Extract 或 Densify 有 error 級的 check 時，新版不會取代舊版。看過處理報告後，可以用 `pipeline.accept("dictionary-demo", new)` 接受它。
- 不要一份詞條表時，呼叫 `pipeline.remove("dictionary-demo", 來源id)`，再跑完 pipeline、publish 與 release。它只停用，不刪除，可以用 `restore` 還原（D254）。其他檔的 alias 或關係還指到它的 concept 時，Compose 會拒絕。這時請一起修正那些檔，或還原它。移除全部的詞條表後，發佈的字典是空的。

## 5. 多義的 alias 與主要的意思

`primary` 標明一個 alias 文字的主要意思（D214）。規則：

1. 一個 alias 文字只對到一個 concept 時，Compose 把 `primary` 設成 true。詞條表不用標。
2. 一個 alias 文字對到多個 concept 時，詞條表最多標一個 `primary`。標兩個以上時，Compose 拒絕整份詞條表。
3. 一個 alias 文字對到多個 concept，而且都沒有標 `primary` 時，每一列的 `primary` 都是 false。

展開時，`primary` 的作用分兩種情況：

- **從別的 concept 展開到這個 alias**：只加 `primary` 為 true 的 alias。例：查「專案經理」時，`c:pm-person` 的 `PM` 那一列是 false，所以 `PM` 不加進去。查「預防保養」時，`c:pm` 的 `PM` 那一列是 true，所以 `PM` 加進去。規則 3 的 alias 在這種情況下一律不加。
- **查詢文字本身就是這個 alias**：有標 `primary` 的列時，只用主要的意思。例：查 `PM` 只展開到 `c:pm`。規則 3 的 alias 沒有任何列是 `primary`。這時 `expand` 使用全部的意思，展開到每個意思的 alias。

自動加的 label 也照這些規則。兩個 concept 的 label 相同，而且 alias 表沒有標 `primary` 時，那個 label 屬於規則 3。

## 6. Agent 怎麼用

### 6.1 `expand`

```python
from kmp.dictionary import expand
e = await expand(call, dictionary, text, narrower=True)
```

| 參數 | 意義 |
|---|---|
| `call` | MCP 客戶端的呼叫。形式是 `await call(工具名, **參數)`，回傳工具的結果 |
| `dictionary` | 字典 artifact 的名稱，例如 `dictionary-demo/dictionary`。加 `@版本` 時鎖定版本 |
| `text` | 查詢文字。`expand` 用完全相等比對 alias，不切詞 |
| `narrower` | true 時加上全部下位 concept。預設 true |

回傳：

```python
{"concepts": ["c:pm"],                       # 展開到的 concept 代號，排序過
 "aliases": ["預防保養", "PM", "Preventive Maintenance", "保養"]}   # 第一個是原查詢文字，其他排序過
```

字典裡找不到查詢文字時，回傳 `{"concepts": [], "aliases": [原查詢文字]}`。

### 6.2 展開的步驟

`expand` 只用 MCP 現有的 `select` 與 `traverse`：

1. `select` 在 `aliases` 表找 `text` 等於查詢文字的列。有 `primary` 的列時只取那些列，沒有時取全部（第 5 節）。找不到時不展開。
2. `narrower` 為 true 時，`traverse` 從每個 concept 沿 `broader` 往下走（`direction="in"`，`depth=5`），加上走到的全部下位 concept。
3. `select` 取這些 concept 的 alias，只取 `primary` 為 true 的列。
4. 回傳 concept 與 alias。

`select` 一次取 100 列，`expand` 依 `next_offset` 取完全部的頁。`narrower` 只沿 `broader` 走，不走 `part_of` 與 `related`。預設展開下位，照設計提案第 25 張的建議。

### 6.3 用 alias 去 query

Agent 的完整流程：

1. `describe` 字典 artifact，用 `is_dictionary` 確認它是字典。
2. `expand` 得到 alias。
3. 用每個 alias 對要查的 artifact 送一次 query。retrieval part 用 `search`，rdb part 用 `select`。
4. 依 `item_id` 合併結果。同一筆只留一次。

```python
e = await expand(call, "dictionary-demo/dictionary", "預防保養")
merged = {}
for word in e["aliases"]:
    res = await call("search", artifact="某份 artifact", part="chunks", text=word, mode="keyword")
    merged |= {i["item_id"]: i for i in res["items"] if i["item_id"] not in merged}
```

## 7. 範例

`samples/dictionary/demo.py` 建兩個 project：

- `dictionary-demo`：中央團隊的字典 project。合成詞條表（45 個 concept、135 個 alias、38 條關係）→ `dictionary-demo/dictionary`。
- `dictionary-notes-demo`：一般的 project。合成保養紀錄（8 筆）→ `core.compose.graphrag` 的 rdb part → `dictionary-notes-demo/notes`。

```bash
docker compose -f deploy/compose.yaml up -d     # PostgreSQL 與 MinIO。--retrieval 另要 Milvus
uv run python samples/dictionary/demo.py build
uv run python samples/dictionary/demo.py query
uv run python samples/dictionary/demo.py clean
```

`query` 先用形狀檢查確認字典，再對保養紀錄做 query。每個查詢印出展開的 concept 與 alias、「沒用字典」與「用了字典」的筆數與內容。預設的 query 是 `select` 的 `contains`（不分大小寫的子字串）。這只用 PostgreSQL，不用 Milvus。

`build --retrieval` 另發佈 retrieval part 的 artifact `dictionary-notes-demo/notes-search`。`query --retrieval` 改用 `search` 的 keyword mode。這兩個指令要 Milvus。

### 7.1 rdb 路徑的結果（2026-12-23 實跑，合成資料）

query 是 `select` 的 `contains`（子字串比對）。保養紀錄共 8 筆。

| 查詢 | 展開下位 | 展開成的 concept | 沒用字典 | 用了字典 |
|---|---|---|---|---|
| 預防保養 | 是 | `c:pm` | 1 筆 | 4 筆 |
| 專案經理 | 是 | `c:pm-person` | 1 筆 | 1 筆（沒有加 `PM`） |
| PM | 是 | `c:pm` | 2 筆 | 4 筆 |
| 設備維護 | 否 | `c:maintenance` | 0 筆 | 0 筆 |
| 設備維護 | 是 | `c:maintenance` 與 3 個下位 | 0 筆 | 6 筆 |

查「預防保養」時，字典加了 `PM`、`Preventive Maintenance`、`保養`。多找到的 3 筆寫的是 `PM` 與「保養」。其中一筆是「季度會議：PM 說明下一季的機台採購預算」。這筆的 PM 指專案經理，所以它是錯的結果。

### 7.2 retrieval 路徑的結果（2026-12-23 實跑，合成資料）

指令是 `build --retrieval` 與 `query --retrieval`。query 是 `search` 的 keyword mode，查 retrieval part。保養紀錄共 8 筆。

| 查詢 | 展開下位 | 沒用字典 | 用了字典 |
|---|---|---|---|
| 預防保養 | 是 | 1 筆 | 8 筆 |
| 專案經理 | 是 | 1 筆 | 1 筆 |
| PM | 是 | 2 筆 | 8 筆 |
| 設備維護 | 否 | 0 筆 | 0 筆 |
| 設備維護 | 是 | 0 筆 | 8 筆 |

用了字典之後，三個 query 回傳全部 8 筆，也就是整份資料。第 8 節說明這個觀察。

## 8. 已知的限制

- **query 時展開分不出多義。** 展開只看查詢端。原文裡的 `PM` 是哪個意思，展開分不出來。範例裡「季度會議：PM 說明下一季的機台採購預算」被查「預防保養」找到。要分辨原文的意思，要做 annotation。
- **子字串比對可能誤中短縮寫。** 示範的 `contains` 是子字串比對。短的縮寫可能對到別的字，例如 `CA` 可能對到 `CAL`。keyword search 的斷詞不同，結果可能不同。
- **每個 alias 送一次 query。** alias 多時，query 次數也多。「設備維護」展開下位後有 4 個 concept，每個 concept 的每個 alias 都送一次。
- **`traverse` 有上限。** 一次最多走 5 層。一次最多回傳 200 項，node 與 edge 一起算。超過時 `traverse` 截斷結果，但 `expand` 不檢查截斷。所以超過 5 層或超過 200 項的下位 concept 可能漏掉。
- **`expand` 用完全相等比對查詢文字。** 查詢是一整句話時，字典找不到它。Agent 要自己先取出詞，再呼叫 `expand`。
- **`primary` 只能標一個主要的意思。** 它不能依 project、文件類別或上下文改。
- **展開詞沒有權重。** 原查詢文字與展開的 alias 一樣重要。
- **keyword search 上展開會降低精確度。** retrieval 路徑用了字典之後，「預防保養」「PM」「設備維護（展開下位）」都回傳全部 8 筆，也就是整份資料。rdb 路徑的子字串比對，同樣的 query 只回傳 4 筆（「預防保養」「PM」）與 6 筆（「設備維護」展開下位）。原因還沒有查。可能是 keyword search 對中文的斷詞，讓只有部分相符的紀錄也被回傳。範例只有 8 筆，`search` 也沒有設分數門檻，這也可能有關。這個結果表示，query 時展開在 keyword search 上可能降低精確度。要用人工標記的 query 集量過，才知道實際的影響。
- **量測太少。** 第 3 期還沒做。示範只有 8 筆合成資料，不能代表效果。

## 9. 還沒做的事

- annotation：平台比對 alias，把結果寫進 part 旁邊的附表。這是新方向的 ontology 管理，見 [`platform-flow.md`](https://github.com/yiting-tom/KnowledgeManagementPlatform/blob/b7acd51/docs/artifact/platform-flow.md)（舊版）。
- MCP 的 concept 選項：query 帶 concept，回應列出展開的 concept 與 alias。
- 設定：每個 project 用哪份字典、用哪個版本。
- 字典的 grant 與受限的字典。
- concept 的停用與取代關係。
- 用人工標記的題目量效果（第 3 期）。
- 查明 retrieval 路徑回傳全部 8 筆的原因（第 8 節）。

成熟系統的做法與對設計的建議，見研究紀錄 [`../experiments/ontology-research.md`](../experiments/ontology-research.md)。
