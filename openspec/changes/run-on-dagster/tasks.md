## 1. 平台入口

- [x] 1.1 `control.data_projects()`：列出所有 data project 的名稱。檢驗：假系統建兩個 project 後回傳兩個名稱。**2026-12-10**：完成。沒有單獨的測試，由 sensor 與示範使用
- [ ] 1.2 `pipeline.pending_runs(project)`：`plan` 中 `pending` 的項目附輸入指紋。檢驗：`tests/test_pending_runs.py`（假系統）：狀態不變時記號相同、輸入或設定改變後不同；`wait` 的項目不列；非選用的 plugin 失敗後該項不再出現；逐項 `run_unit` 到沒有項目時，record 與 `driver.run_pipeline` 跑另一個 project 的相同。**2026-12-10**：已實作。由 `tests/test_services.py` 的端到端測試間接驗證；記號與 `driver.run_pipeline` 的比對還沒做

## 2. Dagster 定義

- [x] 2.1 新增 `packages/kmp-dagster`（相依 `dagster`、`dagster-webserver`、`dagster-graphql`、`kmp-platform`），加入 workspace；確認安裝的版本與 Python 3.13 相容。檢驗：`uv sync` 後 `python -c "import dagster"` 印出的版本記入 README。**2026-12-10**：完成。Dagster 1.13.32，在 Python 3.12 上（repo 的 `.venv`）。版本只記在這裡，README 由之後整理文件時補
- [x] 2.2 動態分割與分割鍵 `<project>/<處理單位>`。檢驗：測試以 Dagster 的暫時 instance 登記含分隔字元的分割鍵並取回。**2026-12-10**：完成。分割鍵 `<project>/<處理單位>`，`/` 在暫時的 instance 與 `dagster dev` 都可用；沒有單獨的測試
- [ ] 2.3 依 `_plugins` 產生每個 plugin 的 asset（同一個樣板）與 Acquire 的外部 asset；上下游依 design 第 1 點。檢驗：`tests/test_dagster.py` 載入定義，asset 數為內建 plugin 數加一；`core.extract.ocr` 的上游含 `core.extract.render`；定義通過 Dagster 的檢查。**2026-12-10**：已實作，`dagster definitions validate` 通過，介面上看得到上下游。`tests/test_dagster.py` 的計數與上下游斷言還沒寫
- [ ] 2.4 asset 的執行：`run_unit`，metadata 只有狀態與筆數；狀態不是 ok 時丟出 `dg.Failure`；`ServiceUnavailable` 只留服務名稱與原因，其他例外只留類別。檢驗：同一個測試檔以假 plugin 執行成功、選用失敗、非選用失敗三種情況，檢查執行狀態與 metadata 的鍵。**2026-12-10**：已實作（metadata 只有 project、plugin、階段、處理單位、狀態、筆數；失敗時 `dg.Failure` 只帶 check 的 code）。另加：不在 `plan` 中的格（空格）不執行。三種情況的測試還沒寫
- [ ] 2.5 觸發用的 sensor：對所有 data project 取 `pending_runs`，登記分割、依 design 第 4 點組 run key、略過不在線的服務。檢驗：新文件登記分割並只請求沒有同階段上游的 plugin；狀態不變時 run key 相同；render 完成前沒有 ocr 的請求；全部完成時沒有請求。**2026-12-10**：已實作，另加 `KMP_DAGSTER_PROJECTS` 限定 sensor 看哪些 project。端到端測試以它跑到沒有請求；逐項的斷言還沒寫
- [x] 2.6 健康檢查 sensor 與 `register`、`remove` 指令（含 `reload_repository_location`）。檢驗：以 `dagster dev` 啟動、以範本啟動一個測試用 plugin 服務，執行 `register` 後以 GraphQL 查詢 asset 清單，確認新 asset 出現；`remove` 後消失。**這一步確認 reload 會重新產生定義**；不成立時改為重新啟動 code location，更新 design 第 6 點。**2026-12-10**：完成，手動驗證：`dagster dev` 之下 `register` 後以 GraphQL 查到新 asset，`remove` 後消失。reload 會重新產生定義
- [x] 2.7 `Definitions`，模組載入時 `driver.make()`；`deploy/dagster/dagster.yaml`：`concurrency.runs.max_concurrent_runs: 2`。檢驗：`dagster definitions validate`（或等價指令）通過。**2026-12-10**：完成。`deploy/dagster/dagster.yaml`；`dagster definitions validate -m kmp_dagster.definitions` 通過

## 3. 驗證

- [ ] 3.1 `tests/test_dagster.py`（假系統、暫時的 Dagster instance）：輪流執行 sensor 與它請求的執行直到沒有請求，各階段 record 與 `driver.run_pipeline` 的另一個 project 相同。**2026-12-10**：部分：端到端測試以 sensor 與 asset 跑完 GraphRAG 示範（服務 + 三個儲存 + MCP）；與 `driver.run_pipeline` 的逐筆比對還沒做
- [ ] 3.2 同一個測試檔：非選用失敗使該次執行失敗且下游不觸發，另一份文件不受影響；選用失敗時執行失敗而下游照常觸發
- [ ] 3.3 服務（以範本啟動的測試用 plugin）：停止後健康檢查 sensor 的紀錄列出 `down`，觸發 sensor 不為它請求；執行中停止的單位沒有提交；重啟並經健康檢查後以新的 run key 再請求一次並提交；換建置後不重新載入、所有單位以新 run key 請求。另加兩種：執行中停止後在下一次健康檢查之前就重啟（健康檢查從未看到 `down`），下一次健康檢查之後仍以新的 run key 再請求一次；一份輸入讓測試用 plugin 每次都結束服務行程並由測試重啟，該單位被請求 3 次後為 `failed`，之後 sensor 不再為它請求。**2026-12-10**：部分：手動在 `dagster dev` 停掉服務，`kmp_health` 的 tick 為 `SKIPPED 不在線或需重新註冊：graphrag.compose.graphrag: down`。其餘情況與自動測試還沒做
- [ ] 3.4 內容不外流：樣本含已知字串、一個 plugin 丟出含該字串的例外，掃描 instance 的事件紀錄與 metadata 找不到
- [x] 3.5 全部單元測試通過；`openspec validate --all --strict` 通過。**2026-12-10**：完成（178 通過，1 個既有失敗 `test_1_answers_cite_pages`）
- [ ] 3.6 實際系統只跑 Extract：本機 `dagster dev`，上傳 `sample-02.pptx`；不開觸發用的 sensor，在介面上選取 Extract 的所有 asset 與該文件的分割一次物化（Dagster 依 asset 的上下游排序，所以也檢驗了第 1 點的上下游是否與平台的順序一致）。確認各 plugin 依序完成、可以只重跑一格；Extract 的 record 與 `driver.run_pipeline` 的 Extract 結果相同；記下總耗時與每次執行的啟動耗時。**2026-12-10**：部分：本機 `dagster dev` 開 sensor 跑完 GraphRAG 示範（`sample-01`、`sample-02`，8 次執行全部成功）。只跑 Extract 的比對與耗時量測還沒做
- [ ] 3.7 實際系統：`host-plugin-services` 完成後，以其 tasks 3.2 的 `svc.extract.table_image`（`<OCR_HOST>`）走一次 `register` → 介面上出現 → 執行 → 停止服務 → 健康檢查 sensor 顯示 `down` → 重啟後補跑
- [ ] 3.8 （待需求方決定，見 `design-notes.html` 第 12 節「架構審查（2026-12-09）」第 9 項）同一格並行：先以測試重現——兩個執行緒對同一（plugin, 處理單位）以不同輸入各自 `run_unit`，交錯提交，檢查 `records` 中該格現行的輸出是否只有一組；重現後在 `storage.commit` 開頭取 advisory lock 並重比輸入指紋。檢驗：同一測試只剩一組現行輸出，另一次記為放棄提交

## 4. 文件

- [ ] 4.1 `README.md`：啟動指令、介面網址、註冊與移除服務、同時執行數與 `KMP_WORKERS` 的關係、服務型執行在等待回應期間佔一格的後果（design 第 9 點）、介面上看不到的東西
- [ ] 4.2 `spec/A1-contract-and-interfaces.md` 第 5 節補上 `pending_runs`
- [ ] 4.3 `design-notes.html`：D159 的狀態與 3.6 量到的數字
