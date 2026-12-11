## Context

Extract 的 plugin 以 type 串接（D118），只讀共用層（D130）。pptx 由三個 plugin 產出共用層：`core.extract.render`（LibreOffice 轉 PDF，pypdfium2 轉頁面影像）、`core.extract.pptx`（原生內容）、`core.extract.blocks`（原生關係，只看 anchor 以 `shape:`、`group:` 開頭的元素）。之後的 ocr、figure_type、figure、table_image、marks、highlight、page 與 Densify 都只讀共用層。

現在每個 `input_types` 含 `core/source@1` 的 plugin 都會收到每一份來源；框架沒有「哪個 plugin 處理哪種格式」的概念。上傳 PDF 時 `render` 把它當 pptx 存檔交給 LibreOffice、`pptx` 用 python-pptx 開啟，兩者都失敗，文件停在 Extract。`core/source@1` 的 payload 有 `filename`，沒有媒體類型。

PDF 只有字元與座標，沒有段落、表格、閱讀順序。`<OCR_HOST>` 上有 docling 2.155.0（`~/kmp-ocr/.venv`：版面模型 heron、TableFormer、RapidOCR、pypdfium2 5.15、opencv），OCR 服務的 `/table` 已用它（D143）。Plugin 在本機的隔離環境執行，模型一律在 `<OCR_HOST>` 上跑，所以 PDF 的版面分析要經服務。（2026-12-09 加註：D176 已拿掉 plugin 的隔離行程，內建 plugin 在平台行程內執行；「模型一律在 `<OCR_HOST>`」不受影響，本設計的結論不變。）

## Goals / Non-Goals

**Goals:**
- PDF 進來產出與 pptx 相同的共用層紀錄，後面的 plugin 不改就能接著跑。
- 以讀者看到的畫面為準（D128）：文字層裡有、畫面上看不到的字不產出；只有影像的頁由 OCR 讀出。
- 沿用 gateway 的管道（核准清單、紀錄、快取），大檔不會因單次呼叫逾時而整份失敗。

**Non-Goals:**
- 跨頁表格的合併、標題層級的推斷（docling 對 PDF 一律給 level 1）。
- PDF 的註解、表單欄位、書籤、向量繪製的標記（勾、圈）：本版只留 warning 或交給整頁解讀。
- 文字的顏色、粗體、上下標等格式（`spans`）。
- docx、xlsx 等其他格式；加密的 PDF。

## Decisions

寫入 `design-notes.html` 的 D153。

### 1. 一個 plugin：`core.extract.pdf`
選項：(a) 比照 pptx 拆兩個：`core.extract.render` 加上 PDF 的分支產出頁面影像，另一個 plugin 讀來源與頁面影像產出內容；(b) 一個 plugin 產出 `page_image`、`container`、`text`、`table`、`picture`。

採 (b)。PDF 轉圖不需要 LibreOffice，pypdfium2 幾行就夠；裁圖片與判斷文字看不看得到（第 6 點）都要用同一次的轉圖，放在一起可以保證頁數與頁面大小一致。pptx 拆開是因為「轉圖」與「讀原生結構」用的是兩套不相干的工具，PDF 沒有這個理由。代價：換 docling 引擎時頁面影像也跟著重跑；影像內容相同，asset 與 record 的 id 不變，下游不受影響。

不輸出格式專屬 type。PDF 的版面關係（例如圖說屬於哪張圖）交給整頁解讀；`core.extract.blocks` 只看 `shape:`、`group:` 的 anchor，PDF 的元素會被它列為 dropped（「不屬於任何版面關係」），不會出錯。

### 2. 依來源格式分派：manifest 的 `formats`
選項：(a) 每個讀來源的 plugin 自己判斷格式，不是自己的就回 `Dropped`；(b) manifest 宣告 `formats`（副檔名），框架依來源的 `filename` 過濾；(c) Acquire 時判斷媒體類型寫進 `core/source`，manifest 依媒體類型宣告。

採 (b)。(a) 要改每一個既有的格式 plugin 的程式，而且這些 plugin 仍會「執行」一次、留下執行紀錄與 dropped；(c) 要改 `core/source@1` 的 schema 與 Acquire，且副檔名已經足夠。做法：`formats` 是選填的小寫副檔名清單；`pipeline._inputs` 在 `unit_of_work: document` 的 plugin 宣告了 `formats`、而該處理單位的來源副檔名不在其中時回傳空的輸入。現有規則「輸入是空的就不執行，狀態為 ok」不變，所以 pptx 文件對 `core.extract.pdf` 而言是 ok（不執行），PDF 文件對 `render`、`pptx` 也是。整份文件過濾而不是只濾掉來源 record，因為 `core.extract.pptx` 還讀 `page_image`，PDF 文件的頁面影像不該讓它執行。沒有宣告 `formats` 的 plugin 照舊處理所有文件。

簡化（ponytail）：只看副檔名；副檔名錯誤的檔案會交給錯的 plugin 而失敗。要嚴格時在 Acquire 加媒體類型（選項 c）。

### 3. 服務介面：`POST /document`，一次一頁
選項：(a) 整份 PDF 一次送出；(b) plugin 切成單頁 PDF，一頁一次。

採 (b)。整份送出時，一份 200 頁的掃描檔要數十分鐘，超過 gateway 的單次逾時（600 秒），而且一頁失敗整份重來。一頁一次：每次呼叫的時間有上限（試驗最慢的一頁 34 秒，是在 `<OCR_HOST>` 滿載時，見「試驗結果」），失敗只影響那一頁，快取以頁為單位。試驗中整份與逐頁的結果完全相同（docling 的版面分析本來就逐頁做）。

- 請求：body 是單頁 PDF 的位元組，`Content-Type: application/pdf`，`X-Engine: docling-2.155.0`。
- 快取鍵：gateway 既有的（引擎、內容雜湊、端點）。pypdfium2 每次存檔會寫入隨機的 `/ID`，試驗中同一頁切兩次只有 `/ID` 不同；plugin 存檔後把 `/ID` 的十六進位字元換成 0（長度不變，xref 位移不受影響），同一頁的位元組因此穩定。
- 回應（約 10 KB／頁）：

```jsonc
{ "engine": "docling-2.155.0",
  "page": { "width": 595.3, "height": 841.9,          // PDF 的點
            "ocr": false,                              // 這一頁的文字來自 OCR（第 7 點）
            "items": [                                 // docling 的閱讀順序；bbox 正規化到 0–1，左上為原點
              {"ref": "#/texts/3", "label": "section_header", "text": "…", "bbox": [...], "level": 1},
              {"ref": "#/texts/5", "label": "list_item", "text": "…", "bbox": [...], "depth": 2, "marker": "•"},
              {"ref": "#/texts/9", "label": "text", "text": "…", "bbox": [...], "visible": false},   // 第 6 點
              {"ref": "#/tables/0", "label": "table", "bbox": [...], "rows": 6, "cols": 4, "header_rows": 2,
               "grid": {"xs": [...], "ys": [...]}, "cells": [{"row", "col", "rowspan", "colspan", "text", "bbox", "fill"}]},  // 與 /table 相同
              {"ref": "#/pictures/0", "label": "picture", "bbox": [...], "captions": ["#/texts/10"]} ] } }
```

頁面影像不由服務回傳：plugin 自己用 pypdfium2 轉（第 4 點），不必傳影像，也與 `core.extract.render` 用同一個函式庫。服務端的 docling 另外以 `images_scale=2` 產生頁面影像，只用來取儲存格底色。

`deploy/ocr/server.py` 多兩個延後載入的 docling PDF converter（關閉／開啟 OCR），與 `/table` 共用一把鎖（一次處理一件）。`/table` 取格線與底色的程式抽成函式，兩個端點共用。

### 4. 頁面影像與圖片
- 每頁一筆 `page_image`（pypdfium2，`scale` 預設 1.5，A4 約 893×1263，與 pptx 的頁面影像像素數相當）與一筆 `container`（`kind: page`，`width`、`height` 為點）。
- 圖片從另一次較高解析度的轉圖（`picture_scale` 預設 3）依 docling 的範圍裁出，存成 PNG。這就是讀者看到的樣子（含疊在上面的字），與 pptx「套用裁切、遮蓋之後的樣子」一致，conformance 的長寬比檢查自然通過。不讀 PDF 裡原始的影像物件：它們可能被裁切、遮罩、旋轉，換算成畫面上的樣子比裁一塊畫面複雜得多。

### 5. docling 輸出對應到共用層

| docling | 共用層 | 說明 |
|---|---|---|
| `title` | `text`，`role: title` | 試驗中 docling 把文件標題標成 `section_header`；下游找頁標題時 `title` 找不到會用 `heading`，不影響 |
| `section_header` | `text`，`role: heading`，`level` 取 docling 的值 | PDF pipeline 一律給 1（非目標：層級推斷） |
| `text`、`paragraph`、`code`、`reference`、`handwritten_text` | `text`，`role: body` | |
| `list_item` | `text`，`role: list_item`，`level` = 清單的巢狀深度 | 項目符號在 `marker`，不進文字 |
| `caption` | `text`，`role: caption` | docling 連到的圖表只用來排序，不另外產出關係 |
| `footnote` | `text`，`role: footnote` | 開頭的註腳標號保留在文字裡 |
| `page_header`、`page_footer` | `text`，`role: header`／`footer` | `kmp.reading` 不把它們併入內文 |
| `table` | `table`，經 `kmp.tables.keep_fills`、`kmp.tables.finish` | 與貼圖表格（`core.extract.table_image`）同一套處理；`header_rows` 取 docling 標為表頭的連續列 |
| `picture`、`chart` | `picture` | 圖表沒有原生資料，由圖片描述處理 |
| `formula` | `picture`，`name: formula` | 文字層的公式多半是零散的符號，裁成圖交給圖片描述 |
| `checkbox_*`、`form`、`key_value_region` 等 | 有文字時當 `body` | 方格的勾選狀態本版不讀 |

**位置**：每筆的 support 指向來源，locator 為 `{"page", "kind": "page", "region", "order", "anchor"}`；`anchor` 是 docling 的 `ref`（例如 `#/texts/12`，同一頁內唯一）；有框線的表格另帶 `grid`。`order` 依 docling 的閱讀順序，唯一的修正是連續的清單項目依上下位置重排：試驗中 docling 把第二層項目排在同一清單所有第一層項目之後（唯一的一處順序錯誤）。

**origin**：取自文字層的內容為 `native`，含表格（每格的字來自文字層；結構雖由 TableFormer 推斷，但貼圖表格的 `ocr` 指的是「字是 OCR 讀的」，D143），圖片也是 `native`（取自檔案畫面）。OCR 頁（第 7 點）的文字與表格為 `ocr`。框架的核對都成立：support 有 locator，且有 gateway 回報的引擎。

**跨頁表格**：每頁一筆，不合併。LibreOffice、Word 產生的跨頁表格會在每頁重複表頭，每一筆因此都有表頭，Densify 逐列拆時仍寫得出「表頭：值」。

### 6. 看不到的文字不產出
試驗發現 docling 照單全收文字層：白色字與被不透明圖片蓋住的字都被當成內文輸出。比照 pptx（D128）要排除。

選項：(a) 讀每個字的顏色與繪製順序，判斷是否與背景同色、是否被之後畫的物件蓋住（pptx 的做法）；(b) 比較畫面：同一頁轉兩次圖，一次完整、一次移除所有文字物件，某段文字的範圍內完全沒有像素改變，就是讀者看不到。

採 (b)，在服務端做（服務手上有這一頁與 pypdfium2）。它一次涵蓋同色、被蓋住、render mode 3 的隱形字、畫在頁面外的字，不需要逐一列舉。實測：看得到的段落範圍內有 24%–44% 的像素改變，兩段陷阱都是 0.000%。門檻定為 1%，item 加 `visible: false`；plugin 不產出，記 info `excluded_invisible`。
簡化（ponytail）：以段落為單位；一段裡只有一句看不到時整段保留。表格的格不檢查。

實作補充：移除的是頁面最上層的文字物件，以及「含文字的 form XObject」整個（無法只拆 form 裡的字）。form 裡若另有蓋住文字的圖，那段字會被當成看得到——寧可多留，不可漏掉。

### 7. 沒有文字層的頁走 docling 內建的 OCR
選項：(a) 只輸出頁面影像，交給 `core.extract.ocr`；(b) 服務對這一頁開啟 docling 的 OCR（RapidOCR，與 `/ocr` 同一組 PP-OCRv6 模型）。

採 (b)。`kmp.reading` 不把整頁影像的 OCR 併入內文（它與原生文字重複），走 (a) 的話掃描檔的內容在 Densify 會整個消失；而且 (a) 只有文字行，沒有段落、表格、閱讀順序。判斷在服務端，以字元計：文字層中看得到的字（字元範圍內有第 6 點的像素改變）不到一半（涵蓋純影像與「影像加隱形 OCR 文字層」的可搜尋掃描檔），或有一成以上是 U+FFFD／私用區（字型沒有對應表、抽出來是亂碼），就改用 OCR 的 converter，回傳 `ocr: true`。OCR 的 converter 用 `OcrMode.FULL_PAGE`：整頁以 OCR 讀，不採用文字層（預設的 PDF-aware 模式會沿用隱形文字層）。有文字層的頁不開 OCR：試驗中開與不開結果相同，但慢 1.2–5.6 倍；頁面上圖片裡的字照舊由 `core.extract.ocr` 讀。

### 8. Gateway 與 SDK
`ctx.ocr.document(engine, data, media_type) -> dict`，回傳上面的 `page`。gateway 加 `document()`，走既有的 `_recognize`（核准清單、紀錄、快取，端點進快取鍵）。放在 `OcrHandle` 而不另開 handle：同一個服務、同一套規則，新增 handle 屬於 A1 5.2 的變更，加方法較小。

### 9. 讀不到的內容
- 一頁解析失敗（gateway 重試後仍失敗，即連線錯誤、逾時、服務回傳錯誤）：記 warning `pdf_page_not_parsed`，該頁的 `page_image` 與 `container` 照常產出，OCR 與整頁解讀仍看得到它。其他頁照常。
- 頁面上有註解（連結與表單欄位以外的 annotation）：記 warning `unsupported_comment`，與 pptx 同一個代碼。
- 讀不出來的 PDF（加密、損毀）：plugin 失敗，文件停在 Extract（與 pptx 損毀時相同）。

### 10. PDF 給不出來的共用層欄位
| 欄位 | 影響 |
|---|---|
| `text.spans`（粗體、顏色、螢光、上下標、連結） | `core.extract.highlight` 只看得到儲存格底色；上下標不會寫成 `^`、`_` |
| `level` 的層級 | 全為 1；Densify 不依層級分段，不影響 |
| `visibility: retained`（備忘稿、隱藏頁） | PDF 沒有這兩種內容 |
| `picture.alt`、`picture.cell` | 沒有替代文字；圖片不會被歸到某一格 |
| `chart` 的資料 | 圖表是圖片，由圖片描述處理 |
| 格式專屬的連接線與圖形 | `core.extract.marks` 找不到候選（只看 `shape:` anchor），不呼叫 model；`core.extract.blocks` 不產出關係 |

以上欄位在 schema 都是選填，下游都以「沒有」處理，不會出錯。

## 考慮過、不採用的方案

- **只用 pypdfium2 取文字，不用 docling**：拿得到字與座標，但段落、閱讀順序、雙欄、表格的列欄與合併格、頁首頁尾都要自己寫版面分析，品質不會比版面模型好，也處理不了掃描頁。
- **docling 直接在 plugin 內執行**：違反「模型一律在 `<OCR_HOST>`」，plugin 的隔離環境也要裝 torch（數 GB；D176 之後是平台行程的環境）。
- **另開一個 PDF 服務**：多一個行程、一個位址、一份環境；docling 與模型已經在 OCR 服務裡（D143 第 3 點的理由相同）。
- **頁面影像由服務回傳**：多傳數百 KB／頁，plugin 本來就有 pypdfium2。
- **其他解析器（MinerU、marker 等）**：不安裝新套件；docling 已在 `<OCR_HOST>`。

## 試驗結果（`<OCR_HOST>`，`~/kmp-pdf-trial/`，2026-12-07）

樣本 `samples/sample-pdf-01.pdf`（5 頁，LibreOffice 由 flat ODT 轉出）與掃描版 `sample-pdf-01-scan.pdf`（每頁 150 dpi 影像，無文字層）。答案在 `sample-pdf-01.expected.json`。環境 `~/kmp-ocr/.venv`（docling 2.155.0），`OMP_NUM_THREADS=8`；試驗期間 `<OCR_HOST>` 有其他工作，load average 27–124（32 核），耗時以範圍表示，括號內是 load average 超過 100 時的一次。比對程式只比較 JSON，不呼叫 model。

| 項目 | 文字版（逐頁，不開 OCR） | 掃描版（逐頁，開 OCR） |
|---|---|---|
| 文字段落 | 25/25 與原文完全相同，角色 25/25 正確 | 18/25 完全相同，平均相似度 0.970；角色 24/25 |
| 閱讀順序 | 雙欄頁先左欄再右欄（正確）；全文相鄰顛倒 1 處（巢狀清單） | 同左 |
| 頁首／頁尾 | 5/5、5/5，標為 furniture | 5/5、5/5 |
| 圖片 | 1/1，圖說已連到圖片；位置與掃描版相差 < 0.001 | 1/1 |
| 表 1（有框線、合併格、標紅一格） | 6×4；文字 20/20；跨列跨欄 18/20（表頭兩個「跨兩列」的格判成單格）；表頭格 5/5；底色找到 (3,3) 紅 | 文字 20/20；跨列跨欄 18/20；底色 (3,3) 紅，其餘為近白的雜訊（`keep_fills` 會濾掉） |
| 表 2（無框線、跨兩頁、49 列） | 兩筆（28 列、22 列，各帶重複的表頭）；接起來 49 列，文字 196/196，表頭 4/4 | 文字 194/196 |
| 陷阱：白色字、被圖片蓋住的字 | **兩段都被輸出**（需第 6 點）；畫面比較的改變像素為 0.000%，看得到的段落 24%–44% | 未輸出（OCR 看不到） |
| 每頁耗時 | 一般頁 0.2–1.1 秒（3.0）；有表格的頁 1.5–9.6 秒（20.6） | 2.2–16.6 秒（33.9） |
| 模型載入 | 第一次轉換多約 3–5 秒；import 2 秒 | |
| 常駐記憶體 | 1.4–1.6 GB | 2.3–2.7 GB（含 OCR） |
| 回應大小 | 正規化後約 10 KB／頁 | 同左 |

其他：整份轉換與逐頁轉換的結果完全相同；文字版開 OCR（PDF-aware 模式）結果與不開相同，但慢 1.2–5.6 倍；單頁 PDF 約 160 KB（每頁各帶一份內嵌字型的子集）。掃描版的錯誤是 OCR 本身的：項目符號讀成「·」或「0」、「晶圓」讀成簡體「晶圆」、註腳標號混入文字、一段被切成兩段。

依試驗修正的設計：加入第 6 點（看不到的文字）與第 7 點的「隱形文字層也算沒有文字」；清單項目依位置重排（第 5 點）；底色沿用 `/table` 的方法（第 3 點）。

## Risks / Trade-offs

- [實際文件的版面比合成樣本複雜（多欄混排、跨欄標題、側欄、浮動圖框）] → 第二階段以 conformance 腳本逐項核對樣本；之後有可分享的合成樣本再加頁。docling 的閱讀順序錯時，整頁解讀仍看得到頁面影像。
- [表頭的跨列格被判成單格] → 文字仍在，`header_rows` 由連續的表頭列決定；Densify 的「同上」處理不到這一格。
- [掃描頁慢（一般 2–17 秒一頁，滿載時 34 秒），整份文件逐頁序列化] → 100 頁的掃描檔約 10–30 分鐘；結果依頁快取，重跑不再付出。吞吐不夠時服務改成多行程。
- [服務常駐記憶體增加約 1–2 GB] → converter 延後載入；`<OCR_HOST>` 有 1 TB。
- [以副檔名分派] → 見第 2 點的 ponytail。
- [文字層亂碼的判斷只看 U+FFFD 與私用區] → 字型對應錯誤但仍是合法字元的情況偵測不到；之後可比對 OCR 結果。
- [pdfium 不是 thread-safe] → 第一版部署時，服務的文字層讀取（開檔、轉圖、畫面比較）在鎖外，docling 的轉換在鎖內；兩個 `/document` 同時進來時，正式服務在 libpdfium.so 裡 segfault，整個 OCR 服務消失，pptx 的 `/ocr`、`/table` 也跟著失敗（2026-12-08，兩次）。修法：
  - 服務端：文字層讀取與轉換放進同一把 `_table_lock`；文字層讀取另外持有 docling 自己的 `pypdfium2_lock`（docling 的 pdfium 後端每次呼叫都持有它；這把鎖不可重入，所以轉換前放開）。pdfium 的物件在鎖內關閉，不留給其他執行緒的垃圾回收。`/table` 走 docling 的影像後端，不經 pdfium；`/ocr` 不用 docling。
  - plugin 端：同一 project 的多份 PDF 在平台的執行緒池裡同時處理，碰 pdfium 的地方（開檔、切頁、轉圖、讀註解）都持模組內的一把鎖，送服務的部分不持鎖。
  - 並行測試：在試驗埠上以 16 個執行緒同時送 `/document`（文字版與掃描版的每一頁各重複 3 次）夾雜 `/ocr`、`/table`，跑數輪，確認服務不死、結果與逐一送出時相同。結果（2026-12-09）：舊版未重現崩潰：已載入模型時 16 執行緒跑 5 輪，冷啟動試 3 次（16、10、32 執行緒），服務都沒死、結果都相同。新版冷啟動 1 輪、已載入 2 輪（16 執行緒，每輪 66 件），不同 0、錯誤 0。正式服務部署後，`/ocr`、`/table` 共 62 項回應與部署前相同，`table_images` 120/122，PDF 合格核對通過，沒有新的 segfault。
    崩潰當時的觸發條件沒有找到；鎖從原理上排除了 pdfium 被同時呼叫的情況。
  - 服務崩潰時 plugin 的行為照第 9 點：每頁記 `pdf_page_not_parsed`（`RemoteDisconnected`、`Connection refused`），頁面影像照常產出。
  - 簡化（ponytail）：整個服務同時只有一頁在轉換；吞吐不夠時改成多行程。

## Migration Plan

1. `<OCR_HOST>` 更新 OCR 服務（加 `/document`），重啟；`/ocr`、`/table` 的回傳不變，既有快取有效。
2. 平台加 `formats` 與 `ctx.ocr.document`；`render`、`pptx` 的 manifest 加 `formats: ["pptx"]` 並升版（輸入指紋改變，已處理的 pptx 會重跑一次，結果相同、走快取）。
3. 安裝 `core.extract.pdf`。回復：移除這個 plugin；`formats` 對 pptx 沒有行為上的影響。

## Open Questions

- 跨頁表格要不要合併成一筆？（需要判斷「下一頁開頭的表是上一頁的延續」，並決定 locator 跨兩頁時怎麼表示）
- 標題層級要不要由編號（`1.1`）或字級推斷？
- PDF 的註解要不要擷取成 `visibility: retained`、`retained_as: comment`？
