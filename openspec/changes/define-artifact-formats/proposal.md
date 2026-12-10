## Why

需求方於 2026-12-09 定了 Compose 之後 artifact 的格式與落點：「compose後的artifact會有哪幾種格式？我想像的是三種：RDB, file system, graph」，經討論加上檢索索引（向量加關鍵字）；「我們會做到MinIO, Postgres, Milvus這三個服務上 所以要定義這四種資料的資料管理系統」（D162）。四種格式的由來是 agent 取用資料的方式：「是的 我是從agent調用資料的方式定義出這4種資料格式的」——相似度與關鍵字檢索、下條件查詢、逐層瀏覽閱讀、沿關係遍歷，與第 5 節「格式 = access pattern」一致。

同日的另外兩個決定：消費端「一律經過存取層」（D163）；內容由 data owner 自己的 Compose 決定，平台準備好讓它能存：「data owner會定義自己的pipeline 裡面的compose會轉成graph 所以我們要準備好讓他們可以存」，並確認四種格式都是如此（D164）。

目前只有一種格式：`core.compose.chunks` 的切塊集，由 `artifact.publish` 載入每個版本一個 Milvus collection。第 5 節對所有格式的要求（可追溯、可重建、帶 acl 與審核狀態、有版本、可撤回、單向）只在這一種上部分做到；control plane 沒有記 A1 第 6 節的 `snapshot`、`composer`、`cfg`（`docs/data-model/data-model.md` 第 13 節第 10 點）；撤回還沒有實作。

## What Changes

- 四種格式，各有一個平台定義的**容器**，對應一個服務，不引入第四個服務：檢索索引 → Milvus；RDB → PostgreSQL；檔案系統 → MinIO；graph → PostgreSQL（一般的表加遞迴查詢，不裝擴充套件）。
- 四種格式同一個形狀：data owner 的 Compose plugin（行程內或服務型）照現有契約回傳該容器的 record type，平台驗證、提交，發佈時寫進容器。Plugin 不連任何儲存。平台定義容器與必備欄位，不定義內容。
  - 檢索索引：`core/chunk@0`（`text` 必填，其餘鍵自訂；既有的 `core.compose.chunks` 不變，作為內建預設）。
  - RDB：`core/row@0`（`table`、`values`），表與欄位由 record 推得，平台驗證名稱與型別。
  - 檔案系統：`core/file@0`（`path`、`media_type`、`text` 或 `asset`）。
  - Graph：`core/graph.node@0`（`key`、`kind`、`props`）與 `core/graph.edge@0`（`from`、`to`、`kind`、`props`）。
- 每一筆資料都帶必備欄位：`rid`（產生它的 record）、發佈時的 classification（暫定保留為資料負責人自填的標籤，平台不解讀（D177 解讀，待確認；另一選項是整個移除）。實作現況：程式仍計算，待後續移除或改為純標籤）、審核狀態、state、lineage 與 `lineage_ids`（沿 support 追到的全部上游 id）。
- 撤回在 access layer 查詢時套用（原本的 classification 上調已移除（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）），及於所有版本含已鎖定者；安全性撤回另從每個版本的儲存位置實際刪除。
- 一個 artifact 仍是一種格式。新增 artifact 的宣告（名稱、格式、composer）。一次發佈把同一個 project 的全部 artifact 從同一個知識快照一起發佈（D165，需求方 2026-12-09 確認，原話：「好 下一步」）；有待處理的單位時拒絕發佈，寫完後重算快照比對。
- 取用操作由平台定、只開固定操作，消費端不送任意查詢（D166，需求方 2026-12-09 確認，原話：「好 下一步」）：RDB 結構化查詢、檔案系統列目錄與讀檔、graph 查找與有深度上限的遍歷。本 change 只定義容器端讓這件事可行所需的欄位與條件，不實作 access layer 的新操作。
- Control plane：`control.artifacts` 加 `format`、`composer`；`control.artifact_versions` 的 `collection` 改名 `location`，加 `snapshot`、`composer`、`cfg`、`purged_at`；每個資料管理 project 加 `snapshots` 表。
- 舊版清除：`artifact.purge(name, version)`，拒絕清除 `current`。

## Capabilities

### New Capabilities
- `artifact-formats`: 四種格式的容器、record type 與驗證、命名與隔離、必備欄位、一起發佈與快照一致性、撤回的套用條件、舊版清除。

### Modified Capabilities
（無：`platform-slice` 的「access layer 是唯一的讀取路徑」「儲存依 project 分開」不變。）

## Impact

- `packages/kmp-platform`：`artifact.py`（宣告、快照、發佈、清除、安全性刪除）、`control.py`（欄位）、`storage.py`（`snapshots` 表），新增 `formats.py`（四種容器的寫入與驗證）。`access.py` 只改既有的檢索：讀 `location`、套用撤回過濾。
- `packages/kmp-sdk/src/kmp/types.py`：五個容器 type 的 schema（`core/chunk@0` 原本沒有 schema）。
- 沒有新的內建 plugin；驗收用 `tests/plugins/` 下的小 plugin 產生 RDB、檔案系統、graph 的內容。
- `spec/A1-contract-and-interfaces.md` 第 2、6 節；`docs/data-model/data-model.md`；`design-notes.html`：D162–D167。
- 相依：`withdraw` 寫入 `tombstoned` 屬 M3；`review-before-publish` 會在 `artifact_versions` 加狀態，欄位不衝突。
- 不在範圍內：access layer 的 RDB、檔案系統、graph 查詢操作與 Discover 的實作（D166 已確認，另立 change）；保留期限的自動清除與鎖定者通知；handling rules（D101；D177 之後不再有依等級的處理規則）。
