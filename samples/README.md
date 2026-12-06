# 測試資料（F1）

內容全為虛構，不含任何真實資料。SEM、TEM、空拍影像是程式合成的，測不到 VLM 對真實影像的理解能力。

## 檔案

| 檔案 | 內容 | 產生方式 |
|---|---|---|
| `sample-01.pptx` | 9 頁，一頁一種元素，簡單的對照組 | `python3 gen_sample.py` |
| `sample-02.pptx` | 10 頁，貼近真實文件：一頁多種元素、15 種來源的貼圖、中英夾雜與縮寫、圖形群組、半透明區塊、上色表格 | `python3 gen_sample02.py` |
| `sample-02-v2.pptx` | `sample-02` 的改版（關係：取代）。只改第 1、10 頁的文字；第 2–9 頁不動 | `python3 gen_variants.py`（須先產生 sample-02） |
| `sample-03.pptx` | 11 頁，pptx 的陷阱樣本。第 1–6 頁：原生結構與畫面不一致的情況（畫布外、隱藏、裁切、旋轉、遮蓋、母片、背景、圖片填滿、EMF、備忘稿、合併儲存格、散佈圖、SmartArt）。第 7–8 頁：疊在其他元素上的標記（圈、底線、框、色塊、箭頭、小貼圖的勾）與方格勾選（文字裡的方格、另外畫的方格、儲存格裡的方格）。第 9–11 頁：嵌入的活頁簿、表格的截圖、套用樣式的表格（佈景主題色）、31 列 × 10 欄有空白格的大表格。`expected.json` 逐項列出必須出現與不得出現的文字、預期的檢查結果，以及預期的標記與表格（`marks`、`tables`） | `python3 gen_sample03.py` |
| `*.expected.json` | 標準答案：每頁應被擷取到的事實、所在頁、載體種類（`kind`）、貼圖來源（`carrier`） | 同上 |

需要 `python-pptx`、`Pillow`、`matplotlib`、`openpyxl`（`sample-03` 的嵌入活頁簿），以及 macOS 的黑體字型（路徑在 `gen_sample.py` 的 `CJK_FONT`，換機器時要改）。

## 與驗收測試的對應

測試編號見 `design-notes.html` 10.2 節。測試的程式在 `tests/acceptance/`；測試 1 的題目在 `tests/acceptance/data/questions.json`，由 `sample-02.expected.json` 的事實改寫而來。

| 測試 | 用哪些檔案 | 怎麼用 |
|---|---|---|
| 1 回答可引用到頁 | `sample-02` | 以 `expected.json` 的事實出題，檢查引用的頁碼等於 `slide` |
| 2 無 grant 取不到 | `sample-02` | 放進 project A；以沒有 grant 的調取 project 查詢 |
| 3 儲存不混放 | `sample-02`、`sample-01` | 分別放進 project A 與 B。兩份講同一件事、有相同的數字，適合檢查內容有沒有跨 project 出現 |
| 4 撤回立即生效 | `sample-02` | 撤回後，以它的事實查詢應無結果，agent 的記憶中也不應殘留 |
| 5 審核不被重跑覆蓋 | `sample-02` → `sample-02-v2` | 先修正第 2–9 頁中的某筆內容，再上傳 v2 為取代版；修正應自動沿用 |
| 6 版本鎖定 | `sample-02` → `sample-02-v2` | 鎖定舊版的消費端，仍讀到 `On-going`；跟隨現行版的讀到 `Done` |
| 9 換 plugin | `sample-02` | 以測試框架自有的替換用 Extract plugin（`tests/acceptance/plugins/alt_extract`，只讀原生文字與表格）處理同一份 pptx，不需要 pdf |

測試 7（model 呼叫全經 gateway）與 8（agent 邊界）不依賴特定檔案。

## 已知的限制

- 只用 LibreOffice 轉圖逐頁檢查過；需求方以 PowerPoint 開啟 `sample-02` 後表示可用。
- v2 的頁首仍是 `W45`。真實的改版常會連每頁的頁首日期一起變，這種「每頁都有一點小變動」的情況目前沒有涵蓋。
- `sample-01`、`sample-02` 沒有 SmartArt、隱藏的投影片、母片上的頁首頁尾、圖疊圖；這些在 `sample-03`。
- `sample-03` 的 SmartArt 只有外殼沒有內容，EMF 是手寫的最小檔案（兩個矩形）。只用 LibreOffice 轉圖驗證過，沒有以 PowerPoint 開啟確認。
- `sample-03` 第 7–8 頁標記的位置是依「全形字的寬度等於字級」算出來的，在 LibreOffice 的轉圖上對得準；換字型或以 PowerPoint 開啟時可能略有偏移。嵌入的活頁簿在轉圖上顯示為圖示，不是工作表的預覽。大表格在轉圖後超出頁面，只看得到前 21 列。
- 另外畫的方格只有「方格在左、選項文字在右」一種排法。
