# 文件索引

先依你的需要選一份：

| 你想做什麼 | 讀這份 |
|---|---|
| 查名詞的意思，從原始檔案到 agent 取用的知識 | 術語表 [`glossary.html`](glossary.html)。下載後用瀏覽器開啟 |
| 了解平台怎麼運作、為什麼這樣設計 | 報告 [`report.html`](report.html)。下載後用瀏覽器開啟，按 P 切換成投影 |
| 從 clone 開始，把整條路跑一次，直到 agent 查得到（給 agent 或人照著做） | [`engineering/09-run-end-to-end.md`](engineering/09-run-end-to-end.md) |
| 開發平台、寫 pipeline、用 agent 查 artifact | [`engineering/01-overview.md`](engineering/01-overview.md)。它說明其他工程師文件各回答什麼 |

其他文件：

| 文件 | 內容 |
|---|---|
| [`operations/runbook-ocr.md`](operations/runbook-ocr.md) | OCR 與 embedding 服務的檢查、部署、回復與故障處理 |
| [`operations/runbook-dev-storage.md`](operations/runbook-dev-storage.md) | 開發機的儲存問題：Milvus 重啟失敗、睡眠後時鐘落後、備份 |
| [`interfaces/validation-handoff.md`](interfaces/validation-handoff.md) | 和校驗平台交接的格式（草案） |
| [`interfaces/review-api.md`](interfaces/review-api.md) | 校驗網頁的用法，以及給校驗平台用的 HTTP API |
| [`interfaces/ontology-dictionary.md`](interfaces/ontology-dictionary.md)、[`experiments/ontology-research.md`](experiments/ontology-research.md) | ontology 字典的用法，以及成熟做法的研究 |
| [`experiments/general-pipeline-lab/`](experiments/general-pipeline-lab/) | 研究用的實驗腳本。有些測試會用到 |
| [`planning/`](planning/) | 規劃紀錄 |
| [`../design-notes.html`](../design-notes.html) | 設計決策與理由（編號 Dn） |
| [`../spec/A1-contract-and-interfaces.md`](../spec/A1-contract-and-interfaces.md) | 契約與介面規範 |
| `../openspec/changes/` | 變更提案 |
| [`../prototypes/review/`](../prototypes/review/) | 校驗畫面的樣本，資料寫死在網頁裡。正式的校驗網頁是 `kmp_platform.review_web`（D292），它沿用樣本的左右對照、框線與按鍵。樣本保留作為設計紀錄，不再更新 |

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

## 已刪除的舊文件

2026-12-29 刪除 103 個舊檔：架構圖、舊的介面文件、舊的實驗紀錄與舊簡報。工程師文件已取代它們。

設計紀錄、規範與變更提案保留原文，所以仍可能提到這些檔名。要看舊檔時，到 commit [`b7acd51`](https://github.com/yiting-tom/KnowledgeManagementPlatform/tree/b7acd51) 找，或執行 `git show b7acd51:<路徑>`。
