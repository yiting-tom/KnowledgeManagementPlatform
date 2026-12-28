# 統一 Hybrid Search RAG Compose：任何成品的部件 → 檢索段落

| | |
|---|---|
| 狀態 | 第一版（0.1.0）已實作。四條規則、`title` 與 `skip` 提示、四個保證的產生器測試、檢索檢查都已完成。示範已在 `graphrag-demo` 發佈（2026-12-18，先用假向量，再用真實向量 bge-m3）。真實向量只跑了 4 個查詢，大成品沒有在平台上發佈（第 10 節） |
| 讀者 | 想把自己的成品多提供一份可以混合檢索的成品的 pipeline 提供者。想知道段落怎麼來、怎麼回到原紀錄的取用方 |
| 程式 | `plugins/compose_rag_any/`（`core.compose.rag_any`，讀設定並呼叫規則）、`packages/kmp-sdk/src/kmp/chunking.py`（段落規則與共用的讀取邏輯，plugin 與平台共用） |
| 平台的加工 | 2026-12-25 起，`artifact.build` 用同一套規則為每份成品產生 `rag_chunks`，不用設定（D237）。只有 `rag_chunks` 有向量。預設 pipeline 不再用這個 Compose plugin。差別：平台不逐列切超過 200 列的表，項目帶 `refs` 指回原項目。見 [`../artifact/platform-flow.md`](../artifact/platform-flow.md) 3.2 |
| 測試 | `tests/test_rag_any.py`（手寫的合成紀錄）、`tests/test_rag_any_gen.py`（產生器測試，四個保證）、`tests/test_rag_any_search.py`（檢索檢查，要 Milvus） |
| 示範 | `samples/graphrag/rag_any.py`（對已建好的 `graphrag-demo`） |
| 決策 | `design-notes.html` D205–D211。實驗紀錄：[`../experiments/rag-conversion.md`](../experiments/rag-conversion.md) |

## 0. 目的

統一 OKF Compose（[`generic-okf-compose.md`](generic-okf-compose.md)）把任何成品轉成 OKF 成品。這個 Compose 的目標相同，輸出換成檢索段落。

提供者的 Compose 先產生紀錄。每筆紀錄屬於四種部件型別之一：graph、rdb、files、retrieval。這個 Compose 讀這些紀錄。它只看型別，不看內容。它把每筆紀錄寫成一或多段文字，發佈後可以用 keyword、vector、hybrid 三種 mode 查。

```text
提供者的 Compose ──紀錄──┬─→ 發佈 → 提供者原本的成品（例如 graphrag-demo/graphrag）
                         ├─→ core.compose.okf_any ──→ 發佈 → OKF 成品（graphrag-demo/okf-graphrag）
                         └─→ core.compose.rag_any ──→ 發佈 → 檢索成品（graphrag-demo/rag-graphrag）
```

它讀 Compose 的紀錄，不讀已發佈的成品（D205，與 D181 相同）。所以來源與檢索成品要在同一個 project。

## 1. 怎麼設定

設定是清單 `conversions`。`sources` 的寫法與 `core.compose.okf_any` 完全相同。同一份清單可以同時給兩個 Compose。

```yaml
core.compose.rag_any:
  conversions:
    - label: graphrag                 # 輸出紀錄的 part。發佈時 chunks 部件用它當 label
      skip: [sources]                 # 選填的提示：這些部件不切段
      sources:                        # 與 core.compose.okf_any 相同
        - {name: entities,    type: graph,     composer: core.compose.graphrag}
        - {name: attributes,  type: rdb,       composer: core.compose.graphrag}
        - {name: passages,    type: retrieval, composer: core.compose.chunks}
        - {name: communities, type: retrieval, composer: core.compose.graphrag, label: communities}
        - {name: sources,     type: files,     composer: core.compose.graphrag}
    - label: aas
      title: [title, name, code]      # 選填的提示：標題欄位的順序
      sources: [...]
```

- 預設 `conversions: []`，不轉換任何東西。
- `title`：圖的點找標題時，依序看 props 的這些欄位。預設 `[title, name, code]`。都沒有時用鍵。
- `skip`：列出的部件不切段。它的每筆紀錄列在 `dropped`，原因是「<部件>：設定 skip 列出這個部件，不切段」。`skip` 列了 `sources` 沒有的名稱時，回報 `rag_skipped` 警告（D210）。

發佈時，段落部件以 `composer: core.compose.rag_any` 與該筆的 `label` 選紀錄。來源部件可以原樣附上，取用方命中後就能在同一份成品回到原紀錄：

```python
[{"name": "chunks", "type": "retrieval", "composer": "core.compose.rag_any", "label": "graphrag"},
 *PARTS]   # 選擇性附上：原成品的部件清單，原樣不變
```

`samples/graphrag/e2e.py` 的 `rag_any(project)` 產生這份清單。

## 2. 四條規則與實例

每段的文字是一行脈絡標頭加內文。標頭是 `〔部件｜型別相關的路徑｜標題〕`，每項最多 200 字，空白併成一個。內文超過預算時切成多段，每段重複同一行標頭。

切段的常數寫在 `kmp/chunking.py`，是暫定值（D207）：

| 常數 | 值 | 意思 |
|---|---|---|
| `BUDGET` | 1,000 字 | 一段內文的預算 |
| `OVERLAP` | 100 字 | 相鄰兩段的重疊 |
| `EDGES_INLINE` | 30 | 點的段落列幾條往外的邊 |
| `EDGE_GROUP` | 50 | 其餘的邊每幾條一段 |

斷點在預算的後半段內找。依序找空行、換行、句末標點（`。！？` 與後接空白的 `.!?`）。都找不到時在預算處硬切。

### 2.1 graph

一個點鍵一段。同一個鍵有多筆紀錄時合在同一段。內文依序是：

1. `鍵：<鍵>`。
2. 每筆紀錄：`kind：<kind>`，props 每項一行 `<欄>：<值>`（非字串寫成 JSON，空值不寫），每個 `refs` 一行 `參照 <部件>：<鍵>`。
3. 前 30 條往外的邊，每條一行 `<kind> → <目標鍵>`。重複的邊只列一行。邊依種類、目標、紀錄 id 排序。
4. 邊超過 30 條時，一行說明其餘的邊在哪些段。

其餘的邊每 50 條一段，鍵是 `<部件>/<點鍵>/e<n>`，標頭加「往外的邊」。往內的邊不另列。`support` 是點的紀錄加這一段列出的邊。

```text
〔entities｜alarm｜ALM-2031〕
鍵：alarm:ALM-2031
kind：alarm
code：ALM-2031
參照 attributes：v_2a21a8d9ff4a/p2/r1
參照 sources：v_2a21a8d9ff4a.md
co_occurs → parameter:CH_PRESS
co_occurs → tool:EX-07
mentioned_in → doc:v_2a21a8d9ff4a
```

### 2.2 rdb

一張表一段欄位說明：`欄：顯示名稱（欄名）、…`。沒有顯示名稱的欄只寫欄名。一列一段，每欄一行 `顯示名稱（欄名）：值`，空值不寫。數值以 JSON 寫，保留原來的寫法。每個 `refs` 一行。

```text
〔attributes｜表 tbl_3ab82f58｜列 v_2a21a8d9ff4a/p2/r1〕
By（by）：FDC
Event（event）：CH_PRESS OOC, ALM-2031
page：2
source：v_2a21a8d9ff4a
Time（time）：14:32
```

列的鍵是 `<部件>/<表>/<列鍵>`。同一張表裡列鍵重複，或列沒有鍵時，鍵改成 `<部件>/<表>/<列鍵或空>/<紀錄 id>`。

### 2.3 files

- `.md`：先依 ATX 標題（`#` 到 `######`）切節。圍欄程式碼區塊裡的標題不算。圍欄要用同一種字元（`` ` `` 或 `~`）、至少一樣長才關閉。每節再依預算切。標頭帶標題的路徑，例如 `〔f｜a/doc.md｜一｜一之一〕`。
- 其他文字檔：只依預算切。
- 二進位檔：一段，寫路徑與 media type，標明「內容不在索引」。

鍵是 `<部件>/<路徑>/s<節>[#n]`。第一節從 1 起。標題前的文字（含 frontmatter）是第一節。每段的 `src.span` 是內文在原文中的字元位置 `[起, 迄]`。一個檔的各段 `span` 的聯集等於全文。

### 2.4 retrieval

原文，加上每個 `refs` 一行 `參照 <部件>：<鍵>`。超過預算時切段。標頭的標題是段落的鍵，沒有鍵時用「<來源> 第 <頁> 頁」，再沒有就用「段落」。

鍵是 `<部件>/<段落鍵>`。沒有鍵或鍵重複時，鍵改成 `<部件>/<段落鍵或空>/<紀錄 id>`。

```text
〔communities｜community:v_25bcdd02a30c/p4〕
蝕刻機台 EX-07 腔體壓力異常分析／「受影響批號」，涉及：lot LT-24091、lot LT-24107、…
參照 entities：lot:LT-24091
參照 entities：lot:LT-24107
```

### 2.5 不認得的東西要回報

- 不認得的部件型別：寫進 `rag_skipped` 警告，不切段。
- 不認得的紀錄型別：列在 `dropped`，另有 `rag_unknown_type` 警告。
- 選到卻沒放進任何一段的紀錄：列在 `dropped` 並寫明原因，另有 `rag_unplaced` 警告。

## 3. 段落的鍵

鍵是 `<部件>/<身分…>[#n]`（D208）：

1. 每一節先對 `%`、`/`、`#` 做百分比編碼。`a/b#c` 成為 `a%2Fb%23c`。所以 `/` 只當分隔，`#` 只當段號。
2. 一個單位切成多段時才加 `#n`，n 從 1 起。
3. 編碼後超過 500 位元組時，改成「前 400 位元組 + `~` + SHA-1 前 16 碼」。平台的上限是 512 位元組，留 12 位元組給 `#n`。
4. 鍵只由身分決定（部件、點鍵、表與列鍵、路徑與節號、段落鍵），不由資料量決定。

已知的例外。下面的情況會讓既有的鍵改變：

- 重複鍵出現或消失：列或段落的鍵加上或去掉紀錄 id。
- `.md` 的前段加了標題：後面各節的節號後移。
- 一個點往外的邊增加：邊落在哪一組（`e<n>`）可能改變。
- 一個單位的內文變長或變短：`#n` 出現、消失或段數改變。

## 4. 輸出的形狀

每段一筆 `core/chunk@0`：

| 欄 | 內容 |
|---|---|
| `text` | 一行脈絡標頭加內文 |
| `key` | 段落鍵（第 3 節） |
| `part` | 這筆 conversions 的 `label` |
| `src` | 回指原紀錄：`{part, type, key 或 table 或 path, id 或 ids}`。檔案段另帶 `span: [起, 迄]` |

`src` 的寫法依來源型別：

| 來源 | `src` |
|---|---|
| graph 的點 | `{part, type: "graph", key: 點鍵, ids: [點與列出的邊的紀錄 id]}` |
| rdb 的表 | `{part, type: "rdb", table, ids: [第一列與每欄第一次出現的列]}` |
| rdb 的列 | `{part, type: "rdb", table, key?: 列鍵, id}` |
| files | `{part, type: "files", path, id, span?}`。二進位檔沒有 `span` |
| retrieval | `{part, type: "retrieval", key?: 段落鍵, id}` |

段落不帶 `refs`（D206）。帶了就必須把目標部件一起發佈，否則平台拒絕整次發佈。`support` 指向來源紀錄。`locators` 由框架沿 `support` 算。輸出依段落鍵排序。

## 5. 取用方怎麼用，怎麼回到原紀錄

1. `search(artifact, text, part="chunks", mode=keyword|vector|hybrid)`。vector 與 hybrid 要做加工版本時有建向量。不給 mode 時，有向量就用 vector，否則用 keyword（D264）。
2. 讀命中的 `content.src`。
3. 依 `src.type` 回到原紀錄。原部件要在同一份成品裡（第 1 節），或在原成品裡：

| `src.type` | 回到原紀錄的呼叫 |
|---|---|
| graph | `follow(part=src.part, key=src.key)` 取點。`traverse(part=src.part, start=src.key)` 走邊 |
| rdb | 有 `key`：`follow(part=src.part, key=src.key)`。`select(part=src.part, table=src.table)` 查表 |
| files | `read(part=src.part, path=src.path)`，再取 `text[span[0]:span[1]]` |
| retrieval | 有 `key`：`follow(part=src.part, key=src.key)`。沒有鍵時：`src.id` 等於原部件的 `item_id`，MCP 沒有依 `item_id` 取一筆的工具 |

示範的實際呼叫（`graphrag-demo/rag-aas`，假向量）：

```text
search  part=chunks text="aas:EX-06" mode=hybrid  → 第 1 名 structure/aas:EX-06
        src = {part: structure, type: graph, key: aas:EX-06, ids: [7 筆]}
follow  part=structure key=aas:EX-06              → 點 aas:EX-06（kind shell，props.code EX-06）
traverse part=structure start=aas:EX-06            → 13 筆（點、往外的邊、鄰點）

命中 documents/aas.json/s1#3，src = {part: documents, type: files, path: aas.json, span: [1748, 2726]}
read    part=documents path=aas.json               → 全文。取 text[1748:2726] 就是命中的那一段
```

## 6. 四個保證（RAG 版）

D209 把 D187 的四個保證改寫成段落的版本：

| 保證 | 意思 | 怎麼檢查 |
|---|---|---|
| 不會失敗 | 輸入合法時轉換一定完成 | 產生器測試：`convert` 與 `run` 不丟例外 |
| 不漏資料 | 每筆選到的紀錄至少在一段的 `support` 裡，否則明確列為略過並寫明原因。長文字的每個字元都在某段的 `span` 內 | 對帳：選到的 = 放進段落的 + `skipped`。`run` 的輸入 = 放進段落的 + `dropped`。每個有文字的檔，`span` 的聯集等於全文 |
| 一定合規 | 每段通過平台寫入時的全部上限 | `formats._check("retrieval")`：鍵 512 位元組、`meta` 65,536 位元組、依據數 4,096。文字小於 `TEXT_LIMIT`（60,000 位元組）。鍵不重複 |
| 結果固定 | 輸入順序打亂後輸出逐位元組相同。資料增加時，原有段落的鍵不變 | 打亂輸入順序再轉一次。在 40 個小成品上加很多點、邊、列、檔、段落後，原有的鍵都還在（第 3 節的例外不在測試範圍） |

「輸入合法」的定義與統一 OKF 相同（[`generic-okf-compose.md`](generic-okf-compose.md) 第 2 節）。產生器重用 `tests/test_okf_any_gen.py` 的 `Gen`、`big`、`legal`。另外 20% 的小成品隨機加上 `skip`。

外掛保證不了的情況：一段的 `support` 很寬，框架算出的 `locators` 太多，`meta` 超過 65,536 位元組。這只由來源紀錄的位置決定，與文字長度無關。外掛的做法（D209）：

1. 估計每段發佈後的 `meta` 大小與依據數（`chunking.meta_size`、`chunking.lineage`）。
2. 超過上限的那一段不輸出，回報 `rag_too_big` 警告。
3. 只在那一段的紀錄列在 `dropped`，原因寫明「meta 約 N 位元組，超過上限」。

其他段照常輸出，整次發佈不會失敗。估計值可能與平台實際算出的不同：依據數只看一層上游。

## 7. 檢索檢查

`tests/test_rag_any_search.py` 建一份合成成品，放進三個已知答案，加上字面相近的干擾項。段落經 `formats.write` 寫進 Milvus，經 MCP 的 `search` 查（top_k 10）：

| 已知答案 | 查詢 | keyword | vector | hybrid |
|---|---|---|---|---|
| 點的鍵 `tool:QX-7781`（另有 19 個相近的鍵） | `tool:QX-7781` | 第 1 | 第 5 | 第 1 |
| 列的值 `ZK-55023`（另有 39 列相近的值） | `ZK-55023` | 第 1 | 第 1 | 第 1 |
| 長 `.md` 後段的一句（另有 5 份相近的手冊） | `真空泵保養間隔改為十八週` | 第 1 | 未進前 10 | 第 2 |

通過條件：keyword 第 1，hybrid 前 3。三項都通過（2026-12-18，實測）。

向量是假向量 `fake-bigram-64`（`samples/graphrag/rag.py`）。它把字元二元組雜湊到 64 維，只反映字面重疊。所以 vector 的名次只驗證流程，不評估品質。這個檢索檢查沒有用真實向量跑。

## 8. 示範資料上的結果

`samples/graphrag/rag_any.py --fake` 在 `graphrag-demo` 發佈兩份新成品（2026-12-18，版本 `2026-12-18.1`，假向量）。既有的七份成品版本不變。

| 成品 | 段數 | 依來源部件 | 略過 |
|---|---|---|---|
| `rag-graphrag` | 87 | entities（graph）18、attributes（rdb）35、passages（retrieval）22、communities（retrieval）12 | 2 筆：`sources` 由 `skip` 略過 |
| `rag-aas` | 167 | structure（graph）70、properties（rdb）31、documents（files）47、descriptions（retrieval）19 | 0 |

`graphrag` 的 `sources` 每份來源文件一個 `.md`，內容與 `passages`（每頁一段）重複，所以示範設定用 `skip`（D210）。預設全部都轉，不去重。

目標段落的名次（top_k 10，假向量）：

| 成品 | 查詢 | 目標 | keyword | vector | hybrid |
|---|---|---|---|---|---|
| `rag-graphrag` | `LT-24107` | `entities/lot:LT-24107` | 第 2 | 未進前 10 | 第 10 |
| `rag-aas` | `aas:EX-06` | `structure/aas:EX-06` | 第 1 | 第 1 | 第 1 |

`LT-24107` 的 keyword 第 1 名是一段 community 摘要。它列了五個批號，其中有 LT-24107。假向量把其他批號的點排在前面（`LT-24138`、`LT-24122`），所以 hybrid 落到第 10。

真實向量的結果（2026-12-18，`embed_model` 是 bge-m3，版本 `2026-12-18.3`，段數相同）：

| 查詢 | keyword | vector | hybrid |
|---|---|---|---|
| `LT-24107` | 第 2 | 第 1 | 第 2 |
| `aas:EX-06` | 第 1 | 第 5 | 第 1 |

`aas:EX-06` 的 vector 把其他資產指向 EX-06 的關係元素排在前面。另有兩個開放式問題，沒有設定目標。只有 4 個查詢，不足以對品質下結論。細節見 [`rag-conversion.md`](../experiments/rag-conversion.md) R5。

## 9. 與統一 OKF Compose 的對照

| 項目 | 統一 OKF（`core.compose.okf_any`） | 統一 RAG（`core.compose.rag_any`） |
|---|---|---|
| 設定 | `conversions[].sources`、`title` | 同一份 `sources`、`title`，另有 `skip` |
| 輸出 | 四個部件：bundle、links、search、catalog | 一個部件：chunks（`core/chunk@0`） |
| 單位 | 一頁（點、表、檔、段落的去處） | 一段（點、表、列、檔的一節、段落），長的切成多段 |
| 大的資料 | 內文前 50 筆，其餘放 CSV 附件 | 依字數預算切段，邊每 50 條一段 |
| 身分 | 頁的路徑（安全化、大小寫、保留檔名） | 段落鍵（百分比編碼，過長時加雜湊） |
| 回到原紀錄 | 頁的連結、`sources` 註腳 | `src`（部件、型別、鍵或表或路徑、紀錄 id、`span`） |
| `refs` | `links` 的邊、`search` 段落的 `refs` 指到 `bundle` | 不帶 `refs` |
| 四個保證 | D187 | D209（RAG 版） |
| 共用的程式 | `kmp/okf.py` | `kmp/chunking.py` |

兩者都讀其他 Compose 的紀錄，互相讀得到對方的輸出型別。`core.compose.rag_any` 的 manifest 以 `before: ["core.compose.okf_any"]` 排在前面，否則安裝時是循環（D205）。

## 10. 限制

- **常數是暫定值**：預算 1,000 字、重疊 100 字、30 與 50 條邊，沒有量過檢索品質（D207）。
- **真實向量只跑了 4 個查詢**：示範資料用 bge-m3 跑過一次（R5）。其中 2 個有目標，不足以評估品質。檢索檢查（第 7 節）只用假向量。
- **大成品沒有在平台上發佈**：只在記憶體中量（[`rag-conversion.md`](../experiments/rag-conversion.md) R2）。
- **兩個 Compose 互讀**：同一個 project 裝了兩者時，`core.compose.rag_any` 的輸出出現後，`core.compose.okf_any` 會重跑一次。它的紀錄內容不變，但 lineage 換了一份輸入清單的雜湊，所以 rev 加 1。`core.compose.rag_any` 也多跑一次，輸出不變。示範資料上實測：`rag_any` 跑兩次、`okf_any` 跑一次後收斂。
- **沒有鍵的 retrieval 段落**：MCP 沒有依 `item_id` 取一筆的工具。取用方只能用 `src.id` 與 `locators` 對照。
- **重複內容**：預設全部都轉，不去重。提供者用 `skip` 排除重複的部件。
- **平台修正暫緩**（D211）。這一輪不改平台核心，下面三項只記錄：
  - 批次建向量：`gateway.embed` 一段送一次請求。大成品 35,487 段要 35,487 次請求（推估）。
  - 快取清理：每段的向量存進 gateway 的快取，不清。段落文字改變時舊的向量留著。
  - 分批寫入：`formats.write` 一次把一個部件的全部段落寫進 Milvus。

## 11. 下一步

1. 建一份有答案的查詢集，用真實向量跑，記錄名次。示範資料已跑過 4 個查詢（R5）。
2. 依名次調整 `BUDGET`、`OVERLAP` 與邊的分組。
3. 平台的三項修正（D211）。之後在平台上發佈大成品，量時間。
4. OKF 2c：`core.compose.okf_any` 的 `search` 部件改用 `kmp.chunking` 的段落規則。改了會變更它的輸出，要另做決策。
