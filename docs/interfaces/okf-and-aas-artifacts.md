# OKF 成品與 AAS 成品：樣本 → 規則 → 部件 → MCP

| | |
|---|---|
| 狀態 | 可執行的示範（2026-12-10）。部件、`refs`、`follow` 仍是提案，見 [`compose-guide-graphrag.md`](compose-guide-graphrag.md) |
| 讀者 | 想看 OKF 或 AAS 成品長什麼樣、怎麼查的人 |
| 程式 | `plugins/compose_okf/`、`plugins/compose_aas/`、`packages/kmp-sdk/src/kmp/compose.py`（三個 Compose 共用的規則）、[`samples/graphrag/e2e.py`](../../samples/graphrag/e2e.py)、[`samples/graphrag/e2e_service.py`](../../samples/graphrag/e2e_service.py) |
| 測試 | `tests/test_okf_aas.py`（兩個 Compose 的單元測試）、`tests/test_graphrag.py` 的 `test_samples_to_mcp`（三份成品的端到端，三個儲存連不到時略過） |

```text
sample-01.pptx ┐  extract_pptx → extract_blocks → densify_basic（頁單元，帶結構化表格）─┬─ core.compose.graphrag → graphrag-demo/graphrag
sample-02.pptx ┘          （都不呼叫 model）                                          ├─ core.compose.okf      → graphrag-demo/okf
                                                                                      └─ core.compose.aas      → graphrag-demo/aas
```

三個 Compose 都用規則導出，不呼叫 model。每筆紀錄帶 `support`（依據的頁單元）。`refs` 只指到這次輸出裡有的鍵，發佈時的引用檢查會擋下其他的。

## 1. 怎麼跑

內建 plugin（pipeline 以迴圈執行）：

```text
docker compose -f deploy/compose.yaml up -d        # PostgreSQL、MinIO、Milvus（已在跑就略過）
uv run python samples/graphrag/e2e.py               # 建七份成品（含 OKF、AAS），再以 MCP 客戶端查 GraphRAG、OKF、AAS 各一輪
uv run python samples/graphrag/e2e.py clean         # 刪掉 data project graphrag-demo 與全部成品
```

提供者的服務加 Dagster：

```text
uv run python samples/graphrag/e2e_service.py        # 啟動三個服務、註冊、Dagster materialize、發佈、MCP 查詢
uv run python samples/graphrag/e2e_service.py clean  # 刪掉 data project graphrag-svc-demo、五份成品、服務註冊
```

服務的目錄是 `samples/graphrag/service_okf/` 與 `samples/graphrag/service_aas/`。兩個目錄各有自己的 `manifest.yaml`（名稱 `graphrag.compose.okf`、`graphrag.compose.aas`）。`__init__.py` 與 `defaults.yaml` 是指到 `plugins/compose_okf`、`plugins/compose_aas` 的連結，所以內建與服務跑的是同一份程式。實際的一次執行：

```text
[2] 已註冊 graphrag.compose.okf：版本 0.1.0+0339a19242ce、階段 compose、處理單位 project、output_types 5 種、project graphrag-svc-demo、狀態 up
[2] 已註冊 graphrag.compose.aas：版本 0.1.0+94593c4ba3b6、階段 compose、處理單位 project、output_types 5 種、project graphrag-svc-demo、狀態 up
  compose/graphrag_compose_aas       graphrag-svc-demo/p_cd6b2b572ce7         ok     outputs=214
  compose/graphrag_compose_okf       graphrag-svc-demo/p_cd6b2b572ce7         ok     outputs=169
[5] 已發佈 graphrag-svc-demo/okf@2026-12-10.1：
    bundle       files       29 筆  composer graphrag.compose.okf
    links        graph      104 筆  composer graphrag.compose.okf
    search       retrieval   18 筆  composer graphrag.compose.okf
    catalog      rdb         18 筆  composer graphrag.compose.okf
[5] 已發佈 graphrag-svc-demo/aas@2026-12-10.1：
    structure    graph      159 筆  composer graphrag.compose.aas
    properties   rdb         30 筆  composer graphrag.compose.aas
    documents    files        6 筆  composer graphrag.compose.aas
    descriptions retrieval   19 筆  composer graphrag.compose.aas
```

MCP 客戶端的設定與工具見 [`graphrag-end-to-end.md`](graphrag-end-to-end.md) 第 2 節。

## 2. 三個 Compose 共用的規則

規則放在 SDK 的 `kmp.compose`，因為 plugin 之間不能互相 import。

| 函式 | 做什麼 |
|---|---|
| `entities` | 找出一行文字裡的實體：代號形狀的字串（`EX-07`、`LT-24107`）與設定 `terms` 列的詞。種類由代號的第一段查設定 `kinds` |
| `mentions` | 每個實體出現在哪些行，以及同一行出現的其他實體 |
| `documents` | 頁單元依來源、頁序排好，並取每份文件的標題（第一頁第一個非空行） |
| `tables` | 頁單元帶的結構化表格（`core.densify.basic` 0.5.0 起） |
| `column_names` | 原表頭轉成安全欄名，規則見 [`graphrag-end-to-end.md`](graphrag-end-to-end.md) 第 3 節 |

三個 plugin 的 `defaults.yaml` 各有一份 `kinds` 與 `terms`。內容目前相同。

## 3. OKF 成品

OKF 是 Markdown 檔的目錄樹，一檔一概念，檔案之間以連結相連。設計紀錄 3.4 寫它對應「逐層閱讀」。

> 2026-12-17 補註：`core.compose.okf` 0.2.0 改用共用的 OKF 寫出器（`kmp.okf`），依 v0.3 原文改了三處（D183、D186）：`sources[]` 每頁一筆並帶 `resource`，註腳標籤等於 `sources[].id`，`generated.by` 帶版本。各層 `index.md` 改成 `* [標題](檔) - 說明`。本節的筆數與範例是 0.1.0 的實跑輸出，0.2.0 還沒有在平台上實跑。另有通用的 OKF Compose，見 [`generic-okf-compose.md`](generic-okf-compose.md)。

**概念的規則**：每份文件一個概念（type `document`）。每個實體一個概念（type 是實體的種類，例如 `tool`、`lot`）。兩份樣本得到 18 個概念：2 份文件、5 個批號、4 台機台，以及 alarm、parameter、part、procedure、recipe、report、rule 各 1 個。

選這個做法的理由：它是能從頁單元直接導出的最小粒度。設計紀錄 D50 建議 OKF 取材於 Synthesize 的知識。寫這份成品時還沒有 Synthesize，所以退一步用實體當概念。依主題分頁、取材於 Synthesize 的 OKF 成品見 [`default-pipeline.md`](default-pipeline.md)（2026-12-18）。實體概念聚集了各頁提到它的原文與表格，仍是「一檔一概念」。

| 部件 | 型別 | 內容 | 筆數 | 理由 |
|---|---|---|---|---|
| `bundle` | files | 概念檔 `<type>/<代號>.md`、`documents/<來源 id>.md`，每個目錄一個 `index.md`，根目錄一個 `index.md` | 29 個檔（18 個概念檔、10 個目錄的 `index.md`、根目錄的 `index.md`） | OKF 本身就是檔案目錄。`list`／`read` 就是逐層閱讀 |
| `links` | graph | 一個概念一個點，`refs` 指到 `bundle` 的檔。概念檔裡每個指到其他概念的連結是一條邊 `links_to` | 18 個點、86 條邊 | OKF 的連結沒有型別。存成關係圖，才能 `traverse` |
| `search` | retrieval（`part: search`） | 每個概念一段：標題、type、出現在哪些文件、相關概念、前幾行原文。`refs` 指到 `bundle` 的檔 | 18 段 | 不知道從哪一層開始讀時，先以文字找到概念 |
| `catalog` | rdb | 表 `concepts`：每個概念一列（`id`、`type`、`title`、`path`、`sources` 來源文件數、`pages` 頁數、`links` 連到的概念數） | 18 列 | 以條件挑概念、依類型計數 |

四個部件用同一個鍵：概念 id（`tool:EX-06`、`doc:<來源 id>`）。`bundle` 的鍵是路徑。

概念檔的樣子（`tool/EX-08.md`，來源 id 以 `sample-02` 代替）：

```markdown
---
type: "tool"
title: "EX-08"
sources: [{"id": "sample-02", "title": "EX-07 CH-B Pressure OOC — RCA & CA Summary", "pages": [9]}]
generated: {"by": "core.compose.okf"}
x-kmp-id: "tool:EX-08"
---

# EX-08

tool。出現在 1 份文件、1 頁。

## 原文

- 「• PFA 確認 gate oxide 完整，#07 rework 可行；…；EX-08（O-ring age 1 個月）作為 reference」[^sample-02-p9]

## 表格（〈EX-07 CH-B Pressure OOC — RCA & CA Summary〉第 9 頁）[^sample-02-p9]

| Tool | Leak rate (mTorr/10 min) / W41 | … | Leak rate (mTorr/10 min) / W45 |
|---|---|---|---|
| EX-08 | 1.0 | … | 1.1 |

## 相關概念（同一行出現）

（兩行連結：O-ring 連到 ../part/O-ring.md，EX-06 連到 ../tool/EX-06.md）

## 出處

（一行連結：文件標題連到 ../documents/sample-02.md，後接「：第 9 頁」）

[^sample-02-p9]: 〈EX-07 CH-B Pressure OOC — RCA & CA Summary〉第 9 頁（sample-02）
```

寫法的要點：

- frontmatter 的值以 JSON 寫。JSON 是 YAML 的子集，所以不必另外處理跳脫。
- 每段原文與每張表格帶註腳，註腳指到哪份文件第幾頁。
- 表格以 Markdown 表格列出，表頭用原表頭。頁文字裡由表格寫成的那幾行不再列進「原文」。
- 根目錄的 `index.md` 在 frontmatter 標明 `okf_version: "0.3"`。

## 4. AAS 成品

AAS 以資產為中心：一個資產一個外殼，外殼下有子模型，子模型裡有屬性、檔案、參照。

**資產的規則**：種類在設定 `assets` 裡的實體是資產。預設是機台 `tool`（assetKind `Instance`）與零件 `part`（assetKind `Type`）。兩份樣本得到 5 個資產：EX-05、EX-06、EX-07、EX-08、O-ring。

**子模型的規則**：每個資產最多三個子模型。沒有元素的子模型不產生。

| 子模型 | 元素 | 從哪裡來 |
|---|---|---|
| `ReportData` | 屬性（Property） | 只取兩種寫法，見下 |
| `Documentation` | 檔案（File）`Description` | 指到 `documents` 的 `assets/<代號>.md` |
| `Relations` | 參照（ReferenceElement） | 指到同一行出現過的其他資產的外殼 |

**屬性的兩種寫法**：

1. 表格列：第一格就是這個資產的代號（可帶一段「/ 腔體」，例如 `EX-07 / B`）。其餘有值的欄各成一個屬性。idShort 是表頭的安全欄名。
2. 文中一行「名稱: 代號=數字, 代號=數字…」，例如 `Before (W41): EX-05=96.1, EX-06=95.8, EX-07=88.5`。每個代號得到一個名為「名稱」的屬性。

valueType：值是數字時為 `xs:double`，其他為 `xs:string`。單位只在表頭或名稱的括號裡出現設定 `units` 列的單位時才填。semanticId 一律留空。

樣本是異常分析報告，屬性很少，照實產生：

| 資產 | 屬性數 | 來源 |
|---|---|---|
| EX-05、EX-06 | 各 7 | sample-02 第 9 頁的漏率表（5 週），第 6 頁的良率（Before、After） |
| EX-07 | 11 | 同上 7 個，加上 sample-02 第 1 頁表格的 Recipe、Lot、Owner、8D No. |
| EX-08 | 5 | 漏率表 |
| O-ring | 0 | 文中有「使用 5.5 個月」「compression 由 18% 降至 9%」，但不是上面兩種寫法，所以不取 |

| 部件 | 型別 | 內容 | 筆數 | 理由 |
|---|---|---|---|---|
| `structure` | graph | 點：外殼 `shell`、子模型 `submodel`、元素 `property`／`file`／`reference`。邊：`has_submodel`、`has_element`、`references`（參照 → 外殼）、`related_to`（資產 ↔ 資產）。屬性點的 `refs` 指到 `properties` 的列，外殼點與檔案點指到 `documents` 的檔 | 70 個點（5 外殼、14 子模型、30 屬性、5 檔案、16 參照）、89 條邊 | AAS 本身是階層。存成關係圖，才能由資產走到元素 |
| `properties` | rdb | 表 `properties`：`asset`、`submodel`、`id_short`、`name`（原表頭）、`value_type`、`value`、`unit`、`semantic_id`（空字串）、`source`、`page`、`context`（表格或文中，加上頁標題）。`refs` 指到 `structure` 的元素點 | 30 列 | 跨資產比較屬性值，需要表格的篩選與聚合 |
| `documents` | files | 每個資產一個說明檔 `assets/<代號>.md`（屬性表、原文），加上 AAS 的 JSON 序列化 `aas.json` | 6 個檔 | 給人讀的說明，以及給 AAS 工具讀的檔 |
| `descriptions` | retrieval（`part: descriptions`） | 每個資產與每個子模型一段文字，`refs` 指到 `structure` 的點 | 19 段（5 資產、14 子模型） | 以文字找到資產，再沿 `refs` 進入結構 |

鍵：外殼 `aas:<代號>`、子模型 `sm:<代號>/<idShort>`、元素 `el:<代號>/<子模型>/<idShort>`、列 `<代號>/<子模型>/<idShort>`。

`aas.json` 的片段（EX-08）：

```json
{"assetAdministrationShells": [{"modelType": "AssetAdministrationShell", "id": "urn:kmp:aas:EX-08", "idShort": "EX_08",
   "assetInformation": {"assetKind": "Instance", "globalAssetId": "urn:kmp:asset:EX-08"},
   "submodels": [{"type": "ModelReference", "keys": [{"type": "Submodel", "value": "urn:kmp:sm:EX-08:ReportData"}]}, …]}, …],
 "submodels": [{"modelType": "Submodel", "id": "urn:kmp:sm:EX-08:ReportData", "idShort": "ReportData", "kind": "Instance",
   "submodelElements": [{"modelType": "Property", "idShort": "leak_rate_mtorr_10_min_w41", "valueType": "xs:double", "value": "1.0",
                         "qualifiers": [{"type": "Unit", "valueType": "xs:string", "value": "mTorr/10 min"}]}, …]},
  {"modelType": "Submodel", "id": "urn:kmp:sm:EX-08:Documentation", "idShort": "Documentation", "kind": "Instance",
   "submodelElements": [{"modelType": "File", "idShort": "Description", "contentType": "text/markdown", "value": "assets/EX-08.md"}]},
  {"modelType": "Submodel", "id": "urn:kmp:sm:EX-08:Relations", "idShort": "Relations", "kind": "Instance",
   "submodelElements": [{"modelType": "ReferenceElement", "idShort": "EX_06",
                         "value": {"type": "ModelReference", "keys": [{"type": "AssetAdministrationShell", "value": "urn:kmp:aas:EX-06"}]}}, …]}]}
```

這份 JSON 照 AAS metamodel V3 的 JSON 結構寫。**沒有用官方工具（例如 AAS 的 JSON schema 或 BaSyx）驗證過。**

## 5. MCP 實際輸出（節錄）

`uv run python samples/graphrag/e2e.py query` 的輸出。長的內容以「…」截斷。`v_9b1e…` 是 `sample-02`、`v_a9a3…` 是 `sample-01` 的來源版本 id。

OKF：逐層讀 → 檢索 → 沿 `refs` 到檔 → 走概念連結 → 查目錄表。

```text
>>> list {"artifact": "graphrag-demo/okf", "part": "bundle"}
  {"content": {"path": "alarm", "kind": "dir", "files": 2}}
  {"content": {"path": "documents", "kind": "dir", "files": 3}}
  {"item_id": "p_3591cf44de95/a-1dd03747", "content": {"path": "index.md", "media_type": "text/markdown", "size": 599},
   "refs": [{"key": "alarm/index.md", "part": "bundle"}, {"key": "documents/index.md", "part": "bundle"}, …]}
  …共 11 筆

>>> read {"artifact": "graphrag-demo/okf", "part": "bundle", "path": "index.md"}
  {"content": {"path": "index.md", "media_type": "text/markdown", "text": "---\nokf_version: \"0.3\"\ngenerated: {\"by\": \"core.compose.okf\"}\n---\n\n
   # 知識目錄\n\n由 2 份文件以規則導出：每份文件一個概念、每個實體一個概念。\n\n- …（每個類型目錄一行連結，例如 alarm/ 連到 alarm/index.md）"}}

>>> read {"artifact": "graphrag-demo/okf", "part": "bundle", "path": "tool/index.md"}
  {"content": {"path": "tool/index.md", "text": "# tool\n\n- …（EX-05 到 EX-08 各一行連結，例如 EX-05 連到 EX-05.md）", …}}

>>> search {"artifact": "graphrag-demo/okf", "part": "search", "text": "EX-06", "top_k": 3}
  {"item_id": "p_3591cf44de95/a-faae7fe2", "score": 1.8397, "content": {"key": "tool:EX-05", "part": "search", "refs": [{"key": "tool/EX-05.md", "part": "bundle"}], …}}
  {"item_id": "p_3591cf44de95/a-99af253d", "score": 1.8363, "content": {"key": "tool:EX-06", "part": "search", "refs": [{"key": "tool/EX-06.md", "part": "bundle"}],
   "text": "EX-06（tool）。出現在：EX-07 CH-B Pressure OOC — RCA & CA Summary、蝕刻機台 EX-07 腔體壓力異常分析。相關：CH_PRESS、O-ring、EX-05、EX-07、EX-08。\n…"}}
  …共 3 筆

>>> follow {"artifact": "graphrag-demo/okf", "part": "search", "item_id": "p_3591cf44de95/a-99af253d", "to": "bundle"}
  {"item_id": "p_3591cf44de95/a-c5261a66", "content": {"path": "tool/EX-06.md", "media_type": "text/markdown", "size": 3436}, …}

>>> traverse {"artifact": "graphrag-demo/okf", "part": "links", "start": "tool:EX-06", "direction": "out", "node_kinds": ["tool", "part"]}
  {"depth": 0, "content": {"key": "tool:EX-06", "kind": "tool", "props": {"path": "tool/EX-06.md", "title": "EX-06"}}, "refs": [{"key": "tool/EX-06.md", "part": "bundle"}]}
  {"depth": 1, "content": {"from": "tool:EX-06", "to": "part:O-ring", "kind": "links_to", "props": {}}}
  {"depth": 1, "content": {"key": "tool:EX-08", "kind": "tool", "props": {"path": "tool/EX-08.md", "title": "EX-08"}}, "refs": [{"key": "tool/EX-08.md", "part": "bundle"}]}
  …

>>> select {"artifact": "graphrag-demo/okf", "part": "catalog", "table": "concepts", "columns": ["id", "title", "path", "sources", "pages"],
            "where": [["type", "=", "tool"]], "order_by": [["pages", "desc"]]}
  {"content": {"table": "concepts", "values": {"id": "tool:EX-06", "title": "EX-06", "path": "tool/EX-06.md", "sources": 2, "pages": 7}}, "refs": [{"key": "tool/EX-06.md", "part": "bundle"}]}
  …
  {"content": {"table": "concepts", "values": {"id": "tool:EX-08", "title": "EX-08", "path": "tool/EX-08.md", "sources": 1, "pages": 1}}, "refs": [{"key": "tool/EX-08.md", "part": "bundle"}]}
```

AAS：檢索 → 沿 `refs` 到資產 → 走到子模型與元素 → 查屬性表 → 讀 JSON。

```text
>>> search {"artifact": "graphrag-demo/aas", "part": "descriptions", "text": "資產 EX-06 tool", "top_k": 5}
  {"item_id": "p_3591cf44de95/a-dd5d081a", "score": 2.3309, "content": {"key": "aas:EX-05", …}}
  {"item_id": "p_3591cf44de95/a-552a87b7", "score": 2.3218, "content": {"key": "aas:EX-06", "part": "descriptions", "refs": [{"key": "aas:EX-06", "part": "structure"}],
   "text": "資產 EX-06（tool，assetKind Instance）。出現在：EX-07 CH-B Pressure OOC — RCA & CA Summary、蝕刻機台 EX-07 腔體壓力異常分析。屬性 7 個；相關資產：EX-05、EX-07、EX-08、O-ring。…"}}
  …共 5 筆

>>> follow {"artifact": "graphrag-demo/aas", "part": "descriptions", "item_id": "p_3591cf44de95/a-552a87b7", "to": "structure"}
  {"item_id": "p_3591cf44de95/a-a4a8c5eb", "content": {"key": "aas:EX-06", "kind": "shell", "props": {"id": "urn:kmp:aas:EX-06", "code": "EX-06", "idShort": "EX_06",
   "asset_kind": "Instance", "asset_type": "tool"}}, "refs": [{"key": "assets/EX-06.md", "part": "documents"}]}

>>> traverse {"artifact": "graphrag-demo/aas", "part": "structure", "start": "aas:EX-06", "direction": "out", "depth": 2}
  {"depth": 0, "content": {"key": "aas:EX-06", "kind": "shell", …}}
  {"depth": 1, "content": {"from": "aas:EX-06", "to": "sm:EX-06/Documentation", "kind": "has_submodel", "props": {}}}
  {"depth": 1, "content": {"from": "aas:EX-06", "to": "aas:EX-08", "kind": "related_to", "props": {}}}
  {"depth": 2, "content": {"key": "el:EX-06/ReportData/leak_rate_mtorr_10_min_w45", "kind": "property",
   "props": {"value": "3.4", "idShort": "leak_rate_mtorr_10_min_w45", "valueType": "xs:double"}}, "refs": [{"key": "EX-06/ReportData/leak_rate_mtorr_10_min_w45", "part": "properties"}]}
  …共 55 筆

>>> select {"artifact": "graphrag-demo/aas", "part": "properties", "table": "properties", "columns": ["asset", "submodel", "id_short", "name", "value", "unit"],
            "where": [["asset", "=", "EX-06"], ["value_type", "=", "xs:double"]]}
  {"content": {"table": "properties", "values": {"asset": "EX-06", "submodel": "ReportData", "id_short": "leak_rate_mtorr_10_min_w42",
   "name": "Leak rate (mTorr/10 min) / W42", "value": "2.9", "unit": "mTorr/10 min"}}, "refs": [{"key": "el:EX-06/ReportData/leak_rate_mtorr_10_min_w42", "part": "structure"}]}
  {"content": {"table": "properties", "values": {"asset": "EX-06", "submodel": "ReportData", "id_short": "before_w41", "name": "Before (W41)", "value": "95.8", "unit": ""}}, …}
  …共 7 筆

>>> select {"artifact": "graphrag-demo/aas", "part": "properties", "table": "properties", "group_by": ["asset"], "aggregate": [{"fn": "count", "as": "properties"}]}
  {"content": {"table": "properties", "group": {"asset": "EX-05"}, "values": {"properties": 7}, "rows": 7}}
  {"content": {"table": "properties", "group": {"asset": "EX-06"}, "values": {"properties": 7}, "rows": 7}}
  {"content": {"table": "properties", "group": {"asset": "EX-07"}, "values": {"properties": 11}, "rows": 11}}
  {"content": {"table": "properties", "group": {"asset": "EX-08"}, "values": {"properties": 5}, "rows": 5}}

>>> read {"artifact": "graphrag-demo/aas", "part": "documents", "path": "aas.json"}
  {"content": {"path": "aas.json", "media_type": "application/json", "text": "{\n  \"assetAdministrationShells\": [\n    {\n      \"modelType\": \"AssetAdministrationShell\",
   \n      \"id\": \"urn:kmp:aas:O-ring\",\n      \"idShort\": \"O_ring\", …"}}
```

`describe` 回傳欄的顯示名稱：`properties` 表的 `semantic_id` 欄帶 `"label": "semanticId"`，`name` 欄帶 `"label": "名稱（原表頭）"`。

## 6. 規格上不確定的地方

OKF 照設計紀錄 3.4 對 v0.3 的摘要寫，沒有對照規格原文。下列是摘要沒寫到、由實作自己決定的：

> 2026-12-17 補註：已對照 v0.3 原文（D186）。`sources` 的形狀、註腳的標籤、`index.md` 的寫法已依原文改，見第 3 節的補註。

- 概念檔的 frontmatter 加了 `title`。摘要只說 `type` 必填。
- `sources` 的形狀寫成 `[{id, title, pages}]`。摘要只說有 `sources[]`。
- `generated` 只寫 `by`，沒有 `at`。這樣同樣的輸入得到同樣的輸出。
- 註腳的寫法是 `[^<來源 id>-p<頁>]`。摘要只說以註腳做逐項標註。
- `okf_version` 寫在根目錄 `index.md` 的 frontmatter。摘要只說 bundle 要標明版本。
- `index.md` 沒有 frontmatter，內容是該層的清單。不確定規格是否要求 `index.md` 帶 `type`。
- 沒有寫 `verified`、`status`。所以讀者端會把全部概念當成未驗證。
- extension key 只用了 `x-kmp-id`。設計紀錄提到的 classification、relations、inputs 沒有寫。

AAS 照 metamodel V3 的 JSON 結構寫，沒有用官方工具驗證。不確定的有：

- Property 沒有單位欄位。單位放在 qualifier（`type` 為 `Unit`）。正規做法可能是 ConceptDescription 加 IEC 61360 的資料規格，但那需要 semanticId，這裡不捏造。
- `id` 與 `globalAssetId` 用 `urn:kmp:aas:<代號>`、`urn:kmp:asset:<代號>`。它只在這份成品內唯一。
- idShort 把 `-` 換成 `_`（`EX-07` → `EX_07`）。不確定 V3 的 idShort 是否允許 `-`。
- O-ring 的 assetKind 設為 `Type`，機台設為 `Instance`。
- 子模型的名稱 `ReportData`、`Documentation`、`Relations` 是自訂的，不是 IDTA 的子模型範本，所以沒有 semanticId。

## 7. 目前的限制

- **沒有權限把關**：與 GraphRAG 相同，MCP server 直接讀登記與儲存。平台端還缺什麼見 [`artifact-management.md`](../artifact/artifact-management.md) 第 6 節。
- **概念與資產只來自代號與設定的詞**：「腔體上蓋」這類一般名詞不會成為概念或資產。
- **OKF 不是 curated knowledge**：概念檔是原文與表格的彙整，不是寫好的知識。設計紀錄 D50 建議的 Synthesize 取材由預設 pipeline 的 `<project>/okf-knowledge` 提供（[`default-pipeline.md`](default-pipeline.md)）。
- **OKF 的連結是「同一行出現」**：連結沒有語意。關係種類沒有寫進 extension key。
- **AAS 的屬性很少**：只認兩種寫法。文中的「O-ring 已使用 5.5 個月」這類敘述取不到。
- **AAS 的表格列可能不是資產的屬性**：sample-02 第 1 頁表格的第一格是 `EX-07 / B`，所以 Recipe、Lot、Owner、8D No. 成了 EX-07 的屬性。它們其實描述那一次異常。
- **AAS 的 `Before (W41)`、`After (W42–W45)` 沒有說明是什麼量**：名稱取自那一行的開頭。那一行的上一行才寫「CP yield (%) by tool」。`context` 欄只帶頁標題。
- **檢索把代號拆開**：BM25 以 `EX-06` 查，`EX-05` 的段落可能排在前面。示範腳本挑鍵相符的那一筆再往下走。
- **表格只帶儲存格的文字**：底色標示（綠、黃、紅）沒有進屬性。
