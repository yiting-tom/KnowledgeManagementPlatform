## 1. 疊加層與 reviewed view

- [ ] 1.1 `storage`：每個資料管理 project 的 `reviews` 表（只能新增）；寫入與讀取
- [ ] 1.2 `storage.reviewed(key, stage)`：record ⊕ 最新的審核紀錄，帶 `review` 狀態；`correct` 的值以 schema 驗證
- [ ] 1.3 Synthesize、Compose 的輸入改讀 reviewed view；輸入指紋含審核後的內容
- [ ] 1.4 重跑後依指紋沿用；指紋改變的列為待重新確認，已審核的內容維持有效
- [ ] 1.5 單元測試：三種動作、沿用、待確認、不合格的修正值

## 2. 發佈

- [ ] 2.1 `artifact`：候選版本（`current` 不動）與定稿（套用 reviewed view 與政策、移動 `current`、刪除候選）；既有的 `publish` 為兩步合一
- [ ] 2.2 Envelope 的 `review` 取自 reviewed view；查詢的 `review="human-reviewed"` 篩選生效
- [ ] 2.3 `review_policy`（`none` / `all`）；定稿回報各狀態的筆數
- [ ] 2.4 `flagged` 的排除以設定控制，預設關閉；列出 `sample-02`、`sample-03` 各 warning 代碼造成的 `flagged` 筆數，交需求方決定

## 3. 審核者與 access layer

- [ ] 3.1 `control`：`members.role`、`grants.purpose`，既有資料的預設值
- [ ] 3.2 `access`：`review.list`、`review.submit`；權限檢查（角色、審核 grant）；不洩漏候選版本的存在；audit
- [ ] 3.3 `driver.correct` 走同一個寫入路徑；驗收測試 5 通過
- [ ] 3.4 測試：一般成員不能提交、一般 grant 讀不到候選、審核 grant 不能做一般查詢

## 4. 審核頁

- [ ] 4.1 最小的審核頁：候選版本的項目清單（`flagged` 在前）、文字、來源頁面影像與位置、核准／退回／修正

## 5. 契約、驗證與文件

- [ ] 5.1 A1 第 4、6、7 節補上審核者、候選版本、審核操作；`kmp.access` 的型別
- [ ] 5.2 假系統的完整測試通過；沒有審核紀錄時，既有測試的結果與改動前相同
- [ ] 5.3 實際系統：測試 5 通過；沒有審核紀錄時，定稿的 artifact 內容與改動前逐筆相同（直接比對，不跑端到端問答）
- [ ] 5.4 更新 `README.md`、`docs/architecture/README.md`、`design-notes.html`（D146 的狀態）
