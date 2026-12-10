## 1. 答案集

- [x] 1.1 以 python-pptx 讀出三份樣本的原生文字、表格、圖表、備忘稿、圖片位置，作為初稿
- [x] 1.2 對照 `gen_sample.py` 校對並補上圖片、標記、版面關係、整頁關係：`samples/sample-01.extract.json`
- [x] 1.3 對照 `gen_sample02.py`：`samples/sample-02.extract.json`（第 9 頁的合併儲存格與依數值上色的底色）
- [x] 1.4 對照 `gen_sample03.py`：`samples/sample-03.extract.json`（排除畫布外、隱藏、被蓋住的文字；母片文字每頁一筆；隱藏頁與備忘稿標 `retained_as`）

## 2. 比對工具

- [x] 2.1 `tests/conformance/extract_score.py`：只跑 Extract，存原始輸出；`--rescore`、`--against`
- [x] 2.2 各類的比對規則（設計第 3 點），重用 `table_images.score`、expected.json 的 traps／marks／facts
- [x] 2.3 `tests/test_extract_score.py`：答案檔與 pptx、產生器沒有脫節；比對規則以假的 record 測正確、不符、多出

## 3. 基準

- [x] 3.1 以實際系統跑 `extract_score baseline`，產出 `out/extract-score-baseline.json`
- [x] 3.2 逐類檢視不符：分成「Extract 的錯」與「答案或規則的問題」，後者修正答案或規則後 `--rescore`
- [x] 3.3 回報每一類的分數與 Extract 目前的錯誤
