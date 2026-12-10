# 文件索引

本目錄放平台的說明文件與圖。設計決策與其理由記在根目錄的 `design-notes.html`（決策編號 Dn），共用契約與介面規範在 `spec/A1-contract-and-interfaces.md`，各項變更的提案在 `openspec/changes/`；本目錄的文件都以它們為依據，不另立規則。

第一次讀：先看 [architecture/README.md](architecture/README.md) 第 1、2 節（系統情境與容器），再開 [architecture/explorer.html](architecture/explorer.html) 從全圖逐層放大；要看資料怎麼存，讀 [data-model/data-model.md](data-model/data-model.md)。

[architecture/explorer.html](architecture/explorer.html) 是所有文件與圖的入口（瀏覽器直接開啟，離線可用）：地圖上每一塊的說明欄列出相關文件（到章節）與 drawio 原始檔（到頁），文件在頁內閱讀，文件裡的連結與圖都點得開；工具列的「文件與圖」列出本目錄全部文件與 drawio，每一份都標出它在地圖上的位置。頁內閱讀用的是 `architecture/explorer-docs.js`，**文件或 drawio 改動後要重跑 `python3 docs/architecture/gen_explorer_docs.py`**（只用標準函式庫）；這個檔不存在時 explorer 仍可用，文件連結改為一般連結。

## 分類

| 目錄 | 內容 | 從哪份讀起 |
|---|---|---|
| [architecture/](architecture/) | 架構圖（C4、資料流與信任邊界、泳道、序列、狀態、成品管理系統）、威脅模型、責任分界 | [architecture/README.md](architecture/README.md) |
| [data-model/](data-model/) | 資料模型與 ER 圖 | [data-model/data-model.md](data-model/data-model.md) |
| [artifact/](artifact/) | 成品（artifact）的交付、存放、取用：設計說明與問答 | [artifact/artifact-management.md](artifact/artifact-management.md) |
| [interfaces/](interfaces/) | 給其他團隊的介面文件 | 依讀者選一份 |
| [operations/](operations/) | 營運手冊 | [operations/runbook-ocr.md](operations/runbook-ocr.md) |
| [testing/](testing/) | 測試策略 | [testing/testing-strategy.md](testing/testing-strategy.md) |

## 各檔

### architecture/

| 檔案 | 說明 |
|---|---|
| [README.md](architecture/README.md) | 架構說明：C4 第 1–3 層、資料流與信任邊界、各容器的憑證、已知落差，第 6 節是全部圖的索引與重新匯出的指令 |
| [threat-model.md](architecture/threat-model.md) | 服務型 plugin 與 artifact 四種格式的威脅模型（T 編號） |
| [responsibilities.md](architecture/responsibilities.md) | 平台與服務負責人的責任分界 |
| [explorer.html](architecture/explorer.html) | 互動式總覽與文件入口（離線可開）：逐層放大、導覽路線、成品 CRUD、頁內閱讀文件、文件與圖總覽，細節處可開啟各 PNG |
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
| `er-diagram.drawio` | ER 圖（四頁：總覽、資料管理 project、control plane、四種格式），由 `gen_er_diagram.py` 產生 |
| `er-by-component.drawio` | 依 C4 元件拆分的 ER 圖（15 頁），由 `gen_er_diagram.py` 產生 |
| `gen_er_diagram.py` | 產生上面兩個 drawio 與 `data-model.md` 第 11 節的 Mermaid |
| `er/` | 匯出的 PNG：`er-1`–`er-4`（總覽四張）、`er-c-01`–`er-c-15`（依元件十五張） |

### artifact/

| 檔案 | 說明 |
|---|---|
| [artifact-management.md](artifact/artifact-management.md) | 成品資料管理系統的設計說明：一套系統、交付與取用兩個介面，待決事項 |
| [artifact-management-qa.md](artifact/artifact-management-qa.md) | 搭配 `slides-artifact.html` 的主管問答，附查證依據 |
| [composite-artifact-impact.md](artifact/composite-artifact-impact.md) | 2026-12-10 成品改為「部件的組合」（D178）：新舊模型對照、修訂草案、逐檔影響清單、待確認問題（工作文件） |

### interfaces/

| 檔案 | 說明 |
|---|---|
| [interface-agent-team.md](interfaces/interface-agent-team.md) | 平台與 Agent 系統開發團隊之間的介面（草稿，尚未經雙方確認） |
| [plugin-service-onboarding.md](interfaces/plugin-service-onboarding.md) | 給資料管理 project 負責人：把 plugin 架成服務並註冊到平台 |
| [compose-guide-graphrag.md](interfaces/compose-guide-graphrag.md) | 給要寫自己 Compose 的資料負責人：以 GraphRAG 為例，用四種基本型別組成成品（部件、`refs`、本機檢查）；依提案撰寫，平台端尚未實作。可執行的範例在 [`samples/graphrag/`](../samples/graphrag/) |

### operations/

| 檔案 | 說明 |
|---|---|
| [runbook-ocr.md](operations/runbook-ocr.md) | OCR 服務的概觀、日常檢查、部署與回復、已知故障與處置 |

### testing/

| 檔案 | 說明 |
|---|---|
| [testing-strategy.md](testing/testing-strategy.md) | 需求方的規定、測試分層、合成樣本與基準、新增 plugin 時要加的檢查 |
