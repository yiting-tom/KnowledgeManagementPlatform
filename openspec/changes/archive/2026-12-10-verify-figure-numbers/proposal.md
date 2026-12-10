## Why

`core.extract.figure` 用視覺 model 描述圖片。現有的核對只有一個方向：OCR 讀到的數字與英數詞要出現在描述裡（`ocr_not_covered`）。反方向沒有人檢查：描述裡寫出的數值、批號、機台代號是不是真的在圖上。model 編造的數字、抄錯一位數的數值會直接成為知識紀錄，之後被當成事實引用。標示的裁決（D145）與原子事實（D139）已經要求 model 寫出的數字必須出自原文；圖片描述是唯一還沒有這條規則的 model 輸出。

## What Changes

- `core.extract.figure` 從描述中取出數值與代碼（含小數、百分比、千分位、單位前的數值、以字母開頭含數字的代碼），正規化後與該圖片的 OCR 文字比對。周圍文字（頁標題、附近文字、表頭）不算依據。
- 圖上沒有印出、由 model 從圖形估讀或數出來的數值，由程式附加在提示詞後的規則要求 model 前面加「≈」（也接受「約」）；有標示的不核對。
- 找不到依據時附上清單重問一次（與既有的 OCR 涵蓋率重問合併成一次）；仍找不到就保留描述，記 warning `figure_number_unsupported`（detail 列出數值），payload 加 `unsupported` 列出這些數值。不刪字。
- `kmp.types` 的 `core/node.figure@0` 加選填欄位 `unsupported`（字串清單）。

## Capabilities

### New Capabilities
（無）

### Modified Capabilities
- `extract-pptx`: 新增「描述裡的數值須有圖上的依據」。

## Impact

- `plugins/extract_figure/`（核對與重問、提示詞後附的規則，升版 0.7.0）。
- `packages/kmp-sdk/src/kmp/types.py`：figure schema 加一個選填欄位。
- 新增 `tests/test_figure_numbers.py`、`tests/conformance/figure_numbers.py`。
- 有不符的圖片多一次視覺 model 呼叫（與 `ocr_not_covered` 共用那一次，兩者都不符時不會多兩次）。
- `design-notes.html` 記 D150；A1 第 2 節 figure 欄位補 `unsupported`；README「Extract 的部件」補一句。
- 不在範圍內：圖表數值與原生圖表資料（`core/node.chart`）交叉比對；中文數字（三、十二）；Densify 讀到 `unsupported` 時的處理。
