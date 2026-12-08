## Why

Pipeline 的每一步都是循序的：driver 一次呼叫一個 `run_unit`，plugin 內部對每張圖片、每一頁也是一次一個 model 或 OCR 呼叫。10 頁、19 張圖的 `sample-02` 只跑 Extract 就要約 4 分鐘，時間幾乎都在等 gateway 與 OCR 服務回覆，而這些呼叫彼此獨立。文件一多，等待時間線性增加。

## What Changes

- 新增 `pipeline.run_units(project, todo)`：同一輪彼此不相依的（plugin, 處理單位）以執行緒池同時執行，**依 todo 的順序逐一提交**，所以產出與逐一呼叫 `run_unit` 逐筆相同。`run_unit` 不變，仍可單獨呼叫（M2 的 Dagster 用它）。
- `driver.run_pipeline` 每一輪改呼叫 `run_units`。
- 新增 `ctx.map(fn, items)`：plugin 對多個項目（圖片、頁）的處理可以同時執行，結果依項目順序；並行度由框架決定，plugin 不自己開執行緒。這次只提供機制，既有 plugin 由各自的負責人採用。
- 並行度以環境變數 `KMP_WORKERS` 設定（預設 4）。同一行程同時對外（model、OCR）的呼叫數不超過它，不論來自哪一層。
- 資料庫連線改為每個執行緒一條：共用一條時，別的執行緒的語句會落進正在提交的交易。

## Capabilities

### New Capabilities
- `parallel-execution`: 處理單位與 plugin 內部項目的同時執行，以及「輸出與逐一執行相同」的保證。

### Modified Capabilities
（無：`run_unit`、`plan`、`pending` 的行為不變；`ctx.map` 是新的 handle，列在新能力中。）

## Impact

- `packages/kmp-platform`：`pipeline.py`（`run_units`、`ctx.map`、呼叫數上限）、`driver.py`、`config.py`（`pg()` 每個執行緒一條連線）。
- `packages/kmp-sdk`：`StageContext.map`。
- `spec/A1-contract-and-interfaces.md` 第 5.2 節補上 `ctx.map`；`README.md` 的設定列出 `KMP_WORKERS`；`design-notes.html` 記 D151。
- PostgreSQL 連線數最多增加 2 × `KMP_WORKERS` 條（處理單位與 `ctx.map` 兩個執行緒池）。
- 不在範圍內：M2 的 Dagster 排程、gateway 端的總量限制、修改既有 plugin 採用 `ctx.map`。
