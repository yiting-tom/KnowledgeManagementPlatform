## Context

> **2026-12-09 加註：本提案（D146，仍是提案）與之後已確認的決定衝突，尚未整合，實作前須先由需求方決定**（`design-notes.html` 第 12 節「審核者與發佈流程」）：
> 1. 本提案要 access layer「每次讀取與提交都寫 audit」；D174 已確認 access layer 不再寫 `control.audit`，取用只記在取用紀錄 `access_log`（`record-access-usage`）。
> 2. 本提案讓審核者經 access layer 讀寫；D109（已確認）的理由寫明「審核者查看 record 屬於資料管理端的操作，不經 access layer」，`docs/architecture/` 的容器表也把審核疊加層放在 Pipeline 服務、access layer 對 serving store 唯讀。`review.submit` 是寫入，會讓 access layer 第一次有寫入資料管理端儲存的權限。
> 3. 本提案與 `define-artifact-formats`（D165 已確認：一次發佈帶齊同一快照的全部 artifact）都改寫 `artifact.publish`：本提案拆成候選與定稿，該提案改成一次發佈多種格式並比對快照；兩者如何合併沒有設計（候選是一個 artifact 還是一次發佈的全部 artifact、候選版本的容器與清除、定稿時的快照比對）。（2026-12-10，D178：artifact 改為若干成品部件的組合（已確認）；候選以**整個 artifact**（全部部件）為單位，不能只候選其中一個部件，因為一個版本的全部部件同一快照、一起換版，grant（含審核用的 grant）也只到 artifact。同一 project 的多個 artifact 是否一起候選，跟隨 D178 的待確認點 Q5。）
> 4. 審核者是誰：本提案是調取 project 的 `reviewer` 角色；design-notes 2.1 的資料管理 project 角色是「管理員、指定簽核人員」，另有文件用「負責人」「資料管理者」，對應未定（2.1 的名詞對照）。


已確認的決定：審核結果放在獨立的疊加層，下游讀 reviewed view（D41）；審核強度由資料管理 project 依階段設定（D42）；三態 `human-reviewed` / `auto-passed` / `flagged`，預設排除 `flagged`（D43）；政策為 `all` 時只有 `human-reviewed` 對外（D44）；artifact 是發佈邊界，未審完的中間層不外露（D52）；版本不可變、`current` 指標經明確的動作移動（D78）；每個請求綁定單一調取 project（D59）；access layer 是唯一的讀取路徑與 PEP（D57）。

目前的實作：`artifact.publish` 直接讀 Compose 的現行輸出，`review` 寫死；`control.members` 沒有角色；驗收框架的介面有 `correct(data_project, target_id, value, reviewer)`，尚未實作。

需求方的方向（2026-12-07）：審核做成調取 project 層級的角色，套用點放在發佈前。

## Goals / Non-Goals

**Goals:**
- 人可以確認、退回、修正 pipeline 的產出，結果在發佈前生效，重跑不會把它蓋掉。
- 審核者是誰、看了什麼、改了什麼，都有紀錄；審核者只看得到被授權的內容。
- 不新增一套權限機制：沿用 project、成員、grant、access layer、audit。
- 驗收測試 5 通過。

**Non-Goals:**
- 不做 `adjudicate`、plugin 的更新提議、會簽、指派、通知。
- 不做完整的審核介面；只有能完成一輪審核的最小頁面。
- 不改 agent 的介面。

## Decisions

寫入 `design-notes.html` 的 D146。

### 1. 審核者是調取 project 的角色，經 access layer 讀寫
選項：（a）審核者是資料管理 project 的成員，直接讀內部的 record ／（b）審核者是調取 project 的成員，角色為 `reviewer`，經 access layer 讀候選版本、提交審核。採（b），依需求方的方向。

理由（2026-12-09 加註：「audit 也在那裡」已因 D174 不成立，且與 D109 衝突，見開頭的註記）：access layer 已經是唯一依呼叫者判定權限的地方，audit 也在那裡；（a）等於開第二條讀取路徑，還要為它重做權限與紀錄。審核通常由內容的負責單位以外的人做（領域專家、品保），他們本來就不該是資料管理 project 的成員；用調取 project 表達「這一組人，為了審核這個用途，可以看這份內容」，與 D59 的 need-to-know 一致。資料的擁有團隊要自己審時，為自己建一個審核用的調取 project 即可。

`control.members` 加 `role`（`member` / `reviewer`）。提交審核需要 `reviewer`；一般成員即使有 grant 也不能提交。

### 2. 候選版本：審核的對象是「準備發佈的那一版」
D52 規定未發佈的中間層不外露，而審核者必須在發佈前看到內容。作法是把發佈拆成兩步，沿用 D78：

1. **候選**：產生一個不可變的 artifact version，與正式版本相同的形狀（D178 之後含該 artifact 的全部成品部件，各部件一個位置），但 `current` 不動、狀態為 `candidate`。
2. **定稿**：套用審核結果，檢查審核政策，產生最終的 version 並移動 `current`。

候選版本只能經審核 grant 讀取：`control.grants` 加 `purpose`（`use` / `review`）。一般的 grant 永遠讀不到候選版本，審核 grant 也不能用來做一般的查詢。這樣審核者看到的就是將要對外的內容與格式，而不是內部的 record；D52 的邊界仍在，只是多了一種受控的對象。

驗收框架既有的 `publish(data_project, artifact)` 維持一步完成（候選後立即定稿），所以現有測試的行為不變；兩步的介面另外提供。

### 3. 審核紀錄的對象是項目背後的單元
審核者看到的是候選版本的項目（chunk；D178 之後為候選版本任何部件的項目，檢索索引的段落、表格的列、檔案、關係圖的節點與邊），但紀錄的 `target_id` 是它依據的 Densify 單元（由隨版本發佈的 lineage 得到，D109）加上該單元的指紋，符合 A1 第 4 節。

理由：chunk 可由上游完整重建（D46），改 chunk 會在下一次 Compose 被蓋掉；改單元，修正會經 Compose 流到所有格式的輸出。一個項目對應多個單元時（之後的 Synthesize），審核介面列出各個單元分別處理。

### 4. Reviewed view 與狀態
`reviewed view = record ⊕ 該 record 最新的一筆審核紀錄`：

| 情況 | 在 reviewed view 中 |
|---|---|
| `approve` | 原 payload，`human-reviewed` |
| `correct` | payload 換成 `value`（先以該 type 的 schema 驗證），`human-reviewed` |
| `reject` | 不出現 |
| 沒有審核紀錄，該 record 有 warning | 原 payload，`flagged` |
| 其他 | 原 payload，`auto-passed` |

狀態放在 view 的 record 最上層的 `review`，不計入指紋（D111）。Synthesize 與 Compose 改讀 reviewed view；它們的輸入指紋包含審核後的內容，所以修正會觸發下游重算。項目的狀態取它依據的單元中最低者（`flagged` < `auto-passed` < `human-reviewed`）。

### 5. 重跑後的沿用
重跑後依指紋對回（A1 第 4 節第 3 點）：新 record 的指紋與審核紀錄相同且只有一筆候選時，自動沿用到新的 id。指紋改變時（上游內容變了），審核紀錄列為待重新確認；在確認前，被修正過的舊內容維持有效（A1 3.4），不會無聲地換回 model 的新輸出。來源改版（`supersedes`）時，沒有變動的頁產生相同指紋的單元，修正因此留著，這就是測試 5 驗的事。

### 6. 套用點與政策
定稿時：Compose 以 reviewed view 重算 → 檢查政策 → 寫入 serving store → 移動 `current`。`review_policy` 是資料管理 project 的設定：

- `none`（預設）：`human-reviewed` 與 `auto-passed` 都發佈。
- `all`：只發佈 `human-reviewed`；其餘留在候選，定稿的結果回報各狀態的筆數。

D42 是「依階段」設定政策；目前可審的只有 Densify 單元一層，所以先是 project 層級的一個值，欄位設計成之後可以依階段展開。

### 7. 審核操作
Access layer 新增三個操作，都要求呼叫者是有審核 grant 的調取 project 的 `reviewer`，都寫 audit（2026-12-09 加註：D174 後應為取用紀錄；`review.submit` 是寫入，與 access layer 唯讀衝突，見開頭的註記）：

- `review.list(artifact, *, status)`：候選版本的項目，可依狀態篩選（先看 `flagged`）。
- `trace`（既有）：項目的上游與來源位置，供審核頁顯示來源頁面。
- `review.submit(item_id, unit_id, action, value, reason)`：寫入一筆審核紀錄。

驗收框架的 `correct(data_project, target_id, value, reviewer)` 以同一個寫入路徑實作。

### 8. 最小的審核頁
在既有的檢視頁旁加一頁：左邊是候選版本的項目清單（`flagged` 在前），右邊是項目的文字、來源頁面影像與位置、三個動作。只呼叫第 7 點的操作，不另開讀取路徑。

## Risks / Trade-offs

- [`flagged` 預設排除會讓現有內容大量消失] → 目前許多 warning 是提醒性質（OCR 信心值低、未涵蓋）。這一項先不啟用：實作狀態的計算並量測比例，由需求方決定哪些 warning 代碼算 `flagged` 之後再開。見 Open Questions。
- [候選版本佔用一份 serving store] → 定稿後刪除候選版本全部部件的位置（D178 之後一個版本可能有多個 collection、schema 或前綴）；同一個 artifact 同時只保留一個候選。
- [審核紀錄以指紋對回，model 的輸出不穩定時對不回] → gateway 有快取，輸入沒變時輸出相同；對不回的列為待確認，不會遺失。
- [調取 project 的審核者看不到沒有進入候選的內容（例如被 Extract 排除的）] → 這些已經以 `info` 記錄，屬於資料管理 project 自己的檢視；審核者審的是將要對外的內容。
- [`correct` 可以寫入任何內容] → 以 schema 驗證、記錄審核者與理由、原 record 不被改動，可以回復。

## Migration Plan

1. 加表與欄位（`reviews`、`members.role`、`grants.purpose`、version 的狀態），既有資料預設為 `member`、`use`、已定稿。
2. 下游改讀 reviewed view；沒有審核紀錄時與現況相同。
3. 發佈拆成兩步，既有的一步介面保留。
4. `flagged` 的排除以設定關閉，量測後再決定。

## Open Questions

- 哪些 warning 代碼應該讓 record 成為 `flagged`？需要需求方依量測結果決定。
- 審核者可否修正 Extract 的 node（例如表格的一格），而不只是 Densify 單元？修正 node 會讓下游重算，影響範圍較大；這次只開放單元。
- 資料的擁有團隊是否也需要不經調取 project 的審核入口？目前的設計要求他們建一個審核用的調取 project。
