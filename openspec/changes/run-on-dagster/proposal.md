## Why

Pipeline 目前由 `driver.run_pipeline` 的迴圈驅動：一次呼叫跑完一個 project 的所有階段，沒有畫面可以看「哪份文件在哪個階段、哪裡失敗」，也不能只重跑其中一格。D112–D115 已決定以 Dagster 排程，但還沒有實作。這個 change 做第一步：在單一機器上以 Dagster 驅動現有的平台，並能在 Dagster 的網頁介面看到狀態。

## What Changes

- 新增套件 `packages/kmp-dagster`：一份通用的 Dagster 定義，適用所有 project 與所有已安裝的 plugin（D115）。平台本體不依賴 Dagster。
- 每個階段一個 asset，以「處理單位」為動態分割（D114）。分割鍵是 `<project>/<處理單位>`，處理單位就是平台既有的單位 id（文件 id，或以 project 為單位的 plugin 所用的 `p_<key>`）。
- 一次 Dagster 執行 ＝ 一個階段 × 一個處理單位。步驟內由平台載入並執行這個階段對這個單位待處理的 plugin；個別 plugin 不成為 Dagster 的節點，只在該次執行的 metadata 列出筆數（D155）。
- 每個階段一個 sensor（D113）：定時向平台詢問哪些處理單位的輸入變了，登記新的分割並觸發執行。同樣的輸入不重複觸發。
- 非選用的 plugin 失敗時，該次 Dagster 執行標為失敗；不自動重試，由人在介面上重跑。選用的 plugin 失敗只記在 metadata。
- 平台新增兩個薄入口：`pipeline.pending_stages(project)` 與 `pipeline.run_stage(project, stage, unit)`，以及列出所有 data project 的函式。`plan`、`run_unit`、`run_units` 的行為不變。
- Dagster 的事件紀錄與 metadata 只放 id 與筆數，不含任何內容（D112）。
- 同時進行的執行數以 `dagster.yaml` 的 `concurrency.runs.max_concurrent_runs` 限制。
- `README.md` 說明如何啟動介面。

## Capabilities

### New Capabilities
- `dagster-scheduling`: 以 Dagster 排程與觀察 pipeline：階段與處理單位對應到 asset 與分割、sensor 的觸發規則、失敗的呈現、不外流內容的保證。

### Modified Capabilities
（無：`platform-slice` 的 `plan`、`pending`、`run_unit` 行為不變；新的入口列在新能力中。）

## Impact

- 新增 `packages/kmp-dagster`（相依 `dagster`、`dagster-webserver`、`kmp-platform`）；`uv.lock` 增加 Dagster 及其相依套件。
- `packages/kmp-platform`：`pipeline.py` 新增 `pending_stages`、`run_stage`；`control.py` 新增列出 data project 的函式。
- `driver.run_pipeline` 保留：驗收測試與 conformance 腳本仍用它。
- `README.md`、`design-notes.html`（D155）、`spec/A1-contract-and-interfaces.md` 第 5 節補上兩個入口。
- 不在範圍內：k8s 與「每個步驟一個 pod」的隔離、依 project 給憑證、gateway 端跨行程的呼叫總量上限、強制重跑（`refresh`）與試跑（`trial`）經由 Dagster、階段之間的人工審核（`review-before-publish`）、以 group 為處理單位。
