# 通用 OKF Compose：任何成品的部件 → OKF 成品

投影片：[`slides-okf-conversion.html`](../../slides-okf-conversion.html)（報告轉換方法）、[`slides-developer.html`](../../slides-developer.html) 第 37–46 張（給開發者）。

| | |
|---|---|
| 狀態 | 2a（完整性）已實作，並已在平台上驗證（2026-12-17，0.2.0，見第 8 節）。四種型別都轉換，含 retrieval。`title` 提示。規模量測（2b）已量到約 50,000 筆，上限還沒訂。`parts` 等提示與 `search` 部件帶入來源段落（2c 改善）、評估淘汰專用 OKF Compose（2d 收尾）還沒做 |
| 讀者 | 想把自己的成品多提供一份 OKF 的 pipeline 提供者。想知道 OKF 成品怎麼來的取用方 |
| 程式 | `packages/kmp-sdk/src/kmp/okf_any.py`（轉換規則，plugin 與平台共用）、`plugins/compose_okf_any/`（`core.compose.okf_any`，讀設定並呼叫規則）、`packages/kmp-sdk/src/kmp/okf.py`（寫出 OKF 與檢查，兩個 OKF Compose 共用） |
| 測試 | `tests/test_okf_any.py`（手寫的合成紀錄）、`tests/test_okf_any_gen.py`（產生器測試，四個保證）、`tests/test_graphrag.py` 的 `test_samples_to_mcp`（端到端）與 `test_okf_any_paths_stable_on_demo`（第一階段的路徑不變） |
| 示範 | `samples/graphrag/okf_any.py`（對已建好的 `graphrag-demo`）、`samples/graphrag/e2e.py build`（從頭建） |
| 決策 | `design-notes.html` D181–D194。平台的效能修正是 D195、D196。實驗紀錄：[`../experiments/okf-conversion.md`](../experiments/okf-conversion.md)。給組長的說明頁：根目錄的 `generic-okf.html` |
| 之後的方向 | 2026-12-23 需求方定了新流程（D215）。平台在 publish 之後把每份 artifact 都轉成 unified OKF artifact。轉換不再由 pipeline 提供者決定。**已實作**（2026-12-25，D237）：`artifact.build` 用同一套規則產生 `okf_bundle`、`okf_links`、`okf_catalog`，不產生 `search`，也不用設定。預設 pipeline 不再用這個 Compose plugin。本頁第 1 節的設定只適用於 plugin，轉換的規則兩者相同。見 [`../artifact/platform-flow.md`](../artifact/platform-flow.md) |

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

## 2. 四個保證

需求方要求支援所有可能的成品（2026-12-17）。「所有可能」無法列舉，所以定義成四個對任何輸入都成立的保證（D187）：

| 保證 | 意思 | 怎麼檢查 |
|---|---|---|
| 不會失敗 | 輸入符合平台的型別定義時，轉換一定完成 | 產生器測試：`convert` 與 `run` 不丟例外 |
| 不漏資料 | 每筆紀錄不是出現在某一頁或附件，就是被明確列為略過 | 對帳：選到的紀錄都在某一檔的 `support` 裡。`run` 的輸入 = 放置的 + `dropped` |
| 一定合規 | 不管來源內容是什麼，輸出都通過 OKF 檢查 | `kmp.okf.check` 違規 0。每個 frontmatter 經 YAML 解析器讀得到 mapping。輸出通過平台寫入時的檢查 |
| 結果固定 | 同樣的輸入（不論順序）產生位元組相同的輸出。頁的路徑不隨資料量變動 | 打亂輸入順序再轉一次，輸出相同。加很多資料後，原有的頁都還在 |

「符合型別定義」指：payload 符合 `kmp.types.CONTAINER_SCHEMAS`，每個部件通過平台寫入時的檢查（`formats._check`：檔案路徑不重複、沒有懸空的邊、同一欄的型別一致）。文字不含 PostgreSQL `jsonb` 存不了的 NUL 字元。

前提：成品只由四種部件型別組成。新增型別時要加規則。

產生器測試（`tests/test_okf_any_gen.py`）只用標準函式庫的 `random`，種子固定。它產生 200 個小成品與 1 個大的成品。小成品涵蓋：

- 圖：環、自己連自己、重複的邊、孤立的點、很多線的點、多種 kind、同一個鍵多筆、props 有巢狀值與 Markdown 符號。
- 鍵：很長、含 `/`、`:`、`#`、`?`、空白、`..`、中文、表情符號、只差大小寫、清理後相撞、等於保留檔名。
- 表：零列、超過內文門檻的列、很多欄、值含 `|` 與換行、顯示名稱相同的欄。
- 檔案：合法與壞掉的 frontmatter、有 frontmatter 沒有 `type`、內文有壞連結、保留檔名、深層路徑、非 `.md`、二進位檔。
- 段落：三種去處都有。文字含 `# 標題`、`[^1]`、`---`、HTML、未關閉的圍欄。`refs` 指到不在來源清單的部件、不存在的鍵、列。
- 跨部件：`refs` 成環、同一個鍵多筆、空的部件、別的 composer 的紀錄、不認得的型別、非現行的紀錄。

失敗時訊息帶種子。在 Python 中執行 `tests.test_okf_any_gen.case(種子)` 可以重現。

## 3. 三個設計原則

D188 定了三個原則：

1. **每筆紀錄都有一個不需要任何條件的去處**：點 → 自己一頁（葉子併進上層頁）。列 → 表頁。檔案 → 附件或概念頁。段落 → 第 4.4 節。
2. **來源內容一律當成不透明的資料**：只搬動，不解讀。
3. **不認得的東西要回報**：不能默默丟掉。不認得的紀錄型別列在 `dropped`，另有 `okf_unknown_type` 檢查。不認得的部件型別寫進根目錄 `index.md` 的 `x-kmp-skipped`。

分頁只由結構與設定決定，不由資料量決定（D189）。內文可以只放前段，完整資料放旁邊的附件。

## 4. 每種型別的轉換規則

每個來源部件放在 bundle 的同名目錄下。

| 來源 | 轉成 | 路徑 |
|---|---|---|
| graph 的點 | 一個鍵一頁。`type` 取 `kind`。標題依序找 props 的 `title`、`name`、`code`，都沒有就用鍵。內文以表格列出 props。同一個鍵有多筆時每筆一節 | `<部件>/<kind>/<鍵>.md` |
| graph 的邊 | 起點頁中「## <邊的種類>」一節，每個目標一行。重複的邊只列一行。frontmatter 的 `x-kmp-relations` 保留種類 | 在起點頁裡 |
| rdb 的列 | 一張表一頁，Markdown 表格。第一欄是列的鍵，表頭用顯示名稱（`labels`），沒有時用欄名。最後一欄「出處」放註腳 | `<部件>/<表>.md` |
| files 的 `.md`，frontmatter 確定是 mapping 且有字串的 `type` | 原樣帶入，frontmatter 加一行註解 `# x-kmp-copied` | `<部件>/<原路徑>` |
| files 的其他 `.md` | 包成 `type: document` 的概念頁。標題取第一個「# 」標題，沒有就用檔名。原文放在頁的最後（第 6 節） | `<部件>/<原路徑>` |
| files 的非 `.md`、二進位檔 | 附件，原樣帶入。不是概念。二進位檔的路徑以 `.md` 結尾時加 `.bin` | `<部件>/<原路徑>` |
| retrieval | 三種去處，見 4.4 | 見 4.4 |

### 4.1 跨部件的規則

- **`refs` → 連結**。每個目標部件一節「## <部件名>」。連結文字是目標的鍵（D185）。目標是 graph 時連到點的頁，是 rdb 時連到表的頁，是 files 時連到檔，是 retrieval 時連到段落所在的頁。目標不存在時寫「這個部件沒有這個鍵」或「不在這份 OKF 的來源部件」，不連結。
- **`locators` → `sources[]` 與註腳**。每個（來源、頁）一筆，`id` 是 `<來源 id>-p<頁>`。註腳標籤等於 `id`。含原文的文件頁不用註腳（第 6 節）。
- **`sources[].resource`**：bundle 裡有來源文件頁時，填它以 `/` 開頭的路徑。沒有時填 `kmp:source/<來源 id>`（D186）。
- **frontmatter**：值以 JSON 寫。JSON 是 YAML 的子集。YAML 不收的字元（DEL、C1 控制字元等）寫成 `\uXXXX`。`generated.by` 是 `core.compose.okf_any/<版本>`。擴充欄位：`x-kmp-key`、`x-kmp-part`、`x-kmp-relations`、`x-kmp-merged`、`x-kmp-skipped`。

### 4.2 路徑

規則只由這筆 conversions 的身分集合決定，與輸入順序無關（D189、D193）：

1. 每段路徑只留文字（含中文）、數字、`-`、`.`、`_`，其餘換成 `_`。一段最多 200 位元組。`lot:LT-24107` 成為 `lot_LT-24107`。
2. 整條路徑超過 440 位元組時，改放 `<部件>/_long/<雜湊>_<檔名前段><副檔名>`。平台的上限是 512 字元。
3. 只差大小寫的目錄併成一個，用排序最前的寫法。
4. 保留檔名不分大小寫改名：`index.md` → `index.source.md`、`LOG.md` → `LOG.source.md`。
5. 路徑不分大小寫相同，或與目錄同名時：身分排序最前的保留原名，其他在檔名後加 `_<雜湊前 8 碼>`。

例外：加了雜湊的鍵，在排序更前的相撞鍵出現或消失時會換路徑。

### 4.3 葉子併進上層頁

圖的點預設每個鍵一頁。結構上的葉子例外，它併進唯一的上層頁（D182）。葉子要同時符合四個條件：

1. 這個鍵只有一筆紀錄。
2. 沒有往外的邊。
3. 只有一條邊指向它。
4. 這筆 conversions 列的任何來源部件，都沒有參照（`refs`）指向它。retrieval 部件的參照也計入。

上層頁在那條邊的種類一節下，以「### <葉子的標題>（<kind>）」放葉子的 props。frontmatter 的 `x-kmp-merged` 列出併進來的鍵。沒有任何邊的點不是葉子。它自成一頁。

### 4.4 段落（retrieval）

只看結構，三種去處（D192）：

| 情況 | 去處 |
|---|---|
| 只指到 1 個目標，且目標有自己一頁（圖的非葉子點，或包成概念頁的文件） | 併進目標頁的「## 段落」一節 |
| 有鍵，但指到多個目標、沒有目標，或目標沒有可併入的頁（表的列、附件、原樣帶入的頁、不存在的鍵） | 自己一頁 `<部件>/<鍵>.md`，`type: passage`，連到各目標 |
| 沒有鍵 | 依來源分組：一份來源一頁 `<部件>/_sources/<來源>.md`，依頁碼排序。沒有來源位置的放 `<部件>/_sources/_none.md` |

每段一節：標題、圍欄裡的原文、出處。標題取第一個「# 」標題，沒有就用鍵，再沒有就用「<來源>，第 <頁> 頁」。同一個鍵的多段放在同一頁。

### 4.5 輸出的順序

所有輸出明確排序（D193）。平台把紀錄存成 `jsonb`，讀回時鍵依長度、再依位元組排序。所以：

- 表頁的欄、props 的列：先依 UTF-8 長度，再依位元組。與平台讀回時相同，在記憶體中也一樣。
- 表的列依鍵、再依紀錄 id。邊依種類、目標、紀錄 id。沒有鍵的段落依頁碼、再依紀錄 id。
- 頁與檔依路徑。

## 5. 大的表、大的清單、大的目錄

一頁的一個清單最多在內文列 50 筆（D191）。清單有五種：表的列（`rows`）、往外的邊與併入的葉子（`links`）、參照（`refs`）、併入的段落（`passages`）、同一個鍵的多筆點（`records`）。

超過 50 筆時：

- 內文列出前 50 筆，最後一行連到附件。表頁另加一行「欄位：」說明欄名與顯示名稱。
- 完整清單寫進附件 `<頁去掉 .md>.<清單>.<n>.csv`。每檔最多 200 列，n 從 1 起。
- 頁的 `support` 只含內文列出的紀錄。附件的 `support` 是它裝的紀錄。

頁的路徑不變。`.1.csv` 出現後一直在，資料變多時只新增 `.2.csv`。同一筆紀錄落在哪個附件，可能隨資料量改變。

`index.md` 的條目超過 200 個時（D190），只列子目錄與頁數，再加一個條目「本目錄的 N 個檔與 M 個子目錄」連到 `./`。子目錄也超過 200 個時不列子目錄。完整目錄用 MCP 的 `list` 取得。

## 6. 來源文字的隔離

來源的文字不能改變頁的結構，也不能與轉換產生的註腳相撞（D188）。做法依文字放的位置：

| 位置 | 做法 |
|---|---|
| 單行：props 的值、表的值、鍵、標題、連結文字 | `okf.text`：換行換成空白，反斜線跳脫 `\`、`` ` ``、`|`、`[`、`]`、`<`。跳脫後不會變成連結、註腳、程式碼、HTML，也不會切開表格 |
| 段落的文字 | `okf.fence`：放進圍欄。圍欄的反引號比文字中最長的一串多一個，所以任何文字都關不掉它 |
| 包成概念頁的 `.md` 的原文 | 放在頁的最後，前一行是 `<!-- x-kmp-source -->`（`okf.SOURCE`）。後面沒有轉換產生的內容，所以未關閉的圍欄或 HTML 吃不到它。這種頁不用註腳，出處只在 frontmatter 的 `sources` |
| 已是概念頁的 `.md` | 原樣帶入，frontmatter 加一行 YAML 註解 `# x-kmp-copied`（`okf.COPIED`） |

frontmatter 只在能確定是 YAML mapping 時才原樣帶入。`okf.parse` 只接受這些寫法：`鍵: 值`，值是 JSON 或不需引號的字串。`鍵:` 下面一層縮排相同的清單或 mapping。其他寫法一律包成新的概念頁，原文當內文，不會遺失。

`okf.check` 因此分得出兩種內容：

- 轉換產生的內容：連結必須解析得到，註腳標籤必須對到 `sources[].id`。
- 來源內容：圍欄裡、`SOURCE` 之後、帶 `COPIED` 的整份檔。連結與註腳不檢查。規格允許壞掉的連結（§6.1）。

## 7. OKF 成品的四個部件

| 部件 | 型別 | 內容 |
|---|---|---|
| `bundle` | files | 概念頁、附件（含 CSV）、各層 `index.md` |
| `links` | graph | 一個概念頁一個點，鍵是概念 id（路徑去掉 `.md`），`refs` 指到 `bundle` 的檔。頁之間的每個連結一條邊：來自 graph 的邊沿用種類，來自 `refs` 的是 `links_to`。只算內文列出的連結 |
| `search` | retrieval | 一個概念頁一段：標題、type、內文。文字 JSON 編碼後最多 16,000 位元組，超過時只取前段（`SEARCH_MAX`，見第 10 節） |
| `catalog` | rdb | 表 `concepts`：一個概念頁一列（`id`、`path`、`type`、`title`、`source_part`、`sources` 出處數、`links` 連到的頁數） |

### 7.1 依據（`support`）

規則：一頁不能抄寫另一筆紀錄的內容，除非把那筆紀錄列為這一頁的依據（D185）。

- 點的頁：這個鍵的紀錄、內文列出的邊與葉子、併入的段落。
- 表的頁：內文列出的列。附件：它裝的紀錄。
- 檔的頁：那個檔，加上併入的段落。段落的頁：它的段落。
- `index.md`：列出的每一項的主要紀錄（D190）。頁的主要紀錄是它的第一筆紀錄。

平台在發佈時沿 `support` 算出 `lineage_ids`，最多 4096 個。`run` 依一層上游估計每一檔的依據數，超過時回報 `okf_lineage` 警告。撤回一筆上游紀錄時，用到它的頁都會被藏起來。現況：MCP 的撤回過濾還沒有接上（`mcp_server.py` 的 `HIDDEN` 是空的）。

## 8. 示範資料上的結果

### 8.0 2a 在平台上的驗證（2026-12-17，0.2.0）

`samples/graphrag/okf_any.py` 在 `graphrag-demo` 再發佈兩份成品，版本是 `2026-12-17.3`。

| 成品 | `bundle` 檔數 | 概念頁 | `index.md` | `links` 筆數 | 段落 | OKF 檢查 | 表頁的欄序 |
|---|---|---|---|---|---|---|---|
| `graphrag-demo/okf-graphrag` | 58 | 41 | 17 | 201 | 併入 0 段，自成一頁 12 段，依來源分組 2 頁 | 從儲存讀回，違規 0 | 7 張表，平台上與記憶體中相同 |
| `graphrag-demo/okf-aas` | 81（含附件 `aas.json`） | 71 | 9 | 230 | 併入 19 段（併進 shell 與 submodel 的頁） | 從儲存讀回，違規 0 | 1 張表，平台上與記憶體中相同 |

說明：

- graphrag 多了 14 頁：12 頁是 `communities` 的段落（有鍵，沒有目標），2 頁是 `passages` 依來源分組的頁（沒有鍵）。
- aas 的頁數不變，因為 19 段都只指到 1 個有自己一頁的點。
- 欄序的比較：把每列 `values` 的鍵倒過來，在記憶體中再轉一次。表頁與平台讀回的位元組相同。
- 第一階段的 122 個路徑全部還在（`test_okf_any_paths_stable_on_demo`）。

測試：`KMP_DRIVER=tests.acceptance.fake:make uv run pytest -q` 有 199 個通過，2 個失敗，0 個跳過。2 個失敗與第一階段相同（8.1 節）。產生器測試 3 個，約 41 秒：200 個小成品約 24 秒，大的成品約 12 秒。

### 8.0.1 大的合成成品在平台上發佈（2026-12-17）

測試 project `okf-any-big-test` 放進產生器的大成品與一份刁鑽的小成品，共 20,292 筆紀錄：5,000 個點（一個點有 3,000 條往外的邊）、3,000 列的表、6,000 個檔、500 段併進同一頁的段落。

| 步驟 | 結果 |
|---|---|
| `run_unit` | 成功，產生 40,504 筆紀錄，0 個檢查訊息，374 秒 |
| 發佈 `okf-any-big-test/okf-gen` | 成功，版本 `2026-12-17.1`，1,112 秒 |
| `bundle` | 9,636 個檔。`lineage_ids` 最多 355 筆（上限 4096） |
| `links`、`catalog` | 11,738 筆與 9,565 筆。`lineage_ids` 最多 123 筆 |
| MCP `list` | 根目錄列出各部件的目錄。`f/docs` 可分頁列出 6,000 個檔 |
| MCP `read` | `f/docs/index.md` 只寫「本目錄的 6000 個檔與 0 個子目錄」。很多線的點的頁與它的第 15 個 CSV 附件都讀得到 |
| MCP `traverse`、`search`、`select` | 都有結果。`select` 依 type 計數：document 6,001 頁 |
| 清除 | 成品與 project 都已刪除 |

第一次發佈失敗。Milvus 拒絕一筆 `search` 紀錄：`meta` 是 67,565 位元組，上限 65,536。那筆是 3,000 列的表頁，文字取前 60,000 位元組。修正：`search` 的文字 JSON 編碼後最多 16,000 位元組（`SEARCH_MAX`）。上游很多時仍可能超過。2026-12-18 平台已修正（D194，見 8.0.2 節）。

### 8.0.2 平台把上游清單移出檢索索引的 `meta` 之後（2026-12-18，D194）

平台改了 retrieval 部件的存法：`meta` 只放 envelope，上游清單存在同名的 PostgreSQL schema。修正前，一筆有 2,000 筆上游紀錄與 2,000 個來源的紀錄，`meta` 是 226,231 位元組，Milvus 拒絕整次寫入。修正後在平台上重跑：

| 案例 | 結果 |
|---|---|
| 8.0.1 的大成品（20,292 筆來源紀錄） | `run_unit` 376 秒，產生 40,504 筆。發佈成功，1,129 秒。`search` 9,565 筆，上游紀錄最多 119 筆 |
| 一個點的依據有 2,500 筆不同的上游紀錄（180 個來源位置） | `run_unit` 不到 1 秒。發佈成功，9 秒。`search` 那一筆的上游紀錄 2,502 筆，`lineage_ids` 2,522 個。上游清單約 122,000 位元組，修正前會被拒 |
| MCP | 兩個案例的 `search`、`read` 都讀得到。3,000 列的表頁（8.0.1 第一次失敗的那一筆）也查得到 |
| 清除 | 兩個測試 project 都已刪除 |

大成品的發佈時間（粗略分段，各段有重疊）：

| 段落 | 秒 |
|---|---|
| 讀 Compose 的全部紀錄（`storage.records`，1 次） | 423 |
| 把紀錄變成 item（`artifact.item`，40,504 次），幾乎全花在沿 `support` 追上游（`storage.get`，334,592 次） | 579 |
| 寫入四個部件（`formats.write`）：files 38、retrieval 4、rdb 2、graph 2 | 46 |
| 寫入前的檢查（`formats._check`） | 4 |

時間主要花在讀紀錄與逐筆追上游，不在寫入。D194 只動寫入，所以發佈時間與 8.0.1 的 1,112 秒相近。這一輪不做效能優化。2026-12-18 的後續修正見 8.0.3 節。

### 8.0.3 平台加快轉換與發佈之後（2026-12-18，D195、D196）

平台改了兩處（D195、D196）：

- 每筆紀錄原本帶這次全部輸入的 id 清單。大成品每筆約 293 KB，合計約 11.87 GB（推估）。現在清單一次執行只存一份，紀錄只帶雜湊 `lineage.inputs_fp`。
- 發佈時同一個上游紀錄原本被讀很多次。現在一次發佈內每個 id 只讀一次。

同一份大成品（20,292 筆來源紀錄）在平台上重量（實測）：

| 項目 | 修正前 | 修正後 |
|---|---|---|
| 轉換（`run_unit`） | 380 秒 | 6.0 秒 |
| 發佈 | 1,158 秒 | 47.5 秒 |
| 發佈時 `storage.get` | 334,592 次 | 20,350 次 |
| PostgreSQL 增加 | 3,122 MB | 106 MB |
| 記憶體峰值 | 9,176 MB | 954 MB |

四個部件的內容與每筆的 `lineage_ids` 與修正前逐位元組相同。`graphrag-demo` 的兩份 OKF 成品也相同，發佈各從 14 秒與 23 秒降到約 2.3 秒。約 50,000 筆的合成成品：轉換 16.7 秒，發佈 129.9 秒。修正後的發佈時間大多花在寫入 `bundle`（大成品 47.5 秒中的 34.5 秒）。完整數字與方法見 [`../experiments/okf-conversion.md`](../experiments/okf-conversion.md) E5。量測腳本：`samples/graphrag/okf_bench.py`。

### 8.1 第一階段在平台上的驗證（2026-12-17，0.1.0）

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

### 8.2 來源 id

平台上的來源 id 是來源版本 id，不是檔名。在這次的示範資料中，`sample-01` 是 `v_25bcdd02a30c`，`sample-02` 是 `v_2a21a8d9ff4a`。所以 `sources[].id`、註腳標籤、連結文字、`resource` 的路徑與 `sources/` 的檔名都用 `v_…`，例如 `v_25bcdd02a30c-p4`、`/sources/v_25bcdd02a30c.md`。

第一階段的表頁，欄序在平台上與在記憶體中不同。原因已確認：平台把紀錄存成 `jsonb`，讀回時鍵先依長度、再依位元組排序。0.2.0 改用同一個順序排欄（D193），兩邊一致。

### 8.3 第一階段的筆數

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

## 9. 怎麼跑

```text
uv run pytest -q tests/test_okf_any.py           # 手寫的合成紀錄，不需儲存服務
uv run pytest -q -s tests/test_okf_any_gen.py    # 產生器測試：四個保證，印出案例數與時間，不需儲存服務
uv run python samples/graphrag/e2e.py build      # 從頭建，含 okf-graphrag、okf-aas（需要三個儲存服務）
uv run python samples/graphrag/okf_any.py        # 對已建好的 graphrag-demo 加上兩份 OKF 成品，印出統計並經 MCP 讀
uv run python samples/graphrag/okf_bench.py big  # 量大的合成成品的轉換與發佈（small、big、large），結束時刪掉測試 project
```

`okf_any.py` 保留 project 原有的設定，只加上 `core.compose.okf_any` 的 `conversions`。它不刪除、不覆蓋既有的成品。每次執行會發佈新的內容版本，做出加工版本，並 release 它。

## 10. 已知限制

- **只能轉同一個 project 的成品**（D181）。D215 改成 publish 之後由平台轉換，實作時要處理這一點。
- **依據數可能超過平台上限**：平台算 `lineage_ids` 時沿 `support` 追到全部上游，最多 4096 個。轉換限制了每一檔直接依據的紀錄數（第 5 節），但看不到更上游。上游很寬又不重疊時仍可能超過，發佈會失敗。`run` 依一層上游估計，超過時回報 `okf_lineage` 警告。要完全保證，平台要改（待需求方決定）。
- **附件的內容位置會變**：頁與 `.1.csv` 的路徑不變，但同一筆紀錄落在哪個 CSV 可能隨資料量改變（D191）。
- **相撞的鍵**：加了雜湊的鍵，在排序更前的相撞鍵出現或消失時會換路徑（D189）。
- **段落以程式碼的樣子顯示**：圍欄保證隔離，代價是不套用 Markdown（D188）。
- **文件頁沒有逐句的註腳**：出處只在 frontmatter 的 `sources`（D188）。
- **frontmatter 寫法太複雜的 `.md` 不原樣帶入**：例如多層巢狀、多行字串、錨點。它們包成新的概念頁，原文在內文裡（D188）。
- **已有 frontmatter 但沒有 `type` 的 `.md`**：包成概念頁時，舊的 frontmatter 留在原文裡。
- **表頁的欄序不是提供者寫的順序**：依長度再依位元組排序（D193）。
- **`search` 部件一頁一段**：長頁只索引前段，JSON 編碼後最多 16,000 位元組。
- **檢索索引的 `meta` 上限**：Milvus 的 JSON 欄位 `meta` 最多 65,536 位元組。2026-12-18 起（D194），平台只把 envelope 放進 `meta`：`search` 一筆的整個 payload 與來源位置。上游清單改存在 PostgreSQL，所以上游紀錄的筆數不再受這個上限限制。來源位置依（來源, 頁）去重，一個約 30–50 位元組。文字最多 16,000 位元組（`SEARCH_MAX`），所以約有 49,000 位元組留給來源位置，約 900 個不同的頁。超過時，平台在寫入前拒絕發佈，錯誤說出哪一筆與實際大小。
- **註腳只有來源 id 與頁**。轉換不看內容，所以不知道文件標題。
- **標題用鍵**：AAS 的子模型與元素沒有 `title`、`name`、`code`，標題是鍵。`title` 提示可以加 `idShort`。
- **同一份文件可能出現多次**：GraphRAG 的文件同時是 `entities/document/` 的點頁與 `sources/` 的檔頁。重複的是 graph 的點（`kind: document`），不是段落。處理方式：用「哪些點成頁」的提示（`parts`）不讓 `document` 的點各自成頁（2c）。2026-12-18 更正：原本寫「用段落的 `mode: skip` 略過」，那個提示只管段落，處理不了重複的點。
- **撤回還沒有在 MCP 上驗證**：`mcp_server.py` 的 `HIDDEN` 是空的（D185）。

## 11. 還沒做的事

| 段 | 內容 |
|---|---|
| 2a 完整性 | 已完成（第 8.0 節） |
| 2b 規模量測 | 量測更大的成品（時間、記憶體、發佈的依據數），訂出規模上限。2026-12-18 已量到約 50,000 筆（實驗紀錄 E5），上限還沒訂 |
| 2c 改善 | 四個提示：`parts`（哪些 kind 成頁、哪種邊代表「包含」）、表的 `embed`、段落的 `mode`、連結文字用標題（D185）。`search` 部件改成帶入來源的段落（一頁多段），不再只索引長頁的前段 |
| 2d 收尾 | 評估淘汰現有的 `core.compose.okf`（D183） |
| 其他 | 在表的紀錄加欄位順序清單，保留提供者的欄序（D193） |
