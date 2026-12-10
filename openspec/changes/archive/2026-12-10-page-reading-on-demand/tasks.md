## 1. 量測現況

- [x] 1.1 `tests/conformance/page_on_demand.py`：以實際系統只跑 Extract，逐頁記錄整頁解讀的關係（新的，或可推得的及其原因）、unmatched、呼叫次數與耗時；plugin 還沒有 `always` 時只量現況
- [x] 1.2 跑 sample-01、02、03，整理逐頁表（design.md 的「現況」），定出「有新資訊的頁」

## 2. Plugin

- [x] 2.1 `reasons(nodes, image, cfg)`：六個訊號，只用元素、位置、頁面 OCR、頁面影像；元素以外的非背景區域只在其他訊號都沒有時才解碼影像
- [x] 2.2 `run()`：不需要看的頁不呼叫 model，留 info `page_not_read` 與 `dropped` 的原因；沒跳過的頁提示詞不變
- [x] 2.3 `defaults.yaml` 加 `always` 與 `skip` 門檻、manifest 的 `config_schema`，升版 0.5.0
- [x] 2.4 範本內容（D154，一份文件一筆、每頁一個 locator）依每個 locator 歸頁；範本內容不構成需要看的理由，但範圍仍算元素
- [x] 2.5 單元測試 `tests/test_page_on_demand.py`：一欄的文字與表格跳過、每個訊號各自觸發、OCR 與影像上元素以外的內容、跳過的紀錄與 `always`、範本內容

## 3. 驗證

- [x] 3.1 實際系統前後對照：同一個 project 先 `always: true` 再用預設；有新資訊的頁全部沒被跳過，沒跳過的頁輸出完全相同；記下各樣本跳過幾頁、省下的呼叫與時間（見 design.md 的實測結果）
- [x] 3.2 `uv run pytest -q tests/test_page_on_demand.py tests/test_plugins.py tests/test_platform.py tests/test_sdk.py`
- [x] 3.3 `openspec validate page-reading-on-demand --strict`
