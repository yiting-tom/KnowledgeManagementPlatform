## Why

> 2026-12-24 加註：本提案的任務清單沒有隨實作更新。平台核心路徑已有部件組合的最小版本。實作現況以 `docs/artifact/artifact-management.md` 第 6 節為準。


需求方於 2026-12-09 定了 Compose 之後 artifact 的格式與落點：「compose後的artifact會有哪幾種格式？我想像的是三種：RDB, file system, graph」，經討論加上檢索索引（向量加關鍵字）；「我們會做到MinIO, Postgres, Milvus這三個服務上 所以要定義這四種資料的資料管理系統」（D162）。四種格式的由來是 agent 取用資料的方式：「是的 我是從agent調用資料的方式定義出這4種資料格式的」——相似度與關鍵字檢索、下條件查詢、逐層瀏覽閱讀、沿關係遍歷，與第 5 節「格式 = access pattern」一致。

同日的另外兩個決定：消費端「一律經過存取層」（D163）；內容由 data owner 自己的 Compose 決定，平台準備好讓它能存：「data owner會定義自己的pipeline 裡面的compose會轉成graph 所以我們要準備好讓他們可以存」，並確認四種格式都是如此（D164）。

> **2026-12-10 範圍變更（D178）**：需求方改變了 artifact 的模型，原話：「那跟我想像的不一樣 我原本想把這4個當成artifact meta types 所有artifacts都是這四種的組合 例如graphrag 就會有graph+table+embedding index」。四種格式改為**成品部件**（契約與程式寫 `part`）的基本型別，一個 artifact 由若干部件組成。本提案依此改寫。狀態分三種：
> - **已確認、未實作**：方向本身，以及 D178 第 (1)–(4) 點——同一型別可有多個部件、各有名稱；grant 只到 artifact；部件之間可以互相引用，發佈時由平台檢查、不合格整次不上架；不做成品樣板，資料負責人直接宣告部件清單。
> - **提案，待需求方確認**：依 D178 的待確認點 Q5–Q19（`docs/archive/composite-artifact-impact.md` 第 5 節、`design-notes.html` 第 12 節）寫出的細節，在下文以「（Qn）」標出。
> - 其餘內容的既有狀態（D162–D166 已確認、D167 提案）不變。

目前只有一種格式：`core.compose.chunks` 的切塊集，由 `artifact.publish` 載入每個版本一個 Milvus collection。第 5 節對所有格式的要求（可追溯、可重建、帶 acl 與審核狀態、有版本、可撤回、單向）只在這一種上部分做到；control plane 沒有記 A1 第 6 節的 `snapshot`、`composer`、`cfg`（`docs/data-model/data-model.md` 第 13 節第 10 點）；撤回還沒有實作。

## What Changes

- 四種**部件型別**（`retrieval` 檢索索引、`rdb` 表格、`files` 檔案目錄、`graph` 關係圖），各有一個平台定義的**容器**，對應一個服務，不引入第四個服務：檢索索引 → Milvus；表格 → PostgreSQL；檔案目錄 → MinIO；關係圖 → PostgreSQL（一般的表加遞迴查詢，不裝擴充套件）。（D162 已確認；「格式」改為部件型別依 D178，已確認。）
- 四種型別同一個形狀：data owner 的 Compose plugin（行程內或服務型）照現有契約回傳該型別的 record type，平台驗證、提交，發佈時寫進部件的容器。Plugin 不連任何儲存。平台定義容器與必備欄位，不定義內容。
  - 檢索索引：`core/chunk@0`（`text` 必填，選填 `key`，其餘鍵自訂；既有的 `core.compose.chunks` 不變，作為內建預設）。
  - 表格：`core/row@0`（`table`、`values`、選填 `key`），表與欄位由 record 推得，平台驗證名稱與型別。
  - 檔案系統：`core/file@0`（`path`、`media_type`、`text` 或 `asset`）。
  - 關係圖：`core/graph.node@0`（`key`、`kind`、`props`）與 `core/graph.edge@0`（`from`、`to`、`kind`、`props`）。
  - 平台保留鍵（提案，Q6、Q8）：payload 最上層的 `part`（對到宣告了同一標籤的部件）與 `refs`（`[{part, key}…]`，部件間引用；邊不帶）；`core/chunk@0`、`core/row@0` 的 `key` 是被引用時的鍵。
- 每一筆資料都帶必備欄位：`rid`（產生它的 record）、發佈時的 classification（暫定保留為資料負責人自填的標籤，平台不解讀（D177 解讀，待確認；另一選項是整個移除）。實作現況：程式仍計算，待後續移除或改為純標籤）、審核狀態、state、lineage 與 `lineage_ids`（沿 support 追到的全部上游 id）。
- 撤回在 access layer 查詢時套用（原本的 classification 上調已移除（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）），及於所有版本含已鎖定者；安全性撤回另從每個版本的儲存位置實際刪除。
- **Artifact 是成品部件的組合**（D178，已確認、未實作）：一個 artifact 由若干部件組成，每個部件屬四種型別之一，同一型別可有多個部件、各有名稱；不做成品樣板。新增 artifact 的宣告：名稱加部件清單，每個部件有名稱、型別、composer 與選填的 `label`（提案：宣告的形狀與「紀錄怎麼對到部件」Q6、部件名規則 Q17、部件可來自不同 composer Q15、同一筆紀錄可進多個部件或 artifact Q7、部件清單可在版本之間改變 Q13、空部件可發佈 Q16）。`<project>/chunks` 視為已宣告、只有一個檢索索引部件 `chunks` 的 artifact（提案，Q18）。
- **版本與快照**：一個版本包含 artifact 的全部部件，全部取同一個快照、一起換版；有待處理的單位時拒絕發佈，寫完後重算快照比對（D165 的機制，需求方 2026-12-09 確認，原話：「好 下一步」，沿用到部件）。同一 project 的全部 artifact 是否仍一次發佈、同一快照：提案保留（Q5，待確認）。
- **部件間引用與發佈時檢查**（D178 第 (3) 點，已確認、未實作）：部件之間可以互相引用；發佈時平台在寫入前檢查每個引用的目標存在，任一個不存在時整次發佈不上架並列出違反者。表示法（`refs`、各型別的鍵，Q8）、不得跨 artifact 引用（Q10）、被引用者撤回後取用時拿掉該引用（Q9）為提案。
- **Grant 只到 artifact**（D178 第 (2) 點，已確認）：grant 涵蓋全部部件；要給不同對象不同範圍就拆成不同 artifact。
- 取用操作由平台定、只開固定操作，消費端不送任意查詢（D166，需求方 2026-12-09 確認，原話：「好 下一步」）：RDB 結構化查詢、檔案系統列目錄與讀檔、graph 查找與有深度上限的遍歷。本 change 只定義容器端讓這件事可行所需的欄位與條件，不實作 access layer 的新操作。
- 儲存與命名（提案，Q17）：每個部件版本一個位置，`<h>` 為 `sha1(<artifact 名稱>@<版本>/<部件名>)` 前 10 碼。
- Control plane（提案，取代原本「`artifacts` 加 `format`、`composer`」的做法）：`control.artifacts` 不變；新表 `control.artifact_parts`（現行的部件宣告）；`control.artifact_versions` 加 `snapshot`、`purged_at`，`collection`、`embed_model` 移到新表 `control.artifact_part_versions`（每個版本實際有哪些部件，逐部件記型別、`location`、composer、`cfg`、`embed_model`）；每個資料管理 project 加 `snapshots` 表。
- 舊版清除：`artifact.purge(name, version)` 刪除該版本全部部件的位置，拒絕清除 `current`。

## Capabilities

### New Capabilities
- `artifact-formats`: 四種部件型別的容器、record type 與驗證、artifact 的部件宣告、部件間引用與發佈時檢查、命名與隔離、必備欄位、一起發佈與快照一致性、撤回的套用條件、舊版清除。（能力名稱沿用；內容依 D178 改為部件。）

### Modified Capabilities
（無：`platform-slice` 的「access layer 是唯一的讀取路徑」「儲存依 project 分開」不變。）

## Impact

- `packages/kmp-platform`：`artifact.py`（部件宣告、快照、逐部件發佈與引用檢查、清除、安全性刪除；`resolve`、`versions` 回部件清單與各自的位置）、`control.py`（`artifact_parts`、`artifact_part_versions` 兩張新表與 `artifact_versions` 的欄位）、`storage.py`（`snapshots` 表），新增 `formats.py`（四種容器的寫入與驗證）。`access.py` 只改既有的檢索：讀部件版本的 `location`、套用撤回過濾。
- `packages/kmp-sdk/src/kmp/types.py`：五個容器 type 的 schema（`core/chunk@0` 原本沒有 schema），含保留鍵 `part`、`refs` 與選填的 `key`（提案）。
- 沒有新的內建 plugin；驗收用 `tests/plugins/` 下的小 plugin 產生表格、檔案目錄、關係圖的內容，並宣告成同一個 artifact 的部件。
- `spec/A1-contract-and-interfaces.md` 第 2、6、7 節（0.13-draft 已依 D178 加註）；`docs/data-model/data-model.md`；`design-notes.html`：D162–D167、D178。
- 相依：`withdraw` 寫入 `tombstoned` 屬 M3；`review-before-publish` 會在 `artifact_versions` 加狀態，欄位不衝突。
- 實作範圍依 D178 的待確認點 Q14（建議先做共通部分加檢索索引型別；若需求方以 GraphRAG 為第一個成品，表格與關係圖一起做），見 tasks 的開頭。
- 不在範圍內：成品樣板（D178 第 (4) 點，已確認不做）；access layer 的 RDB、檔案系統、graph 查詢操作與 Discover 的實作（D166 已確認，另立 change）；保留期限的自動清除與鎖定者通知；handling rules（D101；D177 之後不再有依等級的處理規則）。
