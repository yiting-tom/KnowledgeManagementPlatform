## Why

`core.extract.page` 對每一頁呼叫一次視覺 model（D119、D121），即使那一頁只有標題、幾行文字與一張原生表格。實測三個合成樣本 31 頁，model 每頁都會說點什麼，但在「純文字、原生表格、由上而下排成一欄」的頁上，它說的只是「標題說明下面的表格」「這幾行是一組」「由上而下的閱讀順序」：讀者照順序讀就知道，`order` 在下游甚至不呈現。這些呼叫花時間，也讓整頁解讀成為 Extract 最慢的部件之一，卻不帶來新資訊。

## What Changes

- `core.extract.page` 在呼叫 model 前先以程式判斷這一頁需不需要看：只用已擷取的元素與位置、頁面 OCR、頁面影像，不呼叫 model。任一訊號成立就解讀：有圖片或圖表、有沒有文字的圖形、有沒有接上兩個圖形的箭頭、有左右並排的元素、OCR 讀到元素以外的文字、元素以外有非背景區域。都沒有就跳過。
- 跳過的頁留一筆 info `page_not_read`（detail 寫頁碼與原因），頁面影像的 `dropped` 原因也寫明，不靜默。
- 設定新增 `always`（預設 false；true 等同改動前每頁都解讀，供比較與回退）與 `skip` 的門檻。沒跳過的頁提示詞不變，既有快取仍有效。
- 新增 `tests/conformance/page_on_demand.py`：以實際系統只跑 Extract，同一個 project 先 `always: true` 再用預設，逐頁對照輸出、呼叫次數與耗時。

## Capabilities

### New Capabilities
（無）

### Modified Capabilities
- `extract-pptx`: 整頁解讀只在需要時呼叫 model；跳過的頁留下紀錄；可設定為一律解讀。

## Impact

- `plugins/extract_page/`（`reasons()`、`run()` 的跳過、`defaults.yaml` 的 `always` 與 `skip`、manifest 的 `config_schema`，升版 0.5.0）。
- 新增 `tests/test_page_on_demand.py`、`tests/conformance/page_on_demand.py`。
- `README.md` 的「Extract 的部件」表格與 `design-notes.html` 記 D152；A1 不變（`info` 檢查與 `dropped` 都是既有機制）。
- 在三個合成樣本上省下的呼叫不多（見 design.md 的實測）：合成樣本大多是圖片與圖形密集的頁。純文字報告、規格表這類文件省得多。
- 不在範圍內：改變整頁解讀的提示詞或輸出；同一份文件整頁解讀被執行兩次的問題（`core.extract.figure` 讀 `structure`，見 design.md 的 Open Questions）。
