# 文件索引

> **想了解平台怎麼運作、為什麼這樣設計，看報告 [`report.html`](report.html)。** 下載後用瀏覽器開啟，按 P 切換成投影。
>
> **工程師文件已整併成 [`engineering/`](engineering/01-overview.md) 下的 8 份：**
> [全貌](engineering/01-overview.md)、[general pipeline](engineering/02-general-pipeline.md)、[自己寫 pipeline](engineering/03-write-a-pipeline.md)、[artifact 與 MCP](engineering/04-artifacts-and-mcp.md)、[執行與測試](engineering/05-operate-and-test.md)、[資料模型](engineering/06-data-model.md)、[量測結果](engineering/07-measurements.md)、[每個 plugin 怎麼運作](engineering/08-plugins.md)。
> 內容和下列舊文件不同時，以這 8 份為準。

本目錄放平台的說明文件與圖。設計決策與理由記在根目錄的 `design-notes.html`（決策編號 Dn）。共用契約與介面規範在 `spec/A1-contract-and-interfaces.md`。各項變更的提案在 `openspec/changes/`，已完成的在 `openspec/changes/archive/`。本目錄的文件都以它們為依據，不另立規則。

平台核心的七點寫在根目錄 [`README.md`](../README.md) 開頭。先讀那一段，再依下表選路徑。

## 依讀者的閱讀路徑

**pipeline 提供者**（寫 pipeline、架服務、註冊、寫 Compose）：

1. 根目錄 `README.md` 的「平台核心」。
2. `slides-pipeline.html`（可選，10 分鐘看全貌）。
3. [interfaces/pipeline-provider-quickstart.md](interfaces/pipeline-provider-quickstart.md)：範本 → 服務 → 註冊 → Dagster → Compose → MCP 走一次。
4. [`packages/kmp-service/README.md`](../packages/kmp-service/README.md)：服務範本要改哪些檔。
5. [interfaces/plugin-service-onboarding.md](interfaces/plugin-service-onboarding.md)：服務與註冊的規則、平台檢查什麼。
6. [interfaces/default-pipeline.md](interfaces/default-pipeline.md)：可直接使用的預設 pipeline（`samples/pipeline/`），改設定、換一段或只取用成品。
7. [interfaces/compose-guide-graphrag.md](interfaces/compose-guide-graphrag.md)：用四種型別的部件寫 Compose。
8. [interfaces/graphrag-end-to-end.md](interfaces/graphrag-end-to-end.md)、[interfaces/okf-and-aas-artifacts.md](interfaces/okf-and-aas-artifacts.md)、[interfaces/naive-and-hybrid-rag-artifacts.md](interfaces/naive-and-hybrid-rag-artifacts.md)：五份實跑的成品。
9. 查細節時：[architecture/responsibilities.md](architecture/responsibilities.md)、A1 第 3、5 節。

**取用方**（用 agent 讀成品）：

1. 根目錄 `README.md` 的「平台核心」。
2. [interfaces/interface-agent-team.md](interfaces/interface-agent-team.md)：身分、grant、可用的操作、義務。
3. [interfaces/graphrag-end-to-end.md](interfaces/graphrag-end-to-end.md)：怎麼接 MCP 客戶端。
4. [interfaces/naive-and-hybrid-rag-artifacts.md](interfaces/naive-and-hybrid-rag-artifacts.md)：`search` 的三種 mode（`keyword`、`vector`、`hybrid`）。
5. 查細節時：[artifact/artifact-management.md](artifact/artifact-management.md) 第 10 節（每種型別能怎麼查）、A1 第 7 節（envelope）。

**平台開發者**：

1. 根目錄 `README.md`：目錄、依賴規則、執行。
2. `slides-developer.html`：pipeline 怎麼開發、資料實際怎麼存。
3. `design-notes.html`：先看開頭的名詞對照與決策索引，再看第 0 節。
4. `spec/A1-contract-and-interfaces.md`。
5. [architecture/README.md](architecture/README.md) 第 1、2 節，再開 [architecture/explorer.html](architecture/explorer.html)。
6. [data-model/data-model.md](data-model/data-model.md)。
7. [artifact/artifact-management.md](artifact/artifact-management.md)。
8. `openspec/changes/` 中進行中的變更。
9. [testing/testing-strategy.md](testing/testing-strategy.md)、[pipeline/extract.md](pipeline/extract.md)、[operations/runbook-ocr.md](operations/runbook-ocr.md)。

**主管**：讀下表「給誰」欄標有主管的五份投影片。

## 投影片

投影片都在根目錄，用瀏覽器開啟。

| 檔案 | 給誰 | 內容 |
|---|---|---|
| `slides-pipeline.html` | 主管、pipeline 提供者 | Pipeline 與 plugin、落地到 Dagster |
| `slides-extract.html` | 主管 | Extract 階段 |
| `slides-artifact.html` | 主管 | 成品管理系統：部件與型別、GraphRAG 例子、請主管決定的事 |
| `slides-developer.html` | 平台開發者 | pipeline 怎麼開發、資料實際怎麼存。第 37–46 張是統一 OKF Compose |
| `slides-okf-conversion.html` | 主管、組長、同事 | 任何成品怎麼轉成統一的 OKF：四條規則、四個保證、結果與限制 |
| `slides-ontology.html` | 主管、組長 | ontology 功能的設計提案：新流程裡 ontology 管理的位置、五個部分各自的狀態（已實作、已定未實作、待確認、提案）、dictionary 的形狀與儲存、已定與待確認的事項，附錄有原型的數字與 DDL。2026-12-23 依 D215 更新（見 [artifact/platform-flow.md](artifact/platform-flow.md)） |
| `archive/slides-2026-12-06-overview.html` | — | 歷史紀錄：2026-12-06 的全平台規劃簡報（原 `slides.html`） |

根目錄另有說明頁 `generic-okf.html`：通用 OKF 轉換的捲動式長版說明，給組長。

`slides-artifact.html` 的 pptx 版不放在 repo。需要時從 html 轉出。

## 其他位置的文件

本目錄以外的說明文件如下。

| 檔案 | 給誰 | 說明 |
|---|---|---|
| [`README.md`](../README.md) | 所有人 | 平台核心的七點、現況、依讀者的閱讀路徑、目錄結構、依賴規則、執行方式 |
| `design-notes.html` | 平台開發者 | 設計決策與理由（決策編號 Dn）。開頭有名詞對照與決策索引 |
| [`spec/A1-contract-and-interfaces.md`](../spec/A1-contract-and-interfaces.md) | 平台開發者、pipeline 提供者 | 共用契約與兩個介面（pipeline plugin、access layer）的規範 |
| `openspec/changes/` | 平台開發者 | 進行中的變更提案。每個 change 有 proposal、design、tasks 與 specs |
| `openspec/changes/archive/` | 平台開發者 | 已完成並歸檔的變更，是歷史紀錄 |
| `openspec/specs/` | 平台開發者 | 歸檔的變更合併後的現行規格 |
| [`packages/kmp-service/README.md`](../packages/kmp-service/README.md) | pipeline 提供者 | 服務範本要改哪些檔、怎麼啟動與註冊 |
| [`samples/README.md`](../samples/README.md) | 平台開發者 | 合成樣本的清單、產生腳本、各測試用哪個檔 |
| [`samples/pipeline/README.md`](../samples/pipeline/README.md) | pipeline 提供者 | 預設 pipeline 的範例怎麼執行 |
| [`samples/graphrag/README.md`](../samples/graphrag/README.md) | pipeline 提供者 | 成品示範（GraphRAG、OKF、AAS、RAG）的腳本怎麼執行 |
| [`experiments/general-pipeline-lab/README.md`](experiments/general-pipeline-lab/README.md) | 平台開發者 | [experiments/general-pipeline-research.md](experiments/general-pipeline-research.md) 用到的實驗腳本 |
| `generic-okf.html` | 組長 | 通用 OKF 轉換的捲動式長版說明 |

`samples/formats/` 下的 `.md` 檔是測試資料，不是說明文件。`packages/kmp-platform/src/kmp_platform/show.html` 是檢視指令 `--html` 用的版面，也不是說明文件。

## 名詞

全部文件用同一組名詞。`design-notes.html` 的歷史決策保留原文，開頭另有對照表。程式與 openspec 的識別字不改。

| 名詞 | 意思 | 舊稱 |
|---|---|---|
| pipeline 提供者 | 寫 pipeline、把它架成服務、在平台註冊的一方 | 資料負責人、data owner、服務擁有者、資料管理者、data project 負責人 |
| 取用方 | 讀成品的一方，含另一個團隊的 agent | 消費端 |
| 成品 | pipeline 最後發佈、給取用方讀的資料（artifact） | artifact |
| 部件 | 成品的組成部分（`part`）。一份成品有一或多個部件 | 成品部件 |
| 型別 | 部件的四種基本型別：檢索索引、表格、檔案目錄、關係圖 | 格式、四種格式 |
| grant | 取用許可。誰能讀哪份成品只由它決定 | 許可、取用許可 |
| access layer | 取用的唯一入口。取用方經 MCP 連到它（D179） | 存取層、取用介面 |
| Extract plugin | Extract 階段的一個 plugin | Extract 的部件 |

## 分類

| 目錄 | 內容 | 從哪份讀起 |
|---|---|---|
| [architecture/](architecture/) | 架構圖（C4、資料流與信任邊界、泳道、序列、狀態、成品管理系統）、威脅模型、責任分界 | [architecture/README.md](architecture/README.md) |
| [data-model/](data-model/) | 資料模型與 ER 圖 | [data-model/data-model.md](data-model/data-model.md) |
| [artifact/](artifact/) | 成品的交付、存放、取用，以及 publish 之後到 release 的平台流程 | [artifact/artifact-management.md](artifact/artifact-management.md) |
| [interfaces/](interfaces/) | 給 pipeline 提供者與取用方的介面文件 | 見上方的閱讀路徑 |
| [pipeline/](pipeline/) | Pipeline 各階段的說明 | [pipeline/extract.md](pipeline/extract.md) |
| [operations/](operations/) | 營運手冊：OCR 服務、開發環境的儲存 | [operations/runbook-ocr.md](operations/runbook-ocr.md) |
| [testing/](testing/) | 測試策略 | [testing/testing-strategy.md](testing/testing-strategy.md) |
| [experiments/](experiments/) | 實驗紀錄：可引用的量測數據，含日期、環境、方法、結果、限制。另有研究紀錄（文獻與來源） | [experiments/okf-conversion.md](experiments/okf-conversion.md) |
| [archive/](archive/) | 歷史紀錄，不再更新 | 開頭一行寫明被什麼取代 |

[architecture/explorer.html](architecture/explorer.html) 是架構地圖（瀏覽器直接開啟，離線可用）。地圖上每一塊的說明欄列出相關文件（到章節）與 drawio 原始檔（到頁），文件可在頁內閱讀。頁內閱讀用的是 `architecture/explorer-docs.js`。**文件或 drawio 改動後要重跑 `python3 docs/architecture/gen_explorer_docs.py`**（只用標準函式庫）。這個檔不存在時 explorer 仍可用，文件連結改為一般連結。

## 各檔

### architecture/

| 檔案 | 說明 |
|---|---|
| [README.md](architecture/README.md) | 架構說明：C4 第 1–3 層、資料流與信任邊界、各容器的憑證、已知落差，第 6 節是全部圖的索引與重新匯出的指令 |
| [threat-model.md](architecture/threat-model.md) | 服務型 plugin 與成品部件的威脅模型（T 編號） |
| [responsibilities.md](architecture/responsibilities.md) | 平台與 pipeline 提供者的責任分界 |
| [explorer.html](architecture/explorer.html) | 互動式架構地圖：逐層放大、導覽路線、成品 CRUD、頁內閱讀文件、文件與圖總覽 |
| `gen_explorer_docs.py` | 讀 `docs/**/*.md`、`spec/A1-contract-and-interfaces.md` 與五個 drawio 的頁名，寫出 `explorer-docs.js`；文件或圖改動後重跑 |
| `explorer-docs.js` | 由 `gen_explorer_docs.py` 產生，不要手改 |
| `architecture.drawio` | C4 與資料流圖的原始檔（六頁），在 draw.io 編輯 |
| `behavior.drawio` | 泳道、序列、狀態圖的原始檔，由 `gen_behavior/build.py` 產生，不要直接編輯 |
| `artifact-system.drawio` | 成品管理系統圖的原始檔，由 `gen_behavior/artifact_system.py` 產生，不要直接編輯 |
| `gen_behavior/` | 產生上面兩個 drawio 並匯出 PNG 的腳本 |
| `diagrams/c4/` | 由 `architecture.drawio` 匯出：`c4-*.png`、`dfd-trust-boundaries.png` |
| `diagrams/behavior/` | 由 `behavior.drawio` 匯出：`swimlane-*.png`、`sequence-*.png`、`state-*.png` |
| `diagrams/artifact/` | 由 `artifact-system.drawio` 匯出：`artifact-*.png` |

### data-model/

| 檔案 | 說明 |
|---|---|
| [data-model.md](data-model/data-model.md) | 已實作程式的資料模型：record、payload 類型、各儲存與 control plane 的表；第 11 節是 ER 圖索引與重新產生的指令 |
| `er-diagram.drawio` | ER 圖（四頁：總覽、資料管理 project、control plane、四種型別），由 `gen_er_diagram.py` 產生 |
| `er-by-component.drawio` | 依 C4 元件拆分的 ER 圖（15 頁），由 `gen_er_diagram.py` 產生 |
| `gen_er_diagram.py` | 產生上面兩個 drawio 與 `data-model.md` 第 11 節的 Mermaid |
| `er/` | 匯出的 PNG：`er-1`–`er-4`（總覽四張）、`er-c-01`–`er-c-15`（依元件十五張） |

### artifact/

| 檔案 | 說明 |
|---|---|
| [artifact-management.md](artifact/artifact-management.md) | 成品管理系統：為什麼、全貌、規則摘要、現況（唯一的現況表）、四種型別的 CRUD |
| [platform-flow.md](artifact/platform-flow.md) | 2026-12-23 定的平台流程：人工驗證 → publish → 轉成 unified OKF → embedding 管理 → ontology 管理 → release。已定的方向、內容版本與加工版本、release 指標、四個工作包、現況對照表、可能受影響的檔案。**已實作 publish 與 release 分開、內容版本與加工版本兩層** |

### interfaces/

| 檔案 | 說明 |
|---|---|
| [pipeline-provider-quickstart.md](interfaces/pipeline-provider-quickstart.md) | 給 pipeline 提供者：從範本到成品被 MCP 查到，五段走一次 |
| [plugin-service-onboarding.md](interfaces/plugin-service-onboarding.md) | 給 pipeline 提供者：把 plugin 架成服務並註冊到平台的規則 |
| [compose-guide-graphrag.md](interfaces/compose-guide-graphrag.md) | 給 pipeline 提供者：以平台實跑的 GraphRAG 為例，用四種型別的部件寫 Compose |
| [graphrag-end-to-end.md](interfaces/graphrag-end-to-end.md) | 平台上實跑的 GraphRAG：樣本 → pipeline → 五個部件 → 經 MCP server 查詢；怎麼跑、怎麼接 MCP 客戶端、限制 |
| [okf-and-aas-artifacts.md](interfaces/okf-and-aas-artifacts.md) | 平台上實跑的另外兩份成品：OKF 與 AAS，各 4 個部件 |
| [default-pipeline.md](interfaces/default-pipeline.md) | 給 pipeline 提供者：預設 pipeline 的後半段（主題分群、主題綜合、知識 Compose）；三份契約、設定、上下文長度、限制。可執行的範例在 `samples/pipeline/` |
| [validation-handoff.md](interfaces/validation-handoff.md) | 給校驗平台團隊：我們交出的套件、交回的決定、沿用規則、收件檢查。草案，**還沒實作** |
| [generic-okf-compose.md](interfaces/generic-okf-compose.md) | 通用 OKF Compose（第一階段）：任何成品的部件只看型別轉成 OKF 成品；設定、轉換規則、葉子併入、限制 |
| [generic-rag-compose.md](interfaces/generic-rag-compose.md) | 統一 Hybrid Search RAG Compose：任何成品的部件只看型別切成檢索段落；四條規則、段落鍵、`src` 回指、四個保證、與統一 OKF 的對照、限制 |
| [ontology-dictionary.md](interfaces/ontology-dictionary.md) | ontology 字典的第 1、2 期（已實作）：字典解決的問題、字典 artifact 的形狀與欄位、詞條表的寫法與完整例子、檢查、多義的規則、Agent 怎麼用 `expand`、實跑的結果、已知的限制。可執行的範例在 `samples/dictionary/` |
| [naive-and-hybrid-rag-artifacts.md](interfaces/naive-and-hybrid-rag-artifacts.md) | 平台上實跑的 Naive RAG（1 個部件）與 Hybrid Search RAG（2 個部件）；MCP `search` 的三種 mode 與比較結果 |
| [interface-agent-team.md](interfaces/interface-agent-team.md) | 給取用方（Agent 系統開發團隊）：身分、grant、操作、義務（草稿，尚未經雙方確認） |

### pipeline/

| 檔案 | 說明 |
|---|---|
| [extract.md](pipeline/extract.md) | Extract 的十四個 plugin、跨格式共用的輸出、標記與表格、原子事實、profile |

### operations/

| 檔案 | 說明 |
|---|---|
| [runbook-ocr.md](operations/runbook-ocr.md) | OCR 服務的概觀、日常檢查、部署與回復、已知故障與處置；第 7 節含 embedding 服務的部署 |
| [runbook-dev-storage.md](operations/runbook-dev-storage.md) | 開發環境的儲存問題：Milvus 重啟時 panic（`leader changed`）的原因、`snapshot-count` 的修法、救回壞掉的環境、備份 volume、健康檢查。開發機睡眠後容器時鐘落後，MinIO 回 `RequestTimeTooSkewed` |

### testing/

| 檔案 | 說明 |
|---|---|
| [testing-strategy.md](testing/testing-strategy.md) | 需求方的規定、測試分層、合成樣本與基準、新增 plugin 時要加的檢查 |

### experiments/

| 檔案 | 說明 |
|---|---|
| [default-pipeline.md](experiments/default-pipeline.md) | 預設 pipeline 的實驗紀錄：合成語料的分群評分、平台上的替身實跑、上下文長度的推估、真實模型的兩次實跑（含品質觀察）。量測腳本是 `samples/pipeline/measure.py` |
| [okf-conversion.md](experiments/okf-conversion.md) | 通用 OKF 轉換的實驗紀錄：示範資料的結果、大的合成成品在平台上的轉換與發佈（修正前後）、`meta` 上限、2c 提示的推估。量測腳本是 `samples/graphrag/okf_bench.py` |
| [rag-conversion.md](experiments/rag-conversion.md) | 統一 Hybrid Search RAG 轉換的實驗紀錄：示範資料的段數與名次（假向量與真實向量）、大的合成成品在記憶體中的轉換、檢索檢查 |
| [ontology-research.md](experiments/ontology-research.md) | 研究紀錄（文獻，不是量測）：ontology 字典與 annotation 九個事項的成熟做法、來源與查證程度、對提案的建議。建議還沒有逐項決定 |
| [general-pipeline-research.md](experiments/general-pipeline-research.md) | 研究紀錄（文獻、原始碼與合成資料的本機實驗）：general pipeline 的格式、切頁、編碼、上限、影像、SVG、加密、Cluster、Synthesize、去重、回報、驗收。每題有選項、依據、查證程度與建議。腳本在 `experiments/general-pipeline-lab/` |
| [general-pipeline-stage9.md](experiments/general-pipeline-stage9.md) | general pipeline 的實驗紀錄：用真實 model 量測八組合成資料、大型資料與獨立驗證資料，修正前後對照，參數量測，限制，給主管的摘要。量測腳本是 `samples/pipeline/bench.py`、`grade.py`、`stage9.py` |

### archive/

| 檔案 | 說明 |
|---|---|
| [composite-artifact-impact.md](archive/composite-artifact-impact.md) | 歷史紀錄：D178 的影響盤點與修訂草案。Q5–Q23 已搬到 `design-notes.html` 第 12 節 |
| [artifact-management-qa.md](archive/artifact-management-qa.md) | 歷史紀錄：搭配 `slides-artifact.html` 的主管問答 |
| [A1-review-history.md](archive/A1-review-history.md) | 歷史紀錄：A1 0.3-draft 到 0.10-draft 的修正 |
| [architecture-review-2026-12-06.md](archive/architecture-review-2026-12-06.md) | 歷史紀錄：2026-12-06 架構審查中影響 A1 的五項（D105–D109 已決定） |
