## Why

> 2026-12-30 加註：D288 已實作審核紀錄的儲存、讀取時合併、換新版時的沿用與真實的審核狀態，見 `openspec/changes/review-decisions-overlay`。本提案這些部分已被取代。候選版本、`reviewer` 角色、經 access layer 提交與審核頁仍未實作。

> 2026-12-24 加註：D215 把人工驗證放進新的平台流程。D217 的預設是只做最簡單的核准動作與紀錄，不照本提案做。D217 還待確認。流程見 `docs/artifact/platform-flow.md`。


> **2026-12-09 加註：本提案（D146，仍是提案）與之後已確認的決定衝突，尚未整合，實作前須先由需求方決定**（`design-notes.html` 第 12 節「審核者與發佈流程」）：
> 1. 本提案要 access layer「每次讀取與提交都寫 audit」；D174 已確認 access layer 不再寫 `control.audit`，取用只記在取用紀錄 `access_log`（`record-access-usage`）。
> 2. 本提案讓審核者經 access layer 讀寫；D109（已確認）的理由寫明「審核者查看 record 屬於資料管理端的操作，不經 access layer」，`docs/architecture/` 的容器表也把審核疊加層放在 Pipeline 服務、access layer 對 serving store 唯讀。`review.submit` 是寫入，會讓 access layer 第一次有寫入資料管理端儲存的權限。
> 3. 本提案與 `define-artifact-formats`（D165 已確認：一次發佈帶齊同一快照的全部 artifact）都改寫 `artifact.publish`：本提案拆成候選與定稿，該提案改成一次發佈多種格式並比對快照；兩者如何合併沒有設計（候選是一個 artifact 還是一次發佈的全部 artifact、候選版本的容器與清除、定稿時的快照比對）。（2026-12-10，D178：artifact 改為若干成品部件的組合（已確認）；候選以**整個 artifact**（全部部件）為單位，不能只候選其中一個部件，因為一個版本的全部部件同一快照、一起換版，grant（含審核用的 grant）也只到 artifact。同一 project 的多個 artifact 是否一起候選，跟隨 D178 的待確認點 Q5。）
> 4. 審核者是誰：本提案是調取 project 的 `reviewer` 角色；design-notes 2.1 的資料管理 project 角色是「管理員、指定簽核人員」，另有文件用「負責人」「資料管理者」，對應未定（2.1 的名詞對照）。


平台的契約早就定了審核疊加層（A1 第 4 節、D41–D45）與「下游一律讀 reviewed view」，但目前沒有實作：發佈時每個項目的審核狀態寫死為 `auto-passed`，warning 不會擋下任何內容，驗收測試 5（人工修正在重跑與改版後仍然有效）無法執行。Extract 與 Densify 現在有多個由 model 產出、只能靠 warning 提醒的結果（標記、原子事實、表格辨識），沒有地方讓人確認或改正。

原型 KE 有人工校驗，但它是單機、單一使用者：誰都可以改，沒有身分、權限與紀錄。本平台已有 project、成員、grant、access layer 與 audit，審核可以直接建在這些之上：審核者以調取 project 成員的身分，經 access layer 讀到待定稿的內容並提交審核；審核結果在發佈前套用。

## What Changes

- 新增審核紀錄的儲存（每個資料管理 project 一張 append-only 的表）與 reviewed view：`record ⊕ overlay`，每筆 record 帶審核狀態 `human-reviewed`、`auto-passed` 或 `flagged`。
- 審核動作 `approve`、`reject`、`correct`：`correct` 的值以該 type 的 schema 驗證；`reject` 的 record 不進入下游。
- 重跑後，指紋相同的 record 自動沿用審核紀錄；指紋改變的列為待重新確認，舊的已審核內容在確認前維持有效（A1 3.4）。
- **候選版本**：發佈分成兩步。先產生一個不可變的候選版本，`current` 指標不動；候選版本只對有審核 grant 的調取 project 可見。定稿時套用審核結果、檢查審核政策，才移動 `current`。
- 調取 project 的成員新增角色 `reviewer`。審核者經 access layer 列出候選版本的項目、沿 lineage 看到來源位置、提交審核；每次讀取與提交都寫 audit。
- 資料管理 project 新增設定 `review_policy`：`none`（預設）或 `all`。`all` 時定稿的 artifact 只含 `human-reviewed` 的項目（D44）。
- Envelope 的 `review` 欄位改為真實的狀態。
- 最小的審核頁：列出候選版本的項目與來源頁面影像，可核准、退回、修正。
- **BREAKING**（行為）：有 warning 的 record 在 reviewed view 中是 `flagged`，預設不進入定稿的 artifact（D43）。實際生效前先量測 `flagged` 的比例（見 design 的 Open Questions）。

## Capabilities

### New Capabilities
- `review-overlay`: 審核紀錄、reviewed view、審核狀態、重跑後的沿用、審核者角色與經 access layer 的審核操作、審核政策。

### Modified Capabilities
- `platform-slice`: 發佈分為候選與定稿；定稿套用 reviewed view；envelope 的 `review` 反映實際狀態。

## Impact

- `packages/kmp-platform`：`storage.py`（審核表、reviewed view）、`control.py`（成員角色、審核 grant、候選版本）、`artifact.py`（候選與定稿）、`access.py`（審核操作）、`pipeline.py`（下游讀 reviewed view、指紋含審核結果）、`driver.py`（`correct`）、`show`（審核頁）。
- `packages/kmp-sdk`：`access.py` 的審核操作型別。
- `spec/A1-contract-and-interfaces.md`：第 4 節補審核者與套用點，第 6 節補候選版本，第 7 節補審核操作；`design-notes.html` 記 D146。
- 驗收測試 5 由預期失敗變為通過；其餘測試的行為在 `review_policy: none` 且未啟用 `flagged` 排除時不變。
- 不在範圍內：`adjudicate` 動作（兩個來源不一致時擇一）、plugin 的更新提議（A1 5.3 的 `proposals`）、多人會簽與審核指派、Cluster 主題清單的核准；依 classification 強制審核（D45）不再適用（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）。
