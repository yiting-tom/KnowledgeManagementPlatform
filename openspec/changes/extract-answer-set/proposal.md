## Why

Extract 的改動目前只能靠兩種方式判斷好壞：端到端問答的命中率（太粗，一題錯了不知道錯在哪個 plugin），以及少數逐筆比對（`tests/conformance/table_images.py` 的貼圖表格、`highlights.py` 的標示裁決、`run_sample03` 的陷阱清單）。文字、原生表格（含底色）、圖表數據、備忘稿與隱藏頁、OCR、圖片類型、標記、版面關係、整頁關係、圖片描述都沒有「正確幾筆、應有幾筆、多出幾筆」的數字。七個 Extract 改進同時進行，沒有逐項的基準就無法說哪一項變好、哪一項被弄壞。

## What Changes

- 新增答案檔 `samples/sample-0N.extract.json`（與產生器並列，一份樣本一檔）：逐項列出 expected.json 沒有的內容：每段原生文字、每張原生表格的每一格與底色、每個圖表的每個資料點、備忘稿、每張圖片的位置、類型與圖上的字、標記、版面關係、整頁關係。原生內容由 python-pptx 讀出初稿、再對照產生器逐項校對；測試核對答案檔與 pptx 沒有脫節。
- 既有 `samples/*.expected.json` 不改，比對時直接推導：sample-03 的陷阱（必須／不得出現的文字與 OCR）、標記、表格摘要、作者保留的內容；各樣本 `kind` 為 `image-only` 的事實成為圖片描述必須含的數字與代號。
- 新增 `tests/conformance/extract_score.py`：以實際系統只跑 Extract，對每個樣本、每一類輸出「正確數／應有數、多出數」與逐筆不符，存成 `out/extract-score-<label>.json`；Extract 的原始輸出另存，可以不重跑而重新比對，也可以與另一個 label 對照差異。程式產生的內容精確比對；model 產生的內容（圖片描述、整頁關係）用可判定的檢查，不用另一個 model 當裁判。
- 貼圖表格沿用 `table_images.py` 的答案與比對函式。
- 以目前的系統跑出基準 `out/extract-score-baseline.json`。

## Capabilities

### New Capabilities
（無）

### Modified Capabilities
- `extract-conformance`: 新增「逐項答案集與比對」：每份樣本有逐項答案，比對工具輸出每一類的正確數、應有數、多出數與不符清單。

## Impact

- 新增 `samples/sample-01.extract.json`、`sample-02.extract.json`、`sample-03.extract.json`，`tests/conformance/extract_score.py`，`tests/test_extract_score.py`。
- 不改任何 plugin、SDK、平台程式與既有樣本。
- 跑一次需要實際系統（gateway、OCR 服務）：三份樣本約十數分鐘，每次用新的資料管理 project，所以不吃快取。
- `README.md`、`design-notes.html`（D148）由主 session 合併。
