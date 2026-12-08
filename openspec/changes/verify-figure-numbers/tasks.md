## 1. 核對

- [x] 1.1 `plugins/extract_figure`：`numbers`（取出數值與代碼、標出估計值）、`unsupported_numbers`（正規化後與 OCR 比對）
- [x] 1.2 提示詞後由程式附加估計值的規則；`chart` 預設提示詞配合修改
- [x] 1.3 不符時重問一次（與 `ocr_not_covered` 合併成一次）；仍不符記 `figure_number_unsupported`、payload 加 `unsupported`；升版 0.7.0
- [x] 1.4 `kmp/types.py` 的 `core/node.figure@0` 加選填欄位 `unsupported`

## 2. 測試

- [x] 2.1 `tests/test_figure_numbers.py`：編造的代碼、抄錯一位數、估計值、全形數字、重問後補上標示、周圍文字不算依據、schema 驗證
- [x] 2.2 `tests/test_plugins.py`、`test_platform.py`、`test_sdk.py` 仍通過

## 3. 實測

- [x] 3.1 `tests/conformance/figure_numbers.py`：只跑 Extract，輸出每張圖片的數值數、無依據清單
- [x] 3.2 改動前（現有提示詞）與改動後各跑一次 sample-02、sample-03，統計數值總數、有依據比例、被標示的清單
- [x] 3.3 逐一對照 `samples/gen_sample02.py`、`gen_sample03.py` 的已知內容，把被標示的分成真錯誤與誤擋，回報誤擋率
