## Why

> 2026-12-24 加註：本提案的任務清單沒有隨實作更新。Dagster 的 assets 與 sensor 已實作（`packages/kmp-dagster`、`pipeline.pending_runs`）。各項任務是否完成還沒有逐項核對。


Pipeline 目前由 `driver.run_pipeline` 的迴圈驅動：一次呼叫跑完一個 project 的所有階段，沒有畫面可以看「哪份文件在哪個 plugin、哪裡失敗」，也不能只重跑其中一格。D112–D115 已決定以 Dagster 排程，但還沒有實作。需求方於 2026-12-09 改了方向（D156）：各 data project 負責人自己 host plugin 服務並註冊到平台，「平台的dagster能夠控制call這些service並monitor與管理」。所以 Dagster 上的節點改為每個 plugin 一個（D159，取代 D155），已註冊的服務與行程內的內建 plugin 都是節點，註冊之後重新載入定義。這個 change 在單一機器上以 Dagster 驅動平台，並能在 Dagster 的網頁介面看到每個 plugin 的狀態與服務是否在線。服務本身（範本、協定、註冊）在 `host-plugin-services`。

## What Changes

- 新增套件 `packages/kmp-dagster`：Dagster 定義在載入時依平台的 plugin（內建的與已註冊的服務）產生，適用所有 project。平台本體不依賴 Dagster。
- 每個 plugin 一個 asset（D159，待需求方確認），asset 的 key 為 `[<階段>, <plugin 名稱的 . 換成 _>]`；上下游依平台既有的 type 相符關係與階段先後畫出。Acquire 為外部 asset。
- 所有 asset 共用一個動態分割，分割鍵是 `<project>/<處理單位>`（沿用）。
- 一次 Dagster 執行 ＝ 一個 plugin × 一個處理單位，呼叫平台既有的 `pipeline.run_unit`；內建 plugin 在行程內執行，服務型 plugin 由平台送出 `POST /run`。
- 一個 sensor 定時向平台詢問所有 project 可以立刻執行的（plugin, 處理單位），登記新的分割並觸發執行；以 run key 去重（沿用）。服務不在線時不觸發它的項目；恢復後重新觸發。
- 一個健康檢查 sensor 定時呼叫平台的 `check_service`，在 sensor 的紀錄中列出不在線或 manifest 變了的服務名稱。
- 註冊或移除服務的指令在平台完成註冊後，以 Dagster 的 GraphQL client 重新載入 code location，讓新的 asset 出現。
- Plugin 失敗（含選用的）時該次 Dagster 執行標為失敗；不自動重試，由人在介面上重跑。是否觸發下游仍由平台決定（選用的 plugin 失敗不擋下游）。
- 平台新增兩個薄入口：`pipeline.pending_runs(project)` 與 `control.data_projects()`。`plan`、`run_unit`、`run_units` 的行為不變。
- Dagster 的事件紀錄與 metadata 只放 id、名稱與筆數，不含任何內容（D112）。
- 同時進行的執行數以 `dagster.yaml` 的 `concurrency.runs.max_concurrent_runs` 限制。服務型 plugin 的執行在等待服務回應期間（最長為註冊的逾時）也佔其中一格；是否對它們另設上限待需求方確認。
- `README.md` 說明如何啟動介面與註冊服務。

## Capabilities

### New Capabilities
- `dagster-scheduling`: 以 Dagster 排程、呼叫、監控與管理 plugin：plugin 與處理單位對應到 asset 與分割、sensor 的觸發規則、服務的健康檢查與恢復、註冊後重新載入定義、失敗的呈現、不外流內容的保證。

### Modified Capabilities
（無：`platform-slice` 的 `plan`、`pending`、`run_unit` 行為不變；新的入口列在新能力中。）

## Impact

- 新增 `packages/kmp-dagster`（相依 `dagster`、`dagster-webserver`、`dagster-graphql`、`kmp-platform`）；`uv.lock` 增加 Dagster 及其相依套件。
- `packages/kmp-platform`：`pipeline.py` 新增 `pending_runs`；`control.py` 新增 `data_projects`。服務的註冊、代理與健康檢查來自 `host-plugin-services`；本 change 可以先只對內建 plugin 實作，服務的部分在它完成後接上。
- `driver.run_pipeline` 保留：驗收測試與 conformance 腳本仍用它。
- `README.md`、`design-notes.html`（D159）、`spec/A1-contract-and-interfaces.md` 第 5 節補上新入口。
- 不在範圍內：k8s 與「每個步驟一個 pod」的隔離（D176 後不再是目標）、gateway 端跨行程的呼叫總量上限、強制重跑（`refresh`）與試跑（`trial`）經由 Dagster、階段之間的人工審核（`review-before-publish`）、以 group 為處理單位、對單一服務的同時呼叫數上限、平台本身錯誤的自動重試。
