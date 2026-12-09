## 1. 平台入口

- [ ] 1.1 `control.data_projects()`：列出所有 data project 的名稱
- [ ] 1.2 `pipeline.pending_stages(project)`：`plan` 中 `pending` 的項目依（階段, 單位）分組，附輸入指紋的雜湊
- [ ] 1.3 `pipeline.run_stage(project, stage, unit)`：在一格的範圍內重複 `plan` → `run_units` 到沒有可執行的項目；回傳每個 plugin 的狀態與筆數
- [ ] 1.4 `tests/test_run_stage.py`（假系統）：逐格呼叫 `run_stage` 的結果與 `driver.run_pipeline` 相同；已完成的一格再跑不執行任何 plugin；非選用的 plugin 失敗後該單位不再出現在 `pending_stages`；記號在狀態不變時相同、輸入改變後不同

## 2. Dagster 定義

- [ ] 2.1 新增 `packages/kmp-dagster`（相依 `dagster`、`dagster-webserver`、`kmp-platform`），加入 workspace；確認安裝的版本與 Python 3.13 相容
- [ ] 2.2 動態分割與分割鍵 `<project>/<處理單位>`；以測試確認分隔字元被 Dagster 接受
- [ ] 2.3 五個階段的 asset（同一個樣板）與 Acquire 的外部 asset；metadata 只有每個 plugin 的狀態與筆數；非選用的 plugin 失敗時丟出 `dg.Failure`，平台的例外只留類別名稱
- [ ] 2.4 每個階段一個 sensor：對所有 data project 取 `pending_stages`，登記分割、以記號為 run key 觸發
- [ ] 2.5 `Definitions`，模組載入時 `driver.make()`
- [ ] 2.6 `deploy/dagster/dagster.yaml`：`concurrency.runs.max_concurrent_runs: 2`

## 3. 驗證

- [ ] 3.1 `tests/test_dagster.py`（假系統、暫時的 Dagster instance）：定義可載入且有六個 asset；輪流執行 sensor 與它請求的執行直到沒有請求，各階段 record 與 `driver.run_pipeline` 的另一個 project 相同
- [ ] 3.2 同一個測試檔：新文件登記分割；狀態不變時 run key 相同；上游完成前下游沒有請求；非選用失敗使該次執行失敗且下游不觸發，另一份文件不受影響；選用失敗時執行成功且 metadata 有記
- [ ] 3.3 內容不外流：樣本含已知字串、一個 plugin 丟出含該字串的例外，掃描 instance 的事件紀錄與 metadata 找不到
- [ ] 3.4 全部單元測試通過；`openspec validate --all --strict` 通過
- [ ] 3.5 以實際系統在本機啟動 `dagster dev`，上傳 `sample-02`，開啟 sensor，確認介面上各階段依序完成、可以只重跑一格；記下總耗時與每次執行的啟動耗時

## 4. 文件

- [ ] 4.1 `README.md`：啟動指令、介面網址、同時執行數與 `KMP_WORKERS` 的關係、介面上看不到的東西
- [ ] 4.2 `spec/A1-contract-and-interfaces.md` 第 5 節補上 `pending_stages`、`run_stage`
- [ ] 4.3 `design-notes.html`：D155 的狀態與量到的數字
