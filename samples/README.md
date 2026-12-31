# 測試資料（F1）

內容全為虛構，不含任何真實資料。SEM、TEM、空拍影像是程式合成的，測不到 VLM 對真實影像的理解能力。

## 檔案

| 檔案 | 內容 | 產生方式 |
|---|---|---|
| `sample-01.pptx` | 9 頁，一頁一種元素，簡單的對照組 | `python3 gen_sample.py` |
| `sample-02.pptx` | 10 頁，貼近真實文件：一頁多種元素、15 種來源的貼圖、中英夾雜與縮寫、圖形群組、半透明區塊、上色表格 | `python3 gen_sample02.py` |
| `sample-02-v2.pptx` | `sample-02` 的改版（關係：取代）。只改第 1、10 頁的文字；第 2–9 頁不動 | `python3 gen_variants.py`（須先產生 sample-02） |
| `sample-03.pptx` | 12 頁，pptx 的陷阱樣本。第 1–6 頁：原生結構與畫面不一致的情況（畫布外、隱藏、裁切、旋轉、遮蓋、母片、背景、圖片填滿、EMF、備忘稿、合併儲存格、散佈圖、SmartArt）。第 7–8 頁：疊在其他元素上的標記（圈、底線、框、色塊、箭頭、小貼圖的勾）與方格勾選（文字裡的方格、另外畫的方格、儲存格裡的方格）。第 9–11 頁：嵌入的活頁簿、表格的截圖、套用樣式的表格（佈景主題色）、31 列 × 10 欄有空白格的大表格。第 12 頁：標示的意義（紅底的格與表格下方的圖例、沒有說明的螢光標示、純裝飾的配色，D145）。`expected.json` 逐項列出必須出現與不得出現的文字、預期的檢查結果，以及預期的標記、表格與標示（`marks`、`tables`、`highlights`） | `python3 gen_sample03.py` |
| `sample-04.pptx` | 6 頁，範本內容的樣本（D154）：母片上的標誌、機密標示、文件編號、背景圖；版面配置上的裝飾與部門標示；投影片上的頁尾、日期、頁碼版位（有的頁有填、有的沒有）；一頁自己的背景圖、一頁蓋住母片標誌、一頁隱藏背景圖形。`expected.json` 的 `template` 列出每筆範本內容應出現在哪幾頁 | `python3 gen_sample04.py` |
| `sample-pdf-01.pdf`、`sample-pdf-01-scan.pdf` | 5 頁的 PDF（D153）：標題與內文、陷阱（白色字、被圖片蓋住的字）、兩層清單、註腳、雙欄版面、內嵌圖片與圖說、有合併儲存格的表格、跨頁且無框線的表格、頁首頁尾、中英混排。掃描版是每頁以 150 dpi 轉成影像再包成 PDF，沒有文字層。`sample-pdf-01.expected.json` 兩版共用 | `uv run python samples/gen_pdf01.py`（需要 LibreOffice、Pillow、pypdfium2；重新產生時內容相同、位元組不同） |
| `graphrag/` | 不是給 pipeline 的測試檔：GraphRAG 成品的 Compose 範例（虛構的上游事實、Compose、本機檢查器），配合 `docs/engineering/03-write-a-pipeline.md`。只用標準函式庫，見該目錄的 `README.md` | 手寫 |
| `graph_json/` | 不是測試檔：把自己 pipeline 產出的 graph JSON 接上平台的範例（D295）。`my_graph/` 是 Compose plugin，`try_local.py` 在自己的電腦檢查，`run.py` 送進平台。說明見 `docs/engineering/03-write-a-pipeline.md` 第 9.7 節 | 手寫 |
| `pipeline/` | 不是測試檔：可直接使用的預設 pipeline（`run.py`）與量測、評分腳本，見該目錄的 `README.md` | 手寫 |
| `dictionary/` | 不是測試檔：ontology 字典的示範。`terms.py` 產生合成的詞條表（45 個 concept）與保養紀錄，`demo.py` 建字典 artifact 並經 MCP 比較用與不用字典。說明見 `docs/interfaces/ontology-dictionary.md` | `uv run python samples/dictionary/demo.py build` |
| `review_demo/` | 校驗網頁的示範與試做資料：5 份合成檔，用假的 model 與 OCR 刻意放入 7 個錯，附核對與評測程式。見該目錄的 `README.md` | `uv run python samples/review_demo/demo.py files`（需要 macOS 的黑體字型） |
| `table-shots/` | 13 張表格截圖（`*.png`），表格周圍有導覽列、工具列、篩選列、標題、註腳、側欄、第二張表等表格以外的內容，用來量表格辨識框出的範圍（D149）。每張圖的答案在同名的 `.json`（表格的範圍與各列內容） | `python3 gen_table_shots.py` |
| `formats/` | general pipeline 的八組合成資料（design 11.2）。每組一個目錄，`expected.json` 是已知答案：1 number format（含研究 E1 的 41 個格式）、2 chart（有、沒有資料標籤的 PNG，與有快取值的 xlsx chart）、3 主題（8 個主題分在 md、txt、pptx、xlsx）、4 conflict（同一批與不同批）與同內容不同格式的配對、5 版本（只差一個數字）、6 失敗（損壞、加密、不支援的副檔名、零位元組、超過上限、內容與副檔名不符）、8 數字核對的對抗組。第 7 組（800 個主題）與第 3 組的 3,000 列大表只留產生程式，不放進 repo | `uv run python samples/gen_formats.py`（`--large` 另產生大檔到 `formats/large/`，`--validation` 另產生獨立驗證用的四組到 `formats/large/validation/`）。不需要 model 與 LibreOffice。固定亂數種子。zip 成員的時間與 `docProps/core.xml` 的時間固定，重跑得到逐位元組相同的檔（PNG、JPEG 在同一版 Pillow 下相同）。`tests/test_gen_formats.py` 核對重跑結果與已知答案 |
| `all-formats/` | json 以外的 16 種副檔名各一份正常的檔（json 在 `aas/`），可以逐一打開，也可以一次上傳全部。每份檔寫一台不同的虛構機台，各有 4 筆事實。`expected.json` 記每筆事實在哪一份檔的哪裡。xlsm 含 VBA 專案，但沒有任何程序。tiff 有 2 頁 | `uv run python samples/gen_all_formats.py`（需要 LibreOffice 與 macOS 的黑體字型）。同一版 LibreOffice、Pillow 與字型下，重跑得到逐位元組相同的檔。`tests/test_gen_all_formats.py` 以負責的 Extract plugin 核對內容，影像只核對有圖片元素 |
| `visual-marks/` | 標記與顏色的考題（D290）。`marks2.pptx` 有 15 頁、52 項標記，`decor2.pptx` 有 8 頁，只有裝飾。答案在同名的 `.truth.json`，說明見產生程式的開頭 | `uv run python samples/gen_visual_marks.py` |
| `aas/` | AAS（Asset Administration Shell）V3 的 JSON。`pump-line.json` 有兩台虛構的泵與五個 submodel，每種 SubmodelElement 至少一個。`expected.json` 是已知答案 | `uv run python samples/gen_aas.py`。重跑得到逐位元組相同的檔。`--mb 20 檔案` 產生大檔，量時間與記憶體用，不放進 repo |
| `*.expected.json` | 標準答案：每頁應被擷取到的事實、所在頁、載體種類（`kind`）、貼圖來源（`carrier`）；`sample-03`、`sample-04`、`sample-pdf-01` 另有各自的陷阱與預期項目 | 同各樣本 |
| `sample-01.extract.json`、`sample-02.extract.json`、`sample-03.extract.json` | Extract 的逐項答案（D148）：原生文字、表格、圖表、圖片等應被擷取的項目，供 `tests/conformance/extract_score.py` 評分 | 不是程式產生：由 python-pptx 讀出初稿後對照各自的產生腳本逐項校對；`tests/test_extract_score.py` 核對它與 pptx 沒有脫節 |

需要 `python-pptx`、`Pillow`、`matplotlib`、`openpyxl`（`sample-03` 的嵌入活頁簿），以及 macOS 的黑體字型（路徑在 `gen_sample.py` 的 `CJK_FONT`，換機器時要改）。

## 格式與外部工具

pipeline 讀 17 種副檔名：ppt、pptx、pdf、xls、xlsx、xlsm、csv、txt、md、json（只限 AAS）、png、jpg、jpeg、webp、tif、tiff、svg。下列格式要外部工具：

- ppt、xls：LibreOffice（`soffice`）先轉成 pptx、xlsx。沒有時拒收 `converter_missing`。
- xlsx 內的 EMF、WMF 圖片：LibreOffice 轉成 PNG。沒有時略過這張圖，warning `unsupported_image`。
- svg：Python 套件 `resvg_py` 轉圖，沒有時用 LibreOffice。兩者都沒有時只輸出文字，warning `svg_render_failed`。
- pptx 的轉圖（`core.extract.render`）：LibreOffice。沒有時跳過轉圖，warning `render_unavailable`，其他內容照常處理。

pdf、影像檔、ppt、含圖片的 pptx 與 md 另需 OCR 服務。用 `KMP_NO_TOOLS=1` 在有工具的機器上重現沒有工具的情況。細節見 `docs/engineering/02-general-pipeline.md`。

## 與驗收測試的對應

測試編號見 `design-notes.html` 10.2 節。測試的程式在 `tests/acceptance/`；測試 1 的題目在 `tests/acceptance/data/questions.json`，由 `sample-02.expected.json` 的事實改寫而來。

| 測試 | 用哪些檔案 | 怎麼用 |
|---|---|---|
| 1 回答可引用到頁 | `sample-02` | 以 `expected.json` 的事實出題，檢查引用的頁碼等於 `slide` |
| 2 無 grant 取不到 | `sample-02` | 放進 project A；以沒有 grant 的調取 project 查詢 |
| 3 儲存不混放 | `sample-02`、`sample-01` | 分別放進 project A 與 B。兩份講同一件事、有相同的數字，適合檢查內容有沒有跨 project 出現 |
| 4 撤回立即生效 | `sample-02` | 撤回後，以它的事實查詢應無結果，agent 的記憶中也不應殘留 |
| 5 審核不被重跑覆蓋 | `sample-02` → `sample-02-v2` | 先修正第 2–9 頁中的某筆內容，再上傳 v2 為取代版；修正應自動沿用 |
| 6 版本鎖定 | `sample-02` → `sample-02-v2` | 鎖定舊版的取用方，仍讀到 `On-going`；跟隨現行版的讀到 `Done` |
| 9 換 plugin | `sample-02` | 以測試框架自有的替換用 Extract plugin（`tests/acceptance/plugins/alt_extract`，只讀原生文字與表格）處理同一份 pptx，不需要 pdf |

測試 7（model 呼叫全經 gateway）與 8（agent 邊界）不依賴特定檔案。

## 已知的限制

- 只用 LibreOffice 轉圖逐頁檢查過；需求方以 PowerPoint 開啟 `sample-02` 後表示可用。
- v2 的頁首仍是 `W45`。真實的改版常會連每頁的頁首日期一起變，這種「每頁都有一點小變動」的情況目前沒有涵蓋。
- `sample-01`、`sample-02` 沒有 SmartArt、隱藏的投影片、母片上的頁首頁尾、圖疊圖；這些在 `sample-03`。
- `sample-03` 的 SmartArt 只有外殼沒有內容，EMF 是手寫的最小檔案（兩個矩形）。只用 LibreOffice 轉圖驗證過，沒有以 PowerPoint 開啟確認。
- `sample-03` 第 7–8 頁標記的位置是依「全形字的寬度等於字級」算出來的，在 LibreOffice 的轉圖上對得準；換字型或以 PowerPoint 開啟時可能略有偏移。嵌入的活頁簿在轉圖上顯示為圖示，不是工作表的預覽。大表格在轉圖後超出頁面，只看得到前 21 列。
- 另外畫的方格只有「方格在左、選項文字在右」一種排法。
