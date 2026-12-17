# 通用 OKF Compose：任何成品的部件 → OKF 成品

| | |
|---|---|
| 狀態 | 第一階段已實作，並已在平台上驗證（2026-12-17，見第 7 節）。graph、rdb、files 的預設轉換，`title` 提示。retrieval 的轉換與 `parts` 提示在第二階段 |
| 讀者 | 想把自己的成品多提供一份 OKF 的 pipeline 提供者。想知道 OKF 成品怎麼來的取用方 |
| 程式 | `plugins/compose_okf_any/`（`core.compose.okf_any`）、`packages/kmp-sdk/src/kmp/okf.py`（寫出 OKF 與檢查，兩個 OKF Compose 共用） |
| 測試 | `tests/test_okf_any.py`（合成紀錄，不需儲存服務）、`tests/test_graphrag.py` 的 `test_samples_to_mcp`（端到端，儲存服務連不到時略過） |
| 示範 | `samples/graphrag/okf_any.py`（對已建好的 `graphrag-demo`）、`samples/graphrag/e2e.py build`（從頭建） |
| 決策 | `design-notes.html` D181–D186。給組長的說明頁（做法與成果）：根目錄的 `generic-okf.html` |

提供者的 Compose 先產生紀錄。每筆紀錄屬於四種部件型別之一：graph、rdb、files、retrieval。通用 OKF Compose 讀這些紀錄。它只看型別，不看內容，輸出一份 OKF 成品。

```text
提供者的 Compose ──紀錄──┬─→ 發佈 → 提供者原本的成品（例如 graphrag-demo/graphrag）
                         └─→ core.compose.okf_any ──紀錄──→ 發佈 → OKF 成品（例如 graphrag-demo/okf-graphrag）
```

它讀的是 Compose 的紀錄，不是已發佈的成品（D181）。所以來源與 OKF 成品要在同一個 project。

## 1. 怎麼設定

設定是清單 `conversions`。一筆代表「一份來源成品的部件 → 一份 OKF 成品」（D184）。

```yaml
core.compose.okf_any:
  conversions:
    - label: graphrag                 # 輸出紀錄的 part。發佈時四個部件都用它當 label
      sources:                        # 與 publish_parts 的 parts 同形
        - {name: entities,    type: graph,     composer: core.compose.graphrag}
        - {name: attributes,  type: rdb,       composer: core.compose.graphrag}
        - {name: passages,    type: retrieval, composer: core.compose.chunks}
        - {name: communities, type: retrieval, composer: core.compose.graphrag, label: communities}
        - {name: sources,     type: files,     composer: core.compose.graphrag}
    - label: aas
      title: [title, name, code]      # 選填的提示：標題欄位的順序
      sources: [...]
```

- `label` 要符合部件名的規則（小寫英文字母開頭，最多 24 字元）。
- `sources` 的 `name` 是來源成品的部件名。其他紀錄的 `refs` 用這個名字指到部件。
- 一筆可以列不同 Compose 的部件。上例的 `passages` 來自 `core.compose.chunks`。
- 預設 `conversions: []`，不轉換任何東西。

發佈時，四個部件都以 `composer: core.compose.okf_any` 與該筆的 `label` 選紀錄：

```python
[{"name": "bundle",  "type": "files",     "composer": "core.compose.okf_any", "label": "graphrag"},
 {"name": "links",   "type": "graph",     "composer": "core.compose.okf_any", "label": "graphrag"},
 {"name": "search",  "type": "retrieval", "composer": "core.compose.okf_any", "label": "graphrag"},
 {"name": "catalog", "type": "rdb",       "composer": "core.compose.okf_any", "label": "graphrag"}]
```

`samples/graphrag/e2e.py` 的 `okf_any_parts(label)` 產生這份清單。

## 2. 每種型別的轉換規則

每個來源部件放在 bundle 的同名目錄下。

| 來源 | 轉成 | 路徑 |
|---|---|---|
| graph 的點 | 一個點一頁。`type` 取 `kind`。標題依序找 props 的 `title`、`name`、`code`，都沒有就用 `key`。內文以表格列出 props | `<部件>/<kind>/<鍵>.md` |
| graph 的邊 | 起點頁中「## <邊的種類>」一節，每條邊一個連結。frontmatter 的 `x-kmp-relations: [{kind, to}]` 保留種類 | 在起點頁裡 |
| rdb 的列 | 一張表一頁，Markdown 表格。第一欄是列的鍵，表頭用顯示名稱（`labels`），沒有時用欄名。最後一欄「出處」放註腳 | `<部件>/<表>.md` |
| files 的 `.md`，已有 `type` | 原樣帶入 | `<部件>/<原路徑>` |
| files 的其他 `.md` | 包成 `type: document` 的概念頁。標題取第一個「# 」標題，沒有就用檔名。原文不動，後面加出處與參照 | `<部件>/<原路徑>` |
| files 的非 `.md` | 附件，原樣帶入。不是概念 | `<部件>/<原路徑>` |
| retrieval | 第一階段不轉換（見第 6 節） | 無 |

跨部件的規則：

- **`refs` → 連結**。每個目標部件一節「## <部件名>」。目標是 graph 時連到點的頁，是 rdb 時連到表的頁，是 files 時連到檔。
- **`locators` → `sources[]` 與註腳**。每個（來源、頁）一筆，`id` 是 `<來源 id>-p<頁>`。註腳標籤等於 `id`。註腳文字只寫來源 id 與頁，因為轉換不看內容。
- **`sources[].resource`**：bundle 裡有來源文件頁時，填它以 `/` 開頭的路徑。沒有時填 `kmp:source/<來源 id>`（D186）。「來源文件頁」指 files 部件中檔名（去掉 `.md`）等於來源 id 的檔。
- **路徑安全化**：每段路徑只留文字（含中文）、數字、`-`、`.`、`_`，其餘換成 `_`。`lot:LT-24107` 成為 `lot_LT-24107`。`:` 一定要換掉，否則連結會被當成 URI 的 scheme。同名時加 `_2`、`_3`。連結以百分比編碼。
- **保留檔名**：`index.md`、`log.md` 改名為 `index.source.md`、`log.source.md`。各層的 `index.md` 由這個 Compose 自己產生。
- **frontmatter**：值以 JSON 寫。JSON 是 YAML 的子集。`generated.by` 是 `core.compose.okf_any/<版本>`。擴充欄位用 `x-kmp-key`、`x-kmp-part`、`x-kmp-relations`、`x-kmp-merged`、`x-kmp-skipped`。
- **index.md**：根目錄的帶 `okf_version`、`title`（等於 `label`）。子目錄的沒有 frontmatter，每項 `* [標題](檔) - type`。

## 3. 葉子併進上層頁

圖的點預設每個點一頁。結構上的葉子例外，它併進唯一的上層頁（D182）。葉子要同時符合三個條件：

1. 沒有往外的邊。
2. 只有一條邊指向它。
3. 這筆 `conversions` 列的任何來源部件，都沒有參照（`refs`）指向它。retrieval 部件第一階段不轉換，但它的參照照樣計入。所以第二階段接上 retrieval 時，頁的路徑不變。

上層頁在那條邊的種類一節下，以「### <葉子的標題>（<kind>）」放葉子的 props。frontmatter 的 `x-kmp-merged` 列出併進來的鍵。

沒有任何邊的點不是葉子。它自成一頁，資料不丟。

## 4. 連結文字與 support

規則：一頁不能抄寫另一筆紀錄的內容，除非把那筆紀錄列為這一頁的依據（`support`）（D185）。依這個規則：

- 連結文字是目標的鍵（例如 `rule:R-117`、`sample-01/p4/r2`）。鍵本來就在這一頁的來源紀錄裡，所以不用把目標列進 `support`。
- 點的頁：`support` 是這個點、起點是它的邊、併進來的葉子。
- 表的頁：`support` 是表的全部列。
- 檔的頁：`support` 是那個檔。
- `index.md` 列出頁的標題，所以 `support` 是它底下全部的紀錄。根目錄的 `index.md` 依據全部的紀錄。

平台在發佈時沿 `support` 算出 `lineage_ids`。所以撤回一筆上游紀錄時，用到它的頁都會被藏起來。一頁合併多筆紀錄時，撤回其中一筆會藏起整頁，也藏起 `index.md`。這是「多藏」，補救是重跑 Compose 再發佈。

**現況**：MCP 的撤回過濾還沒有接上（`mcp_server.py` 的 `HIDDEN` 是空的）。所以上面兩點還沒有在 MCP 上驗證過。

## 5. OKF 成品的四個部件

| 部件 | 型別 | 內容 |
|---|---|---|
| `bundle` | files | 概念頁、附件、各層 `index.md` |
| `links` | graph | 一個概念頁一個點，鍵是概念 id（路徑去掉 `.md`），`refs` 指到 `bundle` 的檔。頁之間的每個連結一條邊：來自 graph 的邊沿用種類，來自 `refs` 的是 `links_to` |
| `search` | retrieval | 一個概念頁一段：標題、type、內文 |
| `catalog` | rdb | 表 `concepts`：一個概念頁一列（`id`、`path`、`type`、`title`、`source_part`、`sources` 出處數、`links` 連到的頁數） |

附件與 `index.md` 不是概念頁，只在 `bundle` 裡。

## 6. 第一階段沒做的事

- **retrieval 的轉換**。retrieval 來源部件會略過，並在三個地方說明：根目錄 `index.md` 的 `x-kmp-skipped`、執行紀錄的 `info` 檢查 `retrieval_skipped`、`dropped` 的理由。
- **`parts` 提示**：哪些 kind 成頁、哪種邊代表「包含」、重複的文件只留一份、表的呈現方式。
- **用標題當連結文字的提示**（D185）。
- 現有 `core.compose.okf` 的淘汰。條件是通用版加提示後，能在示範資料上產生同等的頁（D183）。

## 7. 示範資料上的結果

### 7.1 平台上的驗證（2026-12-17）

`samples/graphrag/okf_any.py` 在 `graphrag-demo` 發佈兩份成品。兩份的版本都是 `2026-12-17.1`。每份有四個部件：`bundle`（files）、`links`（graph）、`search`（retrieval）、`catalog`（rdb）。

| 成品 | `bundle` 檔數 | 概念頁 | `search` 筆數 | OKF 檢查 |
|---|---|---|---|---|
| `graphrag-demo/okf-graphrag` | 41 | 27 | 27 | 從儲存讀回 41 個檔，執行 `kmp.okf.check`：違規 0 |
| `graphrag-demo/okf-aas` | 81（含附件 `aas.json`） | 71 | 71 | 端到端測試執行檢查，測試通過 |

經 MCP 讀 `okf-aas`：

| 工具 | 部件 | 讀到的內容 |
|---|---|---|
| `list` | `bundle` | 根目錄有 `documents`（8 檔）、`index.md`、`properties`（2 檔）、`structure`（70 檔） |
| `read` | `bundle` | `index.md` 的 frontmatter 有 `okf_version: "0.3"`。`structure/shell/aas_EX-06.md` 的 `type` 是 `"shell"`，`title` 是 `"EX-06"` |
| `traverse` | `links` | 起點 `structure/shell/aas_EX-06`，方向 out，回傳 15 筆。其中有 `has_submodel` 邊到 `sm_EX-06_ReportData`、`sm_EX-06_Relations`、`sm_EX-06_Documentation`，與 `related_to` 邊到 `aas_EX-07` |
| `select` | `catalog` | 表 `concepts` 依 `type` 分組計數：property 30、reference 16、submodel 14、document 5、shell 5、table 1 |

測試：`KMP_DRIVER=tests.acceptance.fake:make uv run pytest -q` 有 193 個通過，2 個失敗，0 個跳過。

- `tests/test_graphrag.py` 通過。它含通用 OKF 的端到端部分。
- `test_1_answers_cite_pages` 失敗。這是既有的失敗。
- `test_service_dagster_publish_mcp` 失敗。原因是示範服務的註冊還留著（`name_taken`），是環境造成的。

既有的成品（`graphrag`、`okf`、`aas`、`naive-rag`、`hybrid-rag`）沒有被改動。

### 7.2 來源 id

平台上的來源 id 是來源版本 id，不是檔名。在這次的示範資料中，`sample-01` 是 `v_25bcdd02a30c`，`sample-02` 是 `v_2a21a8d9ff4a`。所以 `sources[].id`、註腳標籤、連結文字、`resource` 的路徑與 `sources/` 的檔名都用 `v_…`，例如 `v_25bcdd02a30c-p4`、`/sources/v_25bcdd02a30c.md`。

表頁的欄序也不同。平台上 `tbl_55a617ae.md` 的欄序是 page、source、批號、良率、日期、缺陷數、處置。在記憶體中串起 plugin 跑時，欄序是 source、page、批號、日期、缺陷數、良率、處置。原因可能是儲存改變了 `values` 的鍵的順序。

### 7.3 筆數

下表先在記憶體中串起 plugin 跑出。平台上的檔數、概念頁數與 `search` 筆數與下表相同。`links` 的點數與邊數、`index.md` 數、併入的葉子數只在記憶體中跑時數過。

| | GraphRAG（`okf-graphrag`） | AAS（`okf-aas`） |
|---|---|---|
| 來源部件 | entities 18 點、43 邊 · attributes 28 列、7 表 · sources 2 檔 · passages 19 段、communities 12 段（略過） | structure 70 點、89 邊 · properties 30 列、1 表 · documents 6 檔 · descriptions 19 段（略過） |
| 概念頁 | 27（18 點 + 7 表 + 2 文件） | 71（65 點 + 1 表 + 5 文件） |
| 併入的葉子 | 0 | 5（file 元素併進 Documentation 子模型頁） |
| 附件 | 0 | 1（`documents/aas.json`） |
| `index.md` | 14 | 9 |
| 四個部件 | bundle 41 檔、links 27 點 94 邊、search 27 段、catalog 27 列 | bundle 81 檔、links 71 點 159 邊、search 71 段、catalog 71 列 |
| OKF 檢查的違規 | 0 | 0 |

一張概念頁 `entities/lot/lot_LT-24107.md`，從平台上的 `okf-graphrag` 讀回（2026-12-17.1 版，節錄）：

```markdown
---
type: "lot"
title: "LT-24107"
sources: [{"id": "v_25bcdd02a30c-p4", "resource": "/sources/v_25bcdd02a30c.md", "title": "v_25bcdd02a30c，slide 4"}, {"id": "v_2a21a8d9ff4a-p1", "resource": "/sources/v_2a21a8d9ff4a.md", "title": "v_2a21a8d9ff4a，slide 1"}, …]
generated: {"by": "core.compose.okf_any/0.1.0"}
x-kmp-key: "lot:LT-24107"
x-kmp-relations: [{"kind": "co_occurs", "to": "recipe:PLY-ET-03"}, {"kind": "co_occurs", "to": "report:8D-2026-0412"}, {"kind": "co_occurs", "to": "rule:R-117"}, {"kind": "co_occurs", "to": "tool:EX-07"}, {"kind": "mentioned_in", "to": "doc:v_25bcdd02a30c"}, {"kind": "mentioned_in", "to": "doc:v_2a21a8d9ff4a"}]
x-kmp-part: "entities"
---

# LT-24107

| 欄位 | 值 |
|---|---|
| code | LT-24107 |

出處：[^v_25bcdd02a30c-p4][^v_2a21a8d9ff4a-p1][^v_2a21a8d9ff4a-p2][^v_2a21a8d9ff4a-p3][^v_2a21a8d9ff4a-p10]

## co_occurs

- [recipe:PLY-ET-03](../recipe/recipe_PLY-ET-03.md)[^v_2a21a8d9ff4a-p1]
- [report:8D-2026-0412](../report/report_8D-2026-0412.md)[^v_2a21a8d9ff4a-p1]
- [rule:R-117](../rule/rule_R-117.md)[^v_2a21a8d9ff4a-p2]
- [tool:EX-07](../tool/tool_EX-07.md)[^v_2a21a8d9ff4a-p1]

## mentioned_in

- [doc:v_25bcdd02a30c](../document/doc_v_25bcdd02a30c.md)[^v_25bcdd02a30c-p4]
- [doc:v_2a21a8d9ff4a](../document/doc_v_2a21a8d9ff4a.md)[^v_2a21a8d9ff4a-p1][^v_2a21a8d9ff4a-p2][^v_2a21a8d9ff4a-p3][^v_2a21a8d9ff4a-p10]

## attributes

- [v_25bcdd02a30c/p4/r2](../../attributes/tbl_55a617ae.md)
- [v_2a21a8d9ff4a/p1/r1](../../attributes/tbl_4ee148b6.md)
- [v_2a21a8d9ff4a/p10/r6](../../attributes/tbl_8cf9bb5c.md)
- [v_2a21a8d9ff4a/p2/r2](../../attributes/tbl_3ab82f58.md)

## sources

- [v_25bcdd02a30c.md](../../sources/v_25bcdd02a30c.md)
- [v_2a21a8d9ff4a.md](../../sources/v_2a21a8d9ff4a.md)

[^v_25bcdd02a30c-p4]: v_25bcdd02a30c，slide 4
[^v_2a21a8d9ff4a-p1]: v_2a21a8d9ff4a，slide 1
…
```

## 8. 怎麼跑

```text
uv run pytest -q tests/test_okf_any.py           # 不需儲存服務
uv run python samples/graphrag/e2e.py build      # 從頭建，含 okf-graphrag、okf-aas（需要三個儲存服務）
uv run python samples/graphrag/okf_any.py        # 對已建好的 graphrag-demo 加上兩份 OKF 成品，印出統計並經 MCP 讀
```

`okf_any.py` 保留 project 原有的設定，只加上 `core.compose.okf_any` 的 `conversions`。它不刪除、不覆蓋既有的成品。每次執行會發佈新的版本。

## 9. 已知限制

- **只能轉同一個 project 的成品**（D181）。
- **註腳只有來源 id 與頁**。轉換不看內容，所以不知道文件標題。
- **一頁合併多筆紀錄**：撤回其中一筆時整頁看不到，`index.md` 也看不到（D185）。根目錄 `index.md` 的 `support` 是全部紀錄。成品很大時，它的 `lineage_ids` 可能超過平台的上限 4096。
- **標題用鍵**：AAS 的子模型與元素沒有 `title`、`name`、`code`，標題是鍵（`sm:EX-08/Documentation`）。`title` 提示可以加 `idShort`。
- **同一份文件可能出現多次**：GraphRAG 的文件同時是 `entities/document/` 的點頁與 `sources/` 的檔頁。
- **OKF 檢查不是完整的 YAML 解析器**：`kmp.okf.check` 讀本平台寫出的形式（每個值是 JSON）。其他寫法只檢查最上層是不是 mapping。測試另外用 YAML 解析器讀一次。
- **已有 frontmatter 但沒有 `type` 的 `.md`**：包成概念頁時，舊的 frontmatter 留在內文裡。
