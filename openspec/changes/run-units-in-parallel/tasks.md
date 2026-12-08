## 1. 量測

- [x] 1.1 `tests/conformance/extract_timing.py`：以實際系統只跑 Extract，記錄每一輪、每個（plugin, 處理單位）的耗時，以及各 plugin 對 model、OCR 的呼叫次數、命中快取數與耗時
- [x] 1.2 以 `sample-02` 逐一執行量測一次，找出時間花在哪一層，決定設計第 1 點

## 2. 處理單位層

- [x] 2.1 `config.pg()` 改為每個執行緒一條連線
- [x] 2.2 `pipeline.run_units`：執行緒池執行 `_execute`，依 todo 的順序逐一提交；框架錯誤在其餘單位提交後丟出並註明單位；`run_unit` 與它共用提交的程式
- [x] 2.3 `driver.run_pipeline` 每一輪改呼叫 `run_units`

## 3. Plugin 內部與上限

- [x] 3.1 `ctx.map(fn, items)`：結果依項目順序；項目內用到的 model 與引擎依項目順序併入，`producer.model` 不受完成先後影響；巢狀呼叫逐一執行
- [x] 3.2 `KMP_WORKERS`：處理單位、`ctx.map` 的執行緒數與同時對外呼叫數的上限
- [x] 3.3 `kmp.plugin.StageContext.map`

## 4. 驗證

- [x] 4.1 `tests/test_parallel.py`（假系統）：相依順序與輪次、平行與逐一的輸出逐筆相同、plugin 例外只影響該單位、框架錯誤註明單位且不丟失其他單位、`ctx.map` 的順序與巢狀、對外呼叫的上限
- [x] 4.2 （逐一 231.6／240.9 秒、平行 226.3／226.4 秒；四次同 project 吃快取換方式重跑皆逐筆相同；ctx.map 變體見 design）實際系統只跑 Extract（`sample-02`）：逐一與平行各至少兩次，記錄牆鐘時間；同一 project 吃快取重跑，輸出逐筆相同
- [x] 4.3 （test_sdk 的 handle 清單需加 map，見回報）`openspec validate run-units-in-parallel --strict`；`tests/test_plugins.py`、`test_platform.py`、`test_sdk.py`
- [x] 4.4 回報要合併進 README、A1 第 5.2 節、`design-notes.html`（D151）與 `tests/test_sdk.py` 的文字
