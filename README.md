# Knowledge Management Platform

公司的知識管理平台。各團隊的文件經 pipeline 整理成可追溯的知識，再發佈成**成品**（artifact）。其他團隊的 agent 用 MCP 取用成品。

> **想了解平台怎麼運作、為什麼這樣設計，看報告 [`docs/report.html`](docs/report.html)。** 下載後用瀏覽器開啟，按 P 切換成投影。
>
> **工程師請從 [`docs/engineering/01-overview.md`](docs/engineering/01-overview.md) 開始讀。** 那一組 8 份文件說明系統現在怎麼運作。內容和本頁或其他舊文件不同時，以那一組為準。

## 平台核心

1. pipeline 提供者用範本寫 pipeline（[`packages/kmp-service`](packages/kmp-service/README.md)）。
2. pipeline 提供者把它 host 成 HTTP 服務。
3. 服務在平台的 pipeline 管理系統註冊。
4. Dagster 依註冊的服務產生 assets，並排程執行。
5. 最後一段 Compose 產生成品。成品由若干**部件**（part）組成，每個部件屬於四種**型別**之一：檢索索引、表格、檔案目錄、關係圖（D178）。
6. 取用方的 agent 用 MCP 取用成品（D179）。
7. Grant、發佈把關、取用紀錄之後再做。

現況（2026-12-10）：第 1–6 點都跑得通。平台已實跑五份成品：GraphRAG（5 個部件）、OKF（4 個）、AAS（4 個）、Naive RAG（1 個）、Hybrid Search RAG（2 個）。2026-12-17 起，通用 OKF Compose 另把 GraphRAG 與 AAS 各轉成一份 OKF 成品（各 4 個部件），共七份。2026-12-18 起，統一 Hybrid Search RAG Compose 另把兩者各轉成一份檢索成品（`rag-graphrag`、`rag-aas`，由 `samples/graphrag/rag_any.py` 發佈），共九份。MCP `search` 有三種 mode：`keyword`、`vector`、`hybrid`。沒有給 mode 時，要查的部件都有向量就用 `vector`，否則用 `keyword`（D264）。2026-12-25 起，平台加工時為每份成品另外產生 `okf_bundle`、`okf_links`、`okf_catalog`、`rag_chunks` 四個部件，向量只建在 `rag_chunks`（D237）。上面的部件數不含這四個。MCP server 只走 stdio，**沒有權限把關**，只供本機示範。尚未實作的有：

- grant 的簽核與撤銷、發佈把關與審核、取用紀錄、撤回過濾。
- 快照與同一 project 的成品一起換版、部件的宣告表。
- 服務的身分驗證。

向量：內建 plugin 的路徑與服務加 Dagster 的路徑都已用 bge-m3 跑過（2026-12-11）。`rag-graphrag`、`rag-aas` 也用 bge-m3 發佈過一次（2026-12-18，[`docs/experiments/rag-conversion.md`](docs/experiments/rag-conversion.md) R5）。

預設 pipeline（`samples/pipeline/`）：2026-12-18 用真實模型跑過 3 份合成 PPTX，見 [`docs/experiments/default-pipeline.md`](docs/experiments/default-pipeline.md) E5、E6。PDF 沒有跑。16 種副檔名的支援（`openspec/changes/general-pipeline-formats/`）已實作，只用假的 model 測過。真的 model 還沒跑，伺服器上的安裝與量測（第 9 階段）還沒做。決策見 `design-notes.html` D220–D232。

範圍：agent 由另一個團隊開發，不在本平台範圍（D173）。平台不處理機密等級，誰能取用只由 grant 決定（D177）。內建 plugin 在平台行程內執行，不以隔離為設計目標，由平台團隊審核（D176）。其他團隊的 plugin 各自架服務（D156）。

名詞：**pipeline 提供者**＝寫 pipeline、架服務、註冊的一方。**取用方**＝讀成品的一方。**grant**＝取用許可。**access layer**＝取用的唯一入口。完整的對照表見 [`docs/README.md`](docs/README.md#名詞)。

## 依讀者的閱讀路徑

| 你是 | 依序讀 |
|---|---|
| pipeline 提供者 | 1. 本頁「平台核心」 2. [`slides-pipeline.html`](slides-pipeline.html)（可選，10 分鐘看全貌） 3. [`docs/interfaces/pipeline-provider-quickstart.md`](docs/interfaces/pipeline-provider-quickstart.md) 4. [`packages/kmp-service/README.md`](packages/kmp-service/README.md) 5. [`docs/interfaces/plugin-service-onboarding.md`](docs/interfaces/plugin-service-onboarding.md) 6. [`docs/interfaces/default-pipeline.md`](docs/interfaces/default-pipeline.md)（可直接使用的預設 pipeline） 7. [`docs/interfaces/compose-guide-graphrag.md`](docs/interfaces/compose-guide-graphrag.md) 8. [`docs/interfaces/graphrag-end-to-end.md`](docs/interfaces/graphrag-end-to-end.md)、[`docs/interfaces/okf-and-aas-artifacts.md`](docs/interfaces/okf-and-aas-artifacts.md)、[`docs/interfaces/naive-and-hybrid-rag-artifacts.md`](docs/interfaces/naive-and-hybrid-rag-artifacts.md) 9. [`docs/interfaces/generic-okf-compose.md`](docs/interfaces/generic-okf-compose.md)（把自己的成品多轉一份 OKF） |
| 取用方 | 1. 本頁「平台核心」 2. [`docs/interfaces/interface-agent-team.md`](docs/interfaces/interface-agent-team.md) 3. [`docs/interfaces/graphrag-end-to-end.md`](docs/interfaces/graphrag-end-to-end.md)（怎麼接 MCP 客戶端） 4. [`docs/interfaces/naive-and-hybrid-rag-artifacts.md`](docs/interfaces/naive-and-hybrid-rag-artifacts.md)（`search` 的三種 mode） 5. [`docs/artifact/artifact-management.md`](docs/artifact/artifact-management.md) 第 10 節（每種型別能怎麼查） |
| 平台開發者 | 1. 本頁 2. [`slides-developer.html`](slides-developer.html)（pipeline 怎麼開發、資料實際怎麼存） 3. [`design-notes.html`](design-notes.html)：先看名詞對照與決策索引 4. [`spec/A1-contract-and-interfaces.md`](spec/A1-contract-and-interfaces.md) 5. [`docs/architecture/README.md`](docs/architecture/README.md)，再開 [`explorer.html`](docs/architecture/explorer.html) 6. [`docs/data-model/data-model.md`](docs/data-model/data-model.md) 7. [`docs/artifact/artifact-management.md`](docs/artifact/artifact-management.md) 8. `openspec/changes/` 中進行中的變更 |
| 主管 | [`slides-pipeline.html`](slides-pipeline.html)、[`slides-extract.html`](slides-extract.html)、[`slides-artifact.html`](slides-artifact.html)、[`slides-okf-conversion.html`](slides-okf-conversion.html)（任何成品怎麼轉成統一的 OKF）、[`slides-ontology.html`](slides-ontology.html)（ontology 功能：接在 publish 之後的 ontology 管理，設計提案） |

全部文件的索引見 [`docs/README.md`](docs/README.md)。

ontology 字典（2026-12-23）：第 1、2 期已實作。中央團隊把詞條表做成字典 artifact，Agent 讀字典把 alias 加進 query。示範的 rdb 路徑與 retrieval 路徑都實跑過（2026-12-23）。retrieval 路徑用了字典後回傳整份資料，原因未查。用法與限制見 [`docs/interfaces/ontology-dictionary.md`](docs/interfaces/ontology-dictionary.md)。成熟做法的研究見 [`docs/experiments/ontology-research.md`](docs/experiments/ontology-research.md)，這些是建議，還沒有逐項決定。

新的平台流程（2026-12-23 定的方向，**已實作 publish 與 release 分開、內容版本與加工版本兩層、加工時轉成 OKF 頁與檢索段落**）：artifact 經人工驗證後 publish，平台再把它轉成 unified OKF artifact，做 embedding 管理與 ontology 管理，最後 release。四個預設待確認。見 [`docs/artifact/platform-flow.md`](docs/artifact/platform-flow.md) 與 `design-notes.html` D215–D219。

## 目錄結構

```
spec/                 A1 等規範文件（以文字為準）
openspec/             變更提案與規格
samples/              合成的測試資料（不含任何真實資料），說明見 samples/README.md。samples/pipeline/ 是預設 pipeline。samples/graphrag/ 是成品的示範。samples/dictionary/ 是 ontology 字典的示範。samples/formats/ 是 16 種格式的合成資料
packages/
  kmp-sdk/            第三方唯一可依賴的套件：kmp.contract / kmp.plugin / kmp.agent / kmp.access / kmp.types / kmp.compose / kmp.okf / kmp.dictionary / kmp.chunking / kmp.reading / kmp.tables / kmp.sheets / kmp.images / kmp.office / kmp.safety
  kmp-platform/       平台本體 kmp_platform.*：control、storage、gateway、pipeline、profile、services、artifact、formats、report、access、mcp_server、agent_runtime、driver、show
  kmp-service/        pipeline 提供者的服務範本
  kmp-dagster/        Dagster 的 assets、sensor 與註冊指令
plugins/<name>/       每個 plugin 一個目錄，只依賴 kmp-sdk：extract_*（十四個）、densify_basic、densify_facts、cluster_topics、synthesize_topics、compose_chunks、compose_knowledge、compose_sheets、compose_graphrag、compose_okf、compose_aas、compose_okf_any、compose_rag_any、compose_dictionary
agents/<name>/        每個 agent 一個目錄，只依賴 kmp-sdk：qa
tests/
  acceptance/         九個驗收測試（F1）
  conformance/        plugin 的准入檢查與各項改進的核對腳本（B7）
docs/                 說明文件與圖，索引見 docs/README.md
deploy/               compose.yaml：開發機用的 PostgreSQL、MinIO、Milvus。milvus/：Milvus 的設定。dagster/：Dagster 設定。ocr/、embed/：OCR 與 embedding 服務
```

`kmp_platform` 之下的模組與負責的工作項目：`control`（A2）、`gateway`（A3）、`storage`（A4）、`pipeline`（B1、B6）、`profile`（B1）、`review`（C1）、`artifact`（C2）、`access`（D1）、`agent_runtime`（E1–E3）。各組開工時自行建立目錄，位置以此為準。在 `plugins/`、`agents/` 下新增含 `pyproject.toml` 的目錄即自動納入 workspace。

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

命中率門檻、逐題結果、重複執行與為真實系統寫 driver，見 [`docs/testing/testing-strategy.md`](docs/testing/testing-strategy.md) 2.3。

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
- Pipeline 沒有「從頭跑到尾」的流程：`pipeline.pending()` 列出上游已變化的（plugin, 處理單位），`pipeline.run_unit()` 執行一個。M1 由 driver 以迴圈呼叫。Dagster 也呼叫它（D112–D115），接法見 [`docs/interfaces/pipeline-provider-quickstart.md`](docs/interfaces/pipeline-provider-quickstart.md)。

## 更多

- Extract 的 plugin、跨格式共用的輸出、標記與表格、原子事實、profile：[`docs/pipeline/extract.md`](docs/pipeline/extract.md)。
- OCR 與 embedding 服務的部署：[`docs/operations/runbook-ocr.md`](docs/operations/runbook-ocr.md) 第 7 節。
- 開發環境的儲存問題（Milvus 重啟時 panic、睡眠後容器時鐘落後）的原因與處理：[`docs/operations/runbook-dev-storage.md`](docs/operations/runbook-dev-storage.md)。
- 測試的分層、樣本、基準與數字：[`docs/testing/testing-strategy.md`](docs/testing/testing-strategy.md)。
- 既有的 agent 程式（`agents/qa`、`agent_runtime`）依需求方決定先保留不動，當作 access layer 的測試取用方。
