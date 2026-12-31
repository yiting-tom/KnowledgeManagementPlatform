# Knowledge Management Platform

公司的知識管理平台。各團隊的文件經 pipeline 整理成可追溯的知識，再發佈成**成品**（artifact）。其他團隊的 agent 用 MCP 取用成品。

> **想了解平台怎麼運作、為什麼這樣設計，看報告 [`docs/report.html`](docs/report.html)。** 下載後用瀏覽器開啟，按 P 切換成投影。
>
> **工程師請從 [`docs/engineering/01-overview.md`](docs/engineering/01-overview.md) 開始讀。** 那一組 9 份文件說明系統現在怎麼運作。內容和本頁或其他舊文件不同時，以那一組為準。

## 平台核心

1. pipeline 提供者用範本寫 pipeline（[`packages/kmp-service`](packages/kmp-service/README.md)）。
2. pipeline 提供者把它 host 成 HTTP 服務。
3. 服務在平台的 pipeline 管理系統註冊。
4. Dagster 依註冊的服務產生 assets，並排程執行。
5. 最後一段 Compose 產生成品。成品由若干**部件**（part）組成，每個部件屬於四種**型別**之一：檢索索引、表格、檔案目錄、關係圖（D178）。
6. 取用方的 agent 用 MCP 取用成品（D179）。
7. grant 的檢查與簽核、取用紀錄、撤回之後再做。

現況（2026-12-31）：第 1–6 點都已實作。從上傳到 agent 查詢分六步：

1. 資料提供者上傳檔案。預設 pipeline（`samples/pipeline/`）支援 17 種格式。其中 `json` 只限 AAS（Asset Administration Shell），還沒有用真實模型量測。其他 16 種已用真實模型與合成資料量測。
2. pipeline 產生成品的內容。
3. 人校驗並 publish。平台附一個校驗網頁與 HTTP API（D288、D292）：`uv run python samples/pipeline/run.py review`。用法見 [`docs/interfaces/review-api.md`](docs/interfaces/review-api.md)。預設不強制校驗。審核政策設成 `all` 時，沒有人看過就不能 publish（D291）。
4. 平台加工：轉成 OKF 頁、切成檢索段落、計算向量（D237）。
5. 人選一個版本 release。
6. agent 用 MCP 查詢。`search` 有三種 mode：`keyword`、`vector`、`hybrid`。沒有給 mode 時，要查的部件都有向量就用 `vector`，否則用 `keyword`（D264）。結果附來源檔名（D284）。

MCP server 只走 stdio，**沒有權限把關**，只供本機使用。

尚未實作的有：grant 的檢查與簽核、取用紀錄、撤回、清除舊版本、服務的身分驗證、自動標註 ontology。完整的清單見 [`docs/engineering/01-overview.md`](docs/engineering/01-overview.md) 第 7 節。

量測全部用合成資料，沒有用真實文件。結果見 [`docs/engineering/07-measurements.md`](docs/engineering/07-measurements.md)。

範圍：agent 由另一個團隊開發，不在本平台範圍（D173）。平台不處理機密等級，誰能取用只由 grant 決定（D177）。內建 plugin 在平台行程內執行，不以隔離為設計目標，由平台團隊審核（D176）。其他團隊的 plugin 各自架服務（D156）。

名詞：**pipeline 提供者**＝寫 pipeline、架服務、註冊的一方。**取用方**＝讀成品的一方。**grant**＝取用許可。**access layer**＝取用的唯一入口。完整的對照表見 [`docs/README.md`](docs/README.md#名詞)。

## 依讀者的閱讀路徑

| 你是 | 依序讀 |
|---|---|
| pipeline 提供者 | 1. [系統全貌](docs/engineering/01-overview.md) 2. [自己寫 pipeline](docs/engineering/03-write-a-pipeline.md) 3. [服務範本](packages/kmp-service/README.md)。只想用現成的 pipeline 時，讀 [general pipeline](docs/engineering/02-general-pipeline.md) |
| 取用方 | [artifact 與 MCP](docs/engineering/04-artifacts-and-mcp.md) 第 2 章 |
| 平台開發者 | 1. [系統全貌](docs/engineering/01-overview.md)，再依它的說明讀其他 8 份 2. [`design-notes.html`](design-notes.html)：設計決策與理由 3. [`spec/A1-contract-and-interfaces.md`](spec/A1-contract-and-interfaces.md) 4. `openspec/changes/` 中進行中的變更 |
| 主管 | [`docs/report.html`](docs/report.html) |

全部文件的索引見 [`docs/README.md`](docs/README.md)。

ontology 字典（2026-12-23）：第 1、2 期已實作。中央團隊把詞條表做成字典 artifact，Agent 讀字典把 alias 加進 query。示範的 rdb 路徑與 retrieval 路徑都實跑過（2026-12-23）。retrieval 路徑用了字典後回傳整份資料，原因未查。用法與限制見 [`docs/interfaces/ontology-dictionary.md`](docs/interfaces/ontology-dictionary.md)。成熟做法的研究見 [`docs/experiments/ontology-research.md`](docs/experiments/ontology-research.md)，這些是建議，還沒有逐項決定。

## 目錄結構

```
spec/                 A1 等規範文件（以文字為準）
openspec/             變更提案與規格
samples/              合成的測試資料（不含任何真實資料），說明見 samples/README.md。samples/pipeline/ 是預設 pipeline。samples/graphrag/ 是成品的示範。samples/graph_json/ 是把自己的 graph JSON 接上平台的範例。samples/dictionary/ 是 ontology 字典的示範。samples/formats/ 是 16 種格式的合成資料。samples/aas/ 是 AAS 的 JSON。samples/review_demo/ 是校驗網頁的示範與試做資料
packages/
  kmp-sdk/            第三方唯一可依賴的套件：kmp.contract / kmp.plugin / kmp.agent / kmp.access / kmp.types / kmp.compose / kmp.okf / kmp.dictionary / kmp.chunking / kmp.reading / kmp.tables / kmp.sheets / kmp.images / kmp.office / kmp.safety
  kmp-platform/       平台本體 kmp_platform.*：control、storage、gateway、pipeline、profile、services、artifact、formats、report、access、mcp_server、agent_runtime、driver、show、review、review_web（校驗網頁與 API）、preview
  kmp-service/        pipeline 提供者的服務範本
  kmp-dagster/        Dagster 的 assets、sensor 與註冊指令
plugins/<name>/       每個 plugin 一個目錄，只依賴 kmp-sdk：extract_*（十五個）、densify_basic、densify_facts、cluster_topics、synthesize_topics、compose_chunks、compose_knowledge、compose_sheets、compose_graphrag、compose_okf、compose_aas、compose_okf_any、compose_rag_any、compose_dictionary
agents/<name>/        每個 agent 一個目錄，只依賴 kmp-sdk：qa
tests/
  acceptance/         九個驗收測試（F1）
  conformance/        plugin 的准入檢查與各項改進的核對腳本（B7）
docs/                 說明文件與圖，索引見 docs/README.md
deploy/               compose.yaml：開發機用的 PostgreSQL、MinIO、Milvus。milvus/：Milvus 的設定。dagster/：Dagster 設定。ocr/、embed/：OCR 與 embedding 服務
```

`kmp_platform` 之下的模組與負責的工作項目：`control`（A2）、`gateway`（A3）、`storage`（A4）、`pipeline`（B1、B6）、`profile`（B1）、`review`、`review_web`（C1）、`artifact`（C2）、`access`（D1）、`agent_runtime`（E1–E3）。各組開工時自行建立目錄，位置以此為準。在 `plugins/`、`agents/` 下新增含 `pyproject.toml` 的目錄即自動納入 workspace。

## 依賴規則

| 規則 | 檢查方式 |
|---|---|
| `kmp-sdk` 不得 import `kmp_platform`，除標準函式庫外沒有相依。唯一的例外是 `kmp.images` 可 import PIL，用到它的 plugin 自己宣告 pillow | `tests/test_dependency_rules.py` |
| `plugins/*`、`agents/*` 不得 import `kmp_platform` | 同上 |
| `tests/acceptance` 不得 import `kmp_platform`；其中的 agent 與 plugin 只能用標準函式庫、`kmp`、`python-pptx` | 同上 |
| `kmp_platform` 不得 import `tests` | 同上 |
| `kmp_platform` 各模組只能經對方公開的介面互相呼叫；`access` 是唯一可讀 serving store 的模組，`gateway` 是唯一可持有 model 憑證的模組 | 審查 |

## 執行

需要 [uv](https://docs.astral.sh/uv/) 與 Python 3.11 以上。

```bash
uv sync
uv run pytest                                                    # 未指定受測系統：九個驗收測試失敗，其餘通過
KMP_HIT_RATE=0.2 KMP_DRIVER=tests.acceptance.fake:make uv run pytest   # 以假系統驗證測試框架本身：全部通過
KMP_DRIVER=<module>:<factory> uv run pytest tests/acceptance -m m1   # 對真實系統，只跑某個里程碑
```

| 標記 | 測試 |
|---|---|
| `m1` | 1 回答可引用到頁 |
| `m2` | 2 無 grant 取不到、3 儲存不混放、7 model 呼叫全經 gateway、8 agent 邊界 |
| `m3` | 4 撤回立即生效、5 審核不被重跑覆蓋、6 版本鎖定、9 換 plugin 不改框架 |

命中率門檻、逐題結果、重複執行與為真實系統寫 driver，見 [`docs/engineering/05-operate-and-test.md`](docs/engineering/05-operate-and-test.md)。

## 執行平台（M1）

```bash
docker compose -f deploy/compose.yaml up -d      # PostgreSQL :55432、MinIO :59000、Milvus :19530，只綁本機
export KMP_GATEWAY_URL=https://<LiteLLM 的位址>   # 不含 /v1
export KMP_GATEWAY_KEY=<key>                     # 只放環境變數，不要寫進檔案
export KMP_OCR_URL=http://<OCR_HOST>:8765     # OCR 服務，見 docs/operations/runbook-ocr.md
export KMP_EMBED_URL=http://<OCR_HOST>:8766   # embedding 服務；不設定時檢索只用 BM25
KMP_DRIVER=kmp_platform.driver:make uv run pytest -m m1 -s
docker compose -f deploy/compose.yaml down -v    # 清除，含資料
```

- 儲存的位址可用 `KMP_PG_DSN`、`KMP_S3_ENDPOINT`、`KMP_S3_ACCESS_KEY`、`KMP_S3_SECRET_KEY`、`KMP_MILVUS_URI` 覆寫，預設值對應 `deploy/compose.yaml`。
- `KMP_WORKERS`（預設 4，D151）：平行度。同時限制一輪內同時執行的處理單位數、`ctx.map` 同時處理的項目數、以及這個程序同時送出的 model 與 OCR 呼叫數。設成 1 就回到一次一個。
- Model 名稱寫在呼叫 model 的 plugin 的 `defaults.yaml`（例如 `extract_figure`、`densify_facts`、`cluster_topics`）與 `agents/qa/manifest.yaml`（問答），目前都是 `aird-35b-200k`。
- 頁面轉圖、ppt 與 xls 轉檔需要本機有 LibreOffice（`soffice`，D230）。
- 每個資料管理 project 有自己的 PostgreSQL schema（`dp_<key>`）、MinIO bucket（`dp-<key>`）；`<project>/chunks` 每個版本有自己的 Milvus collection，由部件組成的成品每個部件版本有自己的位置。測試每次建立新的 project，不會自動清除。
- 檢視各階段的產物與執行狀況：`uv run python -m kmp_platform.show [project] [-s 階段] [-p 頁] [--plugin 名稱] [--full]`。唯讀，讀得到所有 project，屬於管理者的工具。加 `--html 檔案` 匯出成單一 HTML 檔：頁面影像疊上各元素的位置，旁邊列出各階段的產物、出處與檢查結果。
- Pipeline 沒有「從頭跑到尾」的流程：`pipeline.pending()` 列出上游已變化的（plugin, 處理單位），`pipeline.run_unit()` 執行一個。M1 由 driver 以迴圈呼叫。Dagster 也呼叫它（D112–D115），接法見 [`docs/engineering/03-write-a-pipeline.md`](docs/engineering/03-write-a-pipeline.md)。

## 更多

- Extract 的 plugin、跨格式共用的輸出、標記與表格、原子事實、profile：[`docs/engineering/08-plugins.md`](docs/engineering/08-plugins.md)。
- OCR 與 embedding 服務的部署：[`docs/operations/runbook-ocr.md`](docs/operations/runbook-ocr.md) 第 7 節。
- 開發環境的儲存問題（Milvus 重啟時 panic、睡眠後容器時鐘落後）的原因與處理：[`docs/operations/runbook-dev-storage.md`](docs/operations/runbook-dev-storage.md)。
- 測試的分層、樣本、基準與數字：[`docs/engineering/05-operate-and-test.md`](docs/engineering/05-operate-and-test.md)。
- 既有的 agent 程式（`agents/qa`、`agent_runtime`）依需求方決定先保留不動，當作 access layer 的測試取用方。
