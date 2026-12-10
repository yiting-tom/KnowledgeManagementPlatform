## Why

`define-artifact-formats` 定了四種 artifact 格式的容器與必備欄位，但 agent 還取用不到其中三種：access layer 只有檢索一種查詢（`{text, top_k}`），Discover 只有簽名，第 7 節 Phase 1 的 MCP tool 定義還沒寫（該 change 的 design 1 與 Open Questions）。

> 2026-12-09 範圍變更（D173）：需求方決定 agent 部分由另一個團隊開發（原話：「還有Agent部分有另一個團隊開發了 所以我們不用管那部分」）。本 change 中以「agent 邊界代理、agent template 是本平台元件」為前提的內容（工具定義的交付、`ctx.knowledge`、已讀集合）改為待需求方確認，見下方標註與 `design-notes.html` 第 12 節。下文的「agent」指任何經 access layer 取用的消費端。另依 D174，取用的紀錄改記在取用紀錄容器（`record-access-usage`），access layer 不再另寫 audit。

需求方的依據：四種格式「是的 我是從agent調用資料的方式定義出這4種資料格式的」（D162），每種格式對應 agent 的一種取用方式；消費端「一律經過存取層」（D163）；只開固定的查詢操作（D166，原話：「好 下一步」）。內容由 data owner 自訂（D164），agent 事先不知道表、目錄、節點的形狀，要先查得到形狀才下得了查詢。

## What Changes

- 沿用 A1 7.3 的 `query(artifacts, request, *, review)`，不加新簽名；`request.op` 區分操作，沒寫時為既有的檢索。新增的 `op`：
  - `describe`（四種格式皆有）：該 artifact 裡有什麼——RDB 的表與欄、檔案系統的檔案數、graph 的節點與邊的種類、檢索索引的筆數與自訂鍵。只由呼叫者看得到的資料算出。
  - RDB：`select`（表、欄、條件、分組、聚合、排序、筆數；D166 的結構化查詢）。
  - 檔案系統：`list`（一層目錄）、`read`（讀一個檔）。
  - Graph：`match`（依種類與屬性找節點）、`traverse`（由節點沿邊走，深度上限 5）。
- 回傳一律是 `{status, items: [envelope…]}`，與現在的檢索相同；每筆 envelope 帶 A1 7.1 的欄位（`item_id`、`artifact` 與版本、`classification`、`review`、`state`、`locators`；`classification` 暫定保留為資料負責人自填的標籤，平台不解讀（D177 解讀，待確認；另一選項是整個移除）。實作現況：程式仍計算，待後續移除或改為純標籤）。聚合的一組、目錄、`describe` 的結果不是單一 record，稱為**合成項目**：同一個 envelope 形狀，另帶 `based_on`（參與的 `item_id`）；`classification` 為 `null`（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）。
- `discover(filter)` 實作為 catalog 查詢：回傳呼叫者看得到的 artifact 的名稱、格式、持有的 project、有沒有 grant；不含內容的形狀（形狀要 grant，走 `describe`）。
- 每個操作的把關順序固定：成員與 grant → 解析版本（跟隨或鎖定）→ 排除已撤回與審核狀態不符的資料 → 呼叫者的條件 → 聚合 → 寫取用紀錄（原為 audit；D174，見 `record-access-usage`）。聚合一律在過濾之後。
- 工具定義：九個工具（`knowledge.discover`、`describe`、`search`、`select`、`list`、`read`、`match`、`traverse`、`trace`），依 MCP 規格（2026-07-28 版）的 Tool 形狀寫成資料，隨 `kmp-sdk` 交付；每個工具對應一個 access 操作。本 change 不實作 MCP 傳輸。**待需求方確認（D171、D173）**：agent 改由另一個團隊開發後，工具定義是否仍由本平台交付，或只提供 access layer 的操作、工具定義由對方做。
- 結果大小、分頁、時限：每頁最多 100 筆、以不透明的 `cursor` 翻頁且鎖住第一頁解析到的版本；單一回應 1 MB；單次查詢 10 秒。

## Capabilities

### New Capabilities
- `artifact-access`: 四種格式的取用操作與 `describe`、`discover`、合成項目、把關順序、工具定義、大小分頁與時限。

### Modified Capabilities
（無：`platform-slice` 的「access layer 是唯一的讀取路徑」不變，本 change 是在它之下加操作。）

## Impact

- `packages/kmp-platform`：`access.py`（各 `op`、`discover`、把關順序、分頁、時限）、`agent_runtime.py`（`ctx.knowledge.discover`；合成項目進已讀集合；**待確認**：agent runtime 已劃出本平台範圍，D173，這部分是否還做待需求方決定）。
- `packages/kmp-sdk`：`access.py` 加 `TOOLS`（九個工具定義）與 `to_call(name, arguments)`（待確認，D171、D173）；`CatalogEntry` 補欄位。
- `spec/A1-contract-and-interfaces.md`：7.1 加選填的 `based_on`；7.3 第 2 點列各格式的 `request`、`discover` 的形狀；8.2 的進入邊界加 `discover`（第 8 節已隨 D173 劃出本平台範圍，此項待確認）；7.3 第 6 點「寫入 audit」改為寫取用紀錄（D174）。實作時另行修改，本 change 不動。
- `design-notes.html`：D168–D172；D173、D174 的影響已加註。
- 相依：`define-artifact-formats` 的容器、必備欄位與 `formats.visible_rows`、`visible_files`、`traverse`（該 change 的 tasks 1、3、4、5）必須先完成；審核狀態的過濾以 `review-before-publish` 為準，在它實作之前所有資料都是 `auto-passed`；撤回以測試內寫入 `tombstoned` 的 rev 模擬（`withdraw` 屬 M3）。
- 不在範圍內：檢索的排序品質、rerank（需求方規定檢索暫不做）；MCP 的傳輸與授權（binding 細節，A1 不在範圍）；`request_grant`、`report`；rate limit 與 quota（第 7.2 節第 33 項）；二進位檔的內容。
