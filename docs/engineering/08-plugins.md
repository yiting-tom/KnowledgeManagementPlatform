# general pipeline 的每個 plugin

- 這份文件回答：general pipeline 用到哪些 plugin，每一個怎麼運作。
- 給誰讀：想知道某一個 plugin 做什麼的人。只想看整體流程時，讀 [02-general-pipeline.md](02-general-pipeline.md)。
- 先讀：[01-overview.md](01-overview.md)。

## 1. 全貌

plugin 是 pipeline 的一個零件。它讀前一段的結果，做一件事，再交給下一段。每個 plugin 都可以單獨換掉，條件是輸出的格式不變。

general pipeline 用 19 個 plugin，分成五個階段。清單在 `samples/pipeline/run.py` 的 `PLUGINS`。最後的處理報告由平台自己產生。

```mermaid
flowchart LR
  F[檔案] --> E[Extract<br/>讀成元素<br/>13 個 plugin]
  E --> D[Densify<br/>拆成事實<br/>2 個]
  D --> C[Cluster<br/>分主題<br/>1 個]
  C --> S[Synthesize<br/>寫重點<br/>1 個]
  S --> O[Compose<br/>排成 part<br/>2 個]
```

| 階段 | plugin | 做什麼 | 呼叫的服務 |
|---|---|---|---|
| Extract | [`core.extract.pptx`](#core-extract-pptx) | 拆開投影片：文字、表格、圖表、圖片 | 無 |
| Extract | [`core.extract.pdf`](#core-extract-pdf) | 把 PDF 的每一頁拆成文字、表格、圖片 | OCR 服務 |
| Extract | [`core.extract.text`](#core-extract-text) | 把純文字與 Markdown 切成頁 | 無 |
| Extract | [`core.extract.image`](#core-extract-image) | 把單獨上傳的影像整理成標準圖片 | 無 |
| Extract | [`core.extract.sheet`](#core-extract-sheet) | 把試算表拆成一張張有表頭的表 | 無 |
| Extract | [`core.extract.aas`](#core-extract-aas) | 把 AAS 的 JSON 拆成元素表與語意表 | 無 |
| Extract | [`core.extract.ocr`](#core-extract-ocr) | 讀出圖片上的字 | OCR 服務 |
| Extract | [`core.extract.figure_type`](#core-extract-figure-type) | 判斷圖片是哪一種 | 視覺 model |
| Extract | [`core.extract.figure`](#core-extract-figure) | 把圖片寫成描述，並核對數字 | 視覺 model |
| Extract | [`core.extract.table_image`](#core-extract-table-image) | 把貼成圖片的表格還原成表格 | OCR 服務 |
| Extract | [`core.extract.blocks`](#core-extract-blocks) | 找出元素之間的關係，例如流程 | 無 |
| Extract | [`core.extract.render`](#core-extract-render) | 把投影片轉成頁面影像 | 無 |
| Extract | [`core.extract.marks`](#core-extract-marks) | 讀簡報上的圈、框、箭頭、勾選與燈號 | 視覺 model（少數頁） |
| Densify | [`core.densify.basic`](#core-densify-basic) | 把一頁的元素合成一筆文字 | 無 |
| Densify | [`core.densify.facts`](#core-densify-facts) | 拆成一句一件事的事實，並核對 | LLM |
| Cluster | [`core.cluster.topics`](#core-cluster-topics) | 把講同一個對象的事實放在一起 | LLM、embedding |
| Synthesize | [`core.synthesize.topics`](#core-synthesize-topics) | 替每個主題寫摘要、重點與衝突 | LLM |
| Compose | [`core.compose.knowledge`](#core-compose-knowledge) | 把主題、知識、依據排成三個 part | 無 |
| Compose | [`core.compose.sheets`](#core-compose-sheets) | 把資料清單變成可以查的表 | 無 |
| Compose | [`core.platform.report`](#core-platform-report) | 列出每個檔處理得怎麼樣（平台內建，不是 plugin） | 無 |

- LLM 與視覺 model 會自己產生文字，所以可能寫錯。它們寫的事實、圖片描述與知識，都由程式再核對數字與代號。圖片分類沒有核對。
- 上表寫「無」的，都由程式計算，不問任何 model。

每一節的順序相同：解決什麼問題、讀什麼與寫什麼、怎麼運作、例子、出錯時、主要設定、限制。讀表時需要兩個詞：

- **check**：plugin 留下的檢查紀錄。級別是 info、warning、error。
- **型別**：一筆紀錄的格式名稱，例如 `core/unit.fact@0`。欄位見 [06-data-model.md](06-data-model.md) 第 3 節。

例子的檔案 A、B、C 與機台 EX-07 都是合成的，見 [02](02-general-pipeline.md) 第 1.3 節。寫「示意」的內容不是實際跑出來的結果。

## 2. Extract：把檔案讀成元素

Extract 有 13 個 plugin，分成四類：

- **解析檔案**（6 個）：`core.extract.pptx`、`pdf`、`text`、`image`、`sheet`、`aas`。每個 plugin 認領幾種副檔名，把檔案拆成元素，例如文字、表格、圖片。
- **讀圖片**（4 個）：`core.extract.ocr`、`figure_type`、`figure`、`table_image`。它們讀前一類輸出的圖片，把圖片變成文字或表格。它們不管圖片來自哪種檔案。
- **合併結果**（1 個）：`core.extract.blocks`。它依位置與連接線，算出元素之間的關係。
- **看投影片的畫面**（2 個）：`core.extract.render`、`marks`。前者轉出頁面影像，後者讀圈、框、箭頭、勾選與燈號。

下面各節共用這幾個規則：

- `payload` 只寫內容。頁碼與座標寫在 `locator`。兩者的完整欄位見 [06-data-model.md](06-data-model.md) 第 2.2 與 3.3 節。
- 檔案不合格時，解析檔案的 plugin 丟出拒收代碼。那份文件的狀態是失敗，沒有輸出。代碼的完整清單見 [02-general-pipeline.md](02-general-pipeline.md) 第 3.8 節。
- 外部服務斷線時，平台不提交結果，那份文件維持待處理。見 [02](02-general-pipeline.md) 第 9 節。
- 例子用 [02](02-general-pipeline.md) 第 1.3 節的檔案 A、B、C 與機台 EX-07。

<a id="core-extract-pptx"></a>

### core.extract.pptx：把投影片拆成文字、表格、圖表和圖片

**一句話**：它讀出讀者在投影片上看得到的內容，並記下每個元素的位置。沒有它，簡報就沒有任何內容進入 pipeline。

| 項目 | 值 |
|---|---|
| 讀的檔案 | `pptx`、`ppt` |
| 讀什麼 | `core/source@1`、`core/node.page_image@0`（選配，見步驟 5） |
| 寫什麼 | `core/node.text@0`、`table`、`chart`、`picture`、`container`、`pptx/connector@0`、`pptx/shape@0` |
| 處理範圍 | 一份文件 |
| 呼叫的服務 | 無。`ppt` 與 EMF、WMF 圖片要用本機的 LibreOffice |
| 可以關掉 | 不可以 |

**怎麼運作**

```mermaid
flowchart LR
  A[檢查檔案] --> B[收集圖形<br/>母片、版面配置、投影片]
  B --> C{讀者看得到？}
  C -- 否 --> D[不輸出，記 info]
  C -- 是 --> E[依種類讀出<br/>文字、表格、圖表、圖片、線條]
  E --> F[依位置排序]
  F --> G[合併重複的範本內容]
```

1. **檢查並開檔。** 檔頭是舊版 Office 時，先用 LibreOffice 轉成 pptx。接著檢查大小、加密、檔頭與 zip 的上限，再開檔。
2. **收集圖形。** 每張投影片的圖形由下到上疊三層：母片、版面配置、投影片本身。群組內的圖形換算成投影片上的位置。
3. **去掉看不到的圖形。** 有三種：標為隱藏、在畫布外、被上層不透明的矩形或圖片完全蓋住。
4. **讀文字。** 一個段落是一筆 `text`。`role` 由版位與項目符號決定，例如 `title`、`list_item`、`body`。上下標、刪除線、連結，以及和主要樣式不同的顏色與粗體，寫進 `spans`。
5. **讀表格與圖表。**
   - 原生表格逐格讀，合併的儲存格只在起點出現一次。
   - 內嵌的 xlsx 只讀簡報上顯示的範圍，值取顯示的寫法。
   - 圖表讀出種類、標題、座標軸與每個資料點。
   - 有頁面影像時，程式用它補上檔案沒寫明的底色，並修正格線的位置。
6. **讀圖片。** 程式套用裁切、翻轉與旋轉，塗掉被蓋住的部分，所以存下的是讀者看到的樣子。圖片落在表格裡時，`cell` 記下它在哪一格，以及那一格的列首與表頭。
7. **讀線條與圖形。** 連接線記下兩端的圖形與方向。沒有文字的框線與色塊記成 `pptx/shape`，並記下填滿的顏色，佈景主題的顏色也算。一組大小相近的文字方塊中，底色和多數不同的那一個，`text` 會帶 `fill`。這兩種型別只給 Extract 階段讀。
8. **排序並合併。** 元素由上到下、由左到右排，備忘稿放最後。同樣的母片內容在整份文件只留一筆，`support` 列出它出現的每一頁。

隱藏的投影片與備忘稿照常讀出。它們帶 `visibility: retained`，後面的階段看得出這些內容不在畫面上。

**例子**：A 第 3 頁有一張折線圖和一段備忘稿。程式輸出：

```json
{"type": "core/node.chart@0",
 "payload": {"origin": "native", "kind": "line_markers",
             "series": [{"name": "缺陷數", "points": [{"category": "W41", "y": 58.0}, {"category": "W42", "y": 23.0}]}]},
 "locator": {"page": 3, "kind": "slide", "region": [0.06, 0.2, 0.705, 0.9067], "anchor": "shape:4", "order": 3}}
{"type": "core/node.text@0",
 "payload": {"origin": "native", "visibility": "retained", "retained_as": "notes", "role": "note",
             "text": "W41 的 58 是近一年最高值。W42 的資料只含更換後的三天。"},
 "locator": {"page": 3, "kind": "slide", "anchor": "notes", "order": 7}}
```

圖表原有的其他週次在這裡省略。圖表的值直接取自檔案，所以不必看圖估讀。

**出錯時**

| 情況 | 代碼 | 結果 |
|---|---|---|
| 檔案不合格 | `encrypted`、`format_mismatch`、`too_large`、`zip_limits`、`corrupt_file` | 整份文件失敗 |
| `ppt` 無法轉檔 | `converter_missing`、`conversion_timeout`、`conversion_failed` | 整份文件失敗 |
| 有看不到的內容 | `excluded_hidden`、`excluded_off_canvas`、`excluded_occluded`（info） | 不輸出，寫出頁次與個數 |
| 有讀不到的內容 | `unsupported_smartart`、`unsupported_embedded`、`unsupported_graphic`、`unsupported_image`、`unsupported_animation`、`unsupported_comment`、`unsupported_equation`（warning） | 其他內容照常輸出 |
| 內容被蓋住一部分 | `partly_occluded`（warning） | 照常輸出 |

**主要設定**：沒有設定。

**限制**

- 圖形的遮蓋只認檔案裡寫明的實心填滿。由佈景主題給的填滿不算，所以可能輸出讀者看不到的內容。
- 沒有頁面影像時，表格只讀得到檔案裡寫明的底色色碼。沒有 LibreOffice，或 `core.extract.render` 關掉時就是這樣。
- 旋轉過的群組，成員的位置照沒有旋轉計算，並記 warning `group_rotated`。
- 作者沒有用標題版位時，程式不會標出 `title`。A 就是這種簡報，頁首「摘要」的 `role` 是 `body`。

程式：[plugins/extract_pptx/__init__.py](../../plugins/extract_pptx/__init__.py)。

<a id="core-extract-pdf"></a>

### core.extract.pdf：把 PDF 的每一頁拆成文字、表格和圖片

**一句話**：PDF 只記錄字畫在哪裡，不記錄哪些字是一段、哪裡是表格。這個 plugin 請 OCR 服務判斷版面，再轉成和投影片相同的元素。沒有它，PDF 就無法進入 pipeline。

| 項目 | 值 |
|---|---|
| 讀的檔案 | `pdf` |
| 讀什麼 | `core/source@1` |
| 寫什麼 | `core/node.container@0`、`page_image`、`text`、`table`、`picture` |
| 處理範圍 | 一份文件。各頁分開送出，可以同時處理 |
| 呼叫的服務 | OCR 服務的 `/document` |
| 可以關掉 | 不可以 |

**怎麼運作**

1. 開檔。只有權限密碼的檔照常處理，並記 info `pdf_permissions_only`。
2. 把每一頁存成單頁的 PDF。程式把檔案裡隨機的識別碼歸零，所以同一頁每次都命中快取。
3. 把每頁送到 OCR 服務。服務依閱讀順序傳回元素。一頁沒有可用的文字層時，服務改用 OCR 讀整頁。
4. 在本機把每頁轉成影像，存成 `page_image`。
5. 逐一轉換元素：
   - 文字依服務的標籤給 `role`，例如標題是 `heading`，頁首是 `header`。
   - 表格補上表頭與可讀文字，做法和其他格式相同。
   - 圖片、圖表、公式從解析度較高的轉圖裁下，存成 `picture`，交給讀圖片的 plugin。
6. 文字層裡讀者看不到的字不輸出，記 info `excluded_invisible`。

文字取自文字層時，`origin` 是 `native`。文字由 OCR 讀出時，`origin` 是 `ocr`。

**例子（示意）**：A 匯出成 PDF，第 9 頁有一張後續行動的表。服務傳回一個 `table` 元素。程式輸出：

```json
{"type": "core/node.table@0",
 "payload": {"origin": "native", "rows": 4, "cols": 3, "header_rows": 1,
             "text": "項目: O-ring 更換週期由 6 個月縮短為 4 個月 | 負責單位: … | 期限: …"},
 "locator": {"page": 9, "kind": "page", "order": 2, "anchor": "#/tables/0"}}
```

同一頁若是掃描檔，內容的格式相同，但 `origin` 是 `ocr`。

**出錯時**

| 情況 | 代碼 | 結果 |
|---|---|---|
| 要密碼才能開 | `encrypted`，說明寫 `pdf_password` 或 `pdf_security_unsupported` | 整份文件失敗 |
| 檔案打不開或是空的 | `corrupt_file` | 整份文件失敗 |
| 檔案超過 100 MB | `too_large` | 開檔前就拒收，整份文件失敗 |
| 服務拒絕某一頁 | `pdf_page_not_parsed`（warning） | 那一頁只有 `container` 與 `page_image`，其他頁照常 |
| 頁上有註解 | `unsupported_comment`（warning） | 註解不輸出 |

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `scale` | 1.5 | 頁面影像的倍率，以 72 dpi 為 1 |
| `picture_scale` | 3 | 裁圖用的倍率。調高時圖中的小字較清楚，圖也較大 |
| `engine` | 見 `defaults.yaml` | 引擎名稱，要和 OCR 服務一致。改名時 manifest 的 `models` 也要改 |

**限制**

- PDF 裡的圖表沒有資料，只能當成圖片判讀。
- 跨頁的表格每頁一筆，程式不合併。
- 頁數沒有上限。
- 引擎名稱和服務不一致時，整份文件失敗，錯誤寫明兩邊的名稱。

程式：[plugins/extract_pdf/__init__.py](../../plugins/extract_pdf/__init__.py)。服務的維護見 [05-operate-and-test.md](05-operate-and-test.md) 第 8.1 節。

<a id="core-extract-text"></a>

### core.extract.text：把純文字和 Markdown 切成大小適中的頁

**一句話**：文字檔沒有頁。這個 plugin 依標題與大小切出頁，讓後面的階段一次讀一小段。沒有它，一份長文件會變成一個太大的提示。

| 項目 | 值 |
|---|---|
| 讀的檔案 | `txt`、`md` |
| 讀什麼 | `core/source@1` |
| 寫什麼 | `core/node.container@0`、`text`、`table`、`picture` |
| 處理範圍 | 一份文件 |
| 呼叫的服務 | 無 |
| 可以關掉 | 不可以 |

**怎麼運作**

1. **解碼。** 先看檔頭的 BOM。沒有 BOM 時，依設定的 `encodings` 逐一嚴格解碼。內容像簡體中文時跳過 cp950，避免解出亂碼。
2. **整理。** 統一換行，並移除控制字元。
3. **切成區塊。** txt 以空行分段。md 解析成標題、段落、清單、程式碼與表格。front matter、註腳與數學式保留原文。
4. **切開太長的段落。** 超過 `node_max` 時切開。切點依序是空行、換行、句末、標點或空白。都沒有時才硬切，而且避開數字與它的單位。
5. **切頁。** md 在第 1 與第 2 層標題切。txt 只在換頁字元強制切。
6. **調整大小。** 同一個父標題下相鄰的小段合併到 `page_target`。超過 `page_max` 的段平均切開。表格跨頁時，每一頁都重複表頭。
7. **寫出頁首。** 有標題時，每頁第一筆是標題路徑，例如「EX-07 處理紀錄 > 更換週期」。它由程式產生，`origin` 是 `program`。頁的第一筆已經是同樣的標題時不重複寫。

大小以估計 token 計算：中日韓字一個算 1，其他字元一個算 0.5。

程式不連線，也不讀別的檔。md 的圖片只留替代文字。內嵌在 md 裡的 PNG、JPEG、WebP（`data:` 網址，10 MB 以內）會輸出成 `picture`。

**例子（示意）**：一份 `ex07.md`：

```text
# EX-07 處理紀錄

## 更換週期

O-ring 更換週期由 6 個月縮短為 4 個月。

## 結果

良率回到 95.8%。
```

兩個小節都很短，所以合併成一頁。頁的標題是「EX-07 處理紀錄（更換週期 至 結果）」。其中一筆是：

```json
{"type": "core/node.text@0",
 "payload": {"origin": "native", "role": "body", "text": "O-ring 更換週期由 6 個月縮短為 4 個月。"},
 "locator": {"page": 1, "kind": "document", "label": "第 1 行起", "order": 4,
             "anchor": "line:5-5 §EX-07 處理紀錄 > 更換週期"}}
```

這裡的 `page` 是頁首在全文的字元位置，不是第幾頁。它只用來排序與分組。給人看的位置是 `label`。

**出錯時**

| 情況 | 代碼 | 結果 |
|---|---|---|
| 沒有可讀的文字 | `empty_file` | 整份文件失敗 |
| 猜不出編碼 | `text_encoding_unknown` | 同上。建議以 UTF-8 另存 |
| 內容其實是別的格式 | `format_mismatch` | 同上 |
| 檔案太大、頁數太多 | `too_large`、`too_many_pages` | 同上 |
| 設定改成截斷，而且頁數超過 | `text_truncated`（warning） | 只有前面的頁 |
| md 引用了圖片 | `image_reference_not_loaded`（info） | 只留替代文字 |

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `page_target` | 1000 | 小段合併到這個大小 |
| `page_max` | 1500 | 一頁的上限 |
| `node_max` | 500 | 一筆文字的上限 |
| `max_pages`、`on_limit` | 500、`reject` | 頁數上限。超過時拒收，或以 `truncate` 只處理前面的頁 |
| `encodings` | `utf-8`、`cp950` | 沒有 BOM 時嘗試的編碼與順序 |

**限制**

- 表格的一列超過 `page_max` 時不切開，記 info `block_over_page_max`。
- md 的段落被切成數筆時，連結的網址不輸出。文字仍在。
- 註腳只認定義的那一行。後面縮排的續行當成一般段落。
- md 要整份解析後才知道頁數，所以很大的檔會用掉很多記憶體。

程式：[plugins/extract_text/__init__.py](../../plugins/extract_text/__init__.py)。

<a id="core-extract-image"></a>

### core.extract.image：把單獨上傳的影像整理成標準的圖片

**一句話**：影像檔的方向、色彩、大小與格式都不同。這個 plugin 把它們轉成同一種 PNG，讓後面的 plugin 直接讀。它本身不讀圖中的內容，只有 SVG 的文字例外。沒有它，手機截圖與掃描檔就不能上傳。

| 項目 | 值 |
|---|---|
| 讀的檔案 | `png`、`jpg`、`jpeg`、`webp`、`tif`、`tiff`、`svg` |
| 讀什麼 | `core/source@1` |
| 寫什麼 | `core/node.container@0`、`page_image`、`picture`、`text`（只有 SVG） |
| 處理範圍 | 一份文件 |
| 呼叫的服務 | 無。SVG 用本機的 `resvg_py`，沒有時用 LibreOffice |
| 可以關掉 | 不可以 |

**怎麼運作**

1. **開檔並檢查。** 解碼之前先比對像素數，避免一個小檔展開成巨大的影像。
2. **正規化。** 轉正方向，色彩轉成 sRGB，透明的部分疊上白底或黑底。存檔時不帶 EXIF，所以拍攝位置等資訊不會留下。
3. **縮小。** 任一邊超過 `max_side` 時等比例縮小。
4. **切長擷圖。** 長邊超過短邊的 3 倍時，切成互相重疊的片。每片是一筆 `picture`，寬度不變，所以字不會縮到讀不到。
5. **輸出。** 每頁有一筆 `container`、一筆整張的 `page_image`，以及一筆以上的 `picture`。多頁 TIFF 的每個 frame 是一頁。

SVG 多了前置的步驟：先移除 script 與外部參照，再把文字直接讀成 `text`，最後轉成點陣圖。轉圖失敗時，文字仍然輸出。

`picture` 帶 `standalone: true`，表示它沒有周圍的文字。圖片分類與圖片描述會換用另一組說明。

**例子（示意）**：一張 1080×6000 的 EX-07 警報清單長擷圖切成 4 片。第 2 片是：

```json
{"type": "core/node.picture@0",
 "payload": {"origin": "native", "asset": "assets/…", "media_type": "image/png", "standalone": true},
 "locator": {"page": 1, "kind": "page", "label": "影像", "region": [0, 0.2253, 1, 0.5493],
             "order": 2, "anchor": "tile:2/4 y:1352-3296"}}
```

第 1 片到像素 1944 為止，所以兩片重疊 592 像素。`region` 的值在這裡取 4 位小數。Densify 讀 OCR 文字時，重疊區的每一行只算給一片。

**出錯時**

| 情況 | 代碼 | 結果 |
|---|---|---|
| 檔案損壞或不是影像 | `corrupt_file`、`format_mismatch`、`empty_file` | 整份文件失敗 |
| 影像或檔案太大 | `image_too_large`、`too_large` | 同上 |
| TIFF 的 frame 太多 | `too_many_pages` | 同上。`on_limit: truncate` 時記 `pages_truncated` |
| 色彩模式無法轉換 | `image_mode_unsupported` | 整份文件失敗 |
| 短邊太小 | `image_too_small`（warning） | 只有 `container`，沒有圖片 |
| SVG 轉圖失敗、空白或缺字型 | `svg_render_failed`、`svg_render_empty`、`svg_font_missing`（warning） | 文字仍輸出 |

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `max_side` | 8000 | 邊長的上限，單位是像素 |
| `tile_aspect` | 3 | 長寬比超過它時切片 |
| `tile_height`、`tile_overlap` | 1.8、0.1 | 每片的長度是短邊的幾倍，以及最少重疊的比例 |
| `max_pages`、`on_limit` | 200、`reject` | TIFF 的 frame 上限與超過時的做法 |
| `min_side` | 16 | 短邊小於它時不輸出圖片 |

**限制**

- 動畫只取第一格。
- 短邊超過約 4,444 像素的長擷圖，切片後仍會縮小。
- SVG 的安全規則會移除外部圖片，所以轉出的圖可能缺內容。代碼是 info `svg_external_removed`。

程式：[plugins/extract_image/__init__.py](../../plugins/extract_image/__init__.py)。影像的轉換在 [images.py](../../packages/kmp-sdk/src/kmp/images.py)。

<a id="core-extract-sheet"></a>

### core.extract.sheet：把試算表拆成一張張有表頭的表

**一句話**：一個 sheet 裡可能有好幾張表，也可能混著說明文字、圖表和隱藏的列。這個 plugin 找出每張表的範圍與表頭，並判斷它是清單還是報表。沒有它，數字就失去欄名，沒有人知道 5.9 是什麼。

| 項目 | 值 |
|---|---|
| 讀的檔案 | `csv`、`xlsx`、`xlsm`、`xls` |
| 讀什麼 | `core/source@1` |
| 寫什麼 | `core/node.container@0`、`text`、`table`、`chart`、`picture` |
| 處理範圍 | 一份文件 |
| 呼叫的服務 | 無。`xls` 與 EMF、WMF 圖片要用本機的 LibreOffice |
| 可以關掉 | 不可以 |

**xlsx 怎麼運作**

```mermaid
flowchart LR
  A[開檔前檢查<br/>大小、cell 數] --> B[略過隱藏的<br/>sheet、列、欄]
  B --> C[找出每張表的範圍]
  C --> D[找表頭]
  D --> E{清單或報表？}
  E -- 清單 --> F[layout: list<br/>用 select 查列]
  E -- 報表 --> G[layout: report<br/>一列一筆事實]
```

1. **開檔前檢查。** 程式先掃過檔案內的 XML，計算 cell 數。超過上限就拒收，不會先把整個檔讀進記憶體。`xls` 先轉成 xlsx。
2. **逐個 sheet 讀。** 一個 sheet 是一頁。隱藏的 sheet、列、欄預設不輸出，只記數量與位置。
3. **讀每個 cell。** `text` 是畫面上的寫法，`value` 是原始的值，公式另存在 `formula`。程式取檔案存的計算結果，不重算。
4. **找出每張表。** Excel 的 Table 物件各是一張表。其他 cell 以相連的區塊分開。上下只隔一列空白、欄相同，而且下方第一列有非文字的值時，併成一張。只有一列的區塊當成文字。
5. **找表頭。** 有凍結窗格時以它為準。否則從頂端找連續都是文字的列，最多 4 列。找不到時用第一列，記 info `header_guessed`。
6. **判斷清單或報表。** 結果寫在 `layout`，理由寫在 info `table_layout`。規則見 [02](02-general-pipeline.md) 第 3.3 節。
7. **讀其他物件。** 圖表讀出數值。圖片落在表格裡時，帶上那一格的列首與表頭。註解輸出內文，不輸出作者。

**csv 的不同處**

1. 判斷編碼，做法和 `core.extract.text` 相同。
2. 判斷分隔符號。候選是逗號、分號、Tab、`|`，選各列欄數最一致的。
3. 表頭之前的說明列輸出成文字，記 info `csv_preamble`。
4. 整個檔是一張表，sheet 名稱是 `CSV`，`layout` 固定是 `list`。要改成報表時用 `layout_overrides`。

**例子**：C 只有 6 列，少於清單要的 20 列，所以判成報表。

```json
{"type": "core/node.table@0",
 "payload": {"origin": "native", "rows": 7, "cols": 4, "header_rows": 1, "layout": "report",
             "cells": [{"row": 0, "col": 2, "text": "使用月數", "value": "使用月數", "header": true},
                       {"row": 1, "col": 0, "text": "2026/5/8（2026-05-08）", "value": "2026-05-08", "date": true},
                       {"row": 1, "col": 2, "text": "5.9 個月", "value": 5.9}]},
 "locator": {"page": 1, "kind": "sheet", "label": "sheet「更換紀錄」", "order": 2,
             "anchor": "sheet:更換紀錄", "range": "A1:D7"}}
```

`cells` 只列出 3 格。sheet 名稱與 cell 的格式是本文假設的。日期後面加上固定的寫法，讓不同檔案的日期可以比對。

**出錯時**

| 情況 | 代碼 | 結果 |
|---|---|---|
| 檔案不合格 | `encrypted`、`strict_ooxml`、`xml_dtd`、`format_mismatch`、`corrupt_file`、`empty_file` | 整份文件失敗 |
| 超過上限 | `too_many_cells`、`too_many_rows`、`too_many_cols` | 同上 |
| 列或欄超過，而且設定改成截斷 | `sheet_truncated`（warning） | 只有前面的部分。清單截斷列時，表裡寫 `total_rows`，頁上加註 |
| 報表的列太多 | `large_report`（warning） | 照常輸出 |
| 公式沒有存計算結果 | `formula_without_cache`（info） | `text` 是空的，`value` 是 null |
| `xls` 有公式 | `legacy_recalculated`（warning） | LibreOffice 重算過，值可能和原檔不同 |
| 有讀不到的物件 | `unsupported_smartart`、`unsupported_embedded`、`unsupported_chartex` 等（warning） | 其他內容照常 |

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `layout_overrides` | 空 | 依檔名與 sheet 名稱指定 `list` 或 `report` |
| `hidden` | `exclude` | `include` 時輸出隱藏的內容並標記 |
| `comments` | `include` | `exclude` 時不輸出註解 |
| `list_max_rows`、`max_cols` | 200000、256 | 清單的列數與表的欄數上限 |
| `on_limit` | `reject` | 超過上面兩個上限時拒收，或以 `truncate` 只讀前面 |

**限制**

- xlsx 的底色與條件式格式不讀。條件式格式會記 info `conditional_format_ignored`。用顏色表示的狀態會遺失。
- 資料區有公式以 `SUM` 或 `SUBTOTAL` 開頭時，整張表判成報表，即使那一列不是總計。Table 物件不受影響。
- 少於 20 列的清單會判成報表，每列變成一筆事實。csv 與 Table 物件不受影響。
- pivot table 只讀畫面上的 cell。

程式：[plugins/extract_sheet/__init__.py](../../plugins/extract_sheet/__init__.py)。判斷規則在 [sheets.py](../../packages/kmp-sdk/src/kmp/sheets.py) 的 `judge`。

<a id="core-extract-aas"></a>

### core.extract.aas：把 AAS 的 JSON 拆成可以查的表

**一句話**：它把資產的每個屬性寫成一列，帶上值、單位、submodel 與資產。沒有它，AAS 的 JSON 不能上傳。

AAS（Asset Administration Shell）是描述一項資產的標準格式。submodel 是其中一組屬性，例如銘牌或技術資料。

| 項目 | 值 |
|---|---|
| 讀的檔案 | `json`，只限 AAS metamodel V3 |
| 寫的型別 | `core/node.container@0`、`core/node.text@0`（只有標題）、`core/node.table@0` |
| 處理單位 | 一份文件 |
| 可以關掉 | 可以，用 `enabled: False`（D295）。關掉後，這個 project 的 JSON 由自己的 Compose 直接讀，見 [03 第 9.7 節](03-write-a-pipeline.md) |

**接受與拒收**

- 接受 Environment，或只有一個 Submodel、一個 AAS、一個 ConceptDescription 的檔。
- 規格的 V3.0、V3.1、V3.2 都用同一套寬鬆的讀法。
- 拒收其他 JSON、V2 的結構、Value-only 的寫法。Value-only 沒有 `modelType`，和一般 JSON 分不出來。

**輸出的頁**

| 頁 | 表 | 一列是什麼 |
|---|---|---|
| AAS 總覽 | `assets` | 一個 AAS。有 `globalAssetId` 與資產種類 |
| | `assetIds` | 一個 `specificAssetId` |
| | `assetSubmodels` | 一個資產對一個 submodel。`status` 是 `missing` 時，submodel 不在檔內 |
| | `submodels` | 一個 submodel。有完整的 `id`、`semanticId`、版本 |
| AAS 語意 | `semantics` | 一個概念的一種語言。有名稱、說明、定義、單位。每張表最多 200 列 |
| submodel 的名稱 | 同頁名 | 一個元素。`idShort` 相同的 submodel 共用一張表 |

元素表的主要欄位：

- `asset`、`submodel`、`submodel id`：元素屬於誰。識別碼超過 30 字時，`submodel id` 只留尾段。完整的在 `submodels` 表。
- `parent1`、`parent2`…、`idShort`：以「.」相連就是官方的 idShortPath。清單的元素寫成 `清單[位置]`，位置從 0 起算。
- `value`：原字串。`007` 與 `1.10` 不變。
- `number`：同一個值的數字，給比較與排序用。
- `unit`：單位。`name <語言>`：每種語言一欄名稱。

**怎麼運作**

1. **解析。** 檢查大小與編碼。拒絕重複的 key、NaN、Infinity 與太深的巢狀。
2. **找語意。** 先看元素自己的資料規格，再看 `semanticId` 指到的 ConceptDescription。單位只有 `unitId` 時，找它指到的符號。找不到就留空。
3. **拆元素。** 每種 SubmodelElement 都有一列。Blob 只記大小與類型。File 只記路徑。qualifier、extension、`valueId` 各成一列，放在它們的元素之下。
4. **接資產。** 一個 submodel 屬於數個資產時，`asset` 欄列出全部。超過 30 字時只寫數量，例如 `40 assets`。這時查 `assetSubmodels`。
5. **排序。** 列依識別碼與路徑排序。檔內的順序改變時，紀錄的 id 不變。

**例子**（`samples/aas/pump-line.json`）：

```json
{"modelType": "Property", "idShort": "RatedVoltage", "valueType": "xs:int", "value": "400",
 "semanticId": {"type": "ExternalReference", "keys": [{"type": "GlobalReference", "value": "https://example.com/cd/RatedVoltage"}]}}
```

它在 `TechnicalData` 表的一列（只列有值的主要欄位）：

| asset | submodel | parent1 | idShort | name zh-TW | value | number | unit |
|---|---|---|---|---|---|---|---|
| P-101 | TechnicalData | Electrical | RatedVoltage | 額定電壓 | 400 | 400 | V |

取用方以 `select` 查，條件是 `asset = P-101` 與 `idshort = RatedVoltage`。rdb 的欄名都是小寫。

**出錯時**

| 情況 | 代碼 | 結果 |
|---|---|---|
| 不是 AAS | `json_not_aas` | 整份文件失敗。說明寫「只支援 AAS 的 JSON」與下一步。處理報告是 `failed`。這個檔不能取代舊版，人也不能用 `accept` 放行 |
| V2 的結構 | `aas_v2_unsupported` | 同上。建議先轉成 V3 |
| JSON 有問題 | `corrupt_file`、`json_duplicate_key`、`json_invalid_number`、`json_too_deep`、`aas_invalid` | 整份文件失敗 |
| 超過上限 | `too_large`、`too_many_elements`、`too_many_cells`、`too_much_text`、`too_many_tables`、`too_many_ids` | 同上。沒有截斷的選項 |
| 不認識的 modelType | `unknown_model_type`（warning） | 保留名稱與看得懂的值 |
| 參照的 submodel 不在檔內 | `submodel_missing`（warning） | 其他內容照常 |

其他代碼見 [06-data-model.md](06-data-model.md) 第 10.4 節。

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `max_bytes` | 104857600 | 檔案的大小。只能調低 |
| `max_elements` | 520000 | 元素表的列數 |
| `max_cells` | 6200000 | 全部表格的格數 |
| `max_text_bytes` | 60000000 | 全部表格的文字。每列重複的名稱都算 |
| `max_tables` | 500 | 元素表與 `semantics` 表的數量，在分表之前計算 |
| `max_ids` | 20000 | 一份檔的 AAS 加 submodel 的數量 |
| `max_depth` | 32 | 元素的巢狀深度 |

**元素表太大時**

一張元素表估計超過 130 MB 時，分成數張。單一檔案約 20 MB 以上才會發生。

- 表名前面加 `part001`、`part002`…。每張表的欄位相同。一張表一頁。
- 總覽的 `submodels` 與 `assetSubmodels` 表多一欄 `table`，寫每個 submodel 在哪一張。這一欄只在有分表時出現。
- 切點看內容，不看列號。改一個 submodel 時，通常只有一、兩張元素表改變。
- 處理報告有一筆 info `table_split`。

分成 K 張時，取用方要這樣查：

| 要查什麼 | 一張表 | K 張表 |
|---|---|---|
| 一項資產的屬性 | 1 次 | 2 次。先查 `assetSubmodels` 的 `table` 欄，再查那一張 |
| 全部設備的同一個屬性 | 1 次 | K 次，每張各查一次 |
| 全部設備的平均 | 1 次 | K 次。每張取 `sum` 與 `count`，再合併 |
| 全部設備的前 N 名 | 1 次 | K 次。每張取前 N 名，再合併 |

**限制**

- 元素表超過 200 列時，平台不逐列切成檢索段落。這時用 `select` 查值。名稱與定義仍搜尋得到。
- 值剛好是「-」、「N/A」、「無」時，rdb 存成 NULL。原文在頁單元的表格裡。
- 位置的 `row` 是輸出的表的列號，不是 JSON 的行號。用 `parent` 與 `idShort` 在原檔找元素。
- 上限是每個檔的，多份檔合計沒有上限。多份大檔放在同一個 project 時，發佈用的記憶體會加起來。量測見 [07-measurements.md](07-measurements.md) 第 3.8 節。
- 一格超過 1,500 字時分成數列，`part` 欄寫第幾段。
- 元素的 `category` 與 AAS 的縮圖不輸出。不認識的欄位也不輸出，而且沒有 check。
- 不檢查檔案是否完全合規格。

程式：[plugins/extract_aas/__init__.py](../../plugins/extract_aas/__init__.py)。選擇這種切法的理由見 `design-notes.html` 的 D289。

<a id="core-extract-ocr"></a>

### core.extract.ocr：讀出圖片上的字

**一句話**：它把圖片送到 OCR 服務，取回每一行字與位置。這份結果也是核對圖片描述的依據。沒有它，視覺 model 讀錯數字時，程式無從發現。

| 項目 | 值 |
|---|---|
| 讀什麼 | `core/node.picture@0`、`core/node.page_image@0` |
| 寫什麼 | `core/node.ocr@0` |
| 處理範圍 | 一份文件的全部圖片 |
| 呼叫的服務 | OCR 服務的 `/ocr` |
| 可以關掉 | 不可以。要停用時從 `run.py` 的 `PLUGINS` 拿掉 |

**怎麼運作**

1. 略過不用讀的圖：沒有可辨識的影像、短邊小於 `min_side`，以及單獨上傳影像的 `page_image`。最後一種的內容已在同一頁的 `picture` 裡。`page_images` 是 `false` 時，任何 `page_image` 都不送出（D267）。
2. 放大小圖。長邊不到 `enlarge_to` 時放大，最多 `enlarge_max` 倍。算出的倍數不到 1.25 時不放大。
3. 送到 OCR 服務，取回每行的文字、位置與信心值。
4. 每張圖寫一筆 `ocr`。`target` 是那張圖的 id。

**例子（示意）**：A 第 6 頁是監控畫面的截圖。OCR 讀到：

```json
{"type": "core/node.ocr@0",
 "payload": {"origin": "ocr", "target": "<圖片的 id>", "target_type": "picture",
             "lines": [{"text": "上限 85 mTorr", "bbox": [0.84, 0.23, 0.92, 0.26], "confidence": 0.98},
                       {"text": "92 mTorr", "bbox": [0.69, 0.67, 0.74, 0.70], "confidence": 0.99}],
             "text": "上限 85 mTorr\n92 mTorr"}}
```

`bbox` 是在圖片裡的比例，不是在投影片上的比例。

**出錯時**

| 情況 | 代碼 | 結果 |
|---|---|---|
| 服務拒絕這張圖（4xx，429 除外） | `ocr_failed`（warning） | 這張圖沒有 OCR，其他圖照常 |
| 有一行的信心值太低 | `ocr_low_confidence`（warning） | 文字照常輸出。每張圖最多一筆 |

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `min_side` | 16 | 短邊小於它的圖不送出，單位是像素 |
| `min_confidence` | 0.8 | 低於它時記 warning |
| `enlarge_to`、`enlarge_max` | 2000、3 | 放大的目標與最多倍數。`enlarge_max` 設 1 是不放大 |
| `page_images` | `true` | 整頁影像要不要送出。general pipeline 的 `run.py` 設成 `False` |

放大的依據見 [07-measurements.md](07-measurements.md) 第 3.5 節。

**限制**

- 它只讀字，不知道字之間的關係。例如它不知道 92 是哪一個時間的值。
- general pipeline 沒有 PDF 整頁的 OCR 紀錄。只有 `core.extract.page` 讀它，而預設沒有裝。加裝時，把 `page_images` 改成 `True`。掃描頁的文字由 `core.extract.pdf` 讀出，不受影響。
- 既有的 project 沿用原來的設定。要套用新設定時，執行 `run.py profile`，再執行 `run.py build`。

程式：[plugins/extract_ocr/__init__.py](../../plugins/extract_ocr/__init__.py)。

<a id="core-extract-figure-type"></a>

### core.extract.figure_type：判斷圖片是哪一種

**一句話**：流程圖要讀箭頭，長條圖要讀數值，商標不用讀。這個 plugin 先分類，後面才能用合適的提示詞。沒有它，每張圖都用同一個通用的提示詞，貼成圖片的表格也不會辨識。

| 項目 | 值 |
|---|---|
| 讀什麼 | `core/node.picture@0` |
| 寫什麼 | `core/node.figure_type@0` |
| 處理範圍 | 一份文件的全部圖片。每張圖問一次 |
| 呼叫的服務 | 視覺 model |
| 可以關掉 | 可以 |

**怎麼運作**

1. 略過不用分類的圖：沒有可讀的影像、面積小於頁面的 0.3%，或短邊小於 16 像素。單獨上傳的影像不看面積。
2. 組出提示詞，列出每個類型的名稱與說明。
3. 送出圖片與提示詞，請 model 只回答類型。
4. 在回覆裡找類型的名稱。找不到時用 `other`。

| 圖片來源 | 可以選的類型 |
|---|---|
| 簡報與文件裡的圖片 | `text`、`table`、`chart`、`flowchart`、`hierarchy`、`diagram`、`slide_screenshot`、`wafer_map`、`photo`、`logo`、`other` |
| 單獨上傳的影像 | 上面全部，加上 `screen`（應用程式畫面）與 `code`（程式碼畫面） |

**例子（示意）**：A 第 6 頁的監控畫面截圖有標題、圖表與表格。它在簡報裡，所以沒有 `screen` 可以選。

```json
{"type": "core/node.figure_type@0",
 "payload": {"origin": "model", "target": "<圖片的 id>", "figure_type": "slide_screenshot"}}
```

**出錯時**：這個 plugin 不記 check。回覆看不懂時，類型就是 `other`。plugin 執行失敗時，那份文件的圖片沒有類型。圖片描述照常執行，並改用 `other` 的提示詞。

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `types` | 見 `defaults.yaml` | 類型與說明。可以新增，但要保留 `other` |
| `min_area` | 0.003 | 圖片佔頁面的比例低於它時不分類 |
| `min_side` | 16 | 短邊小於它時不分類 |
| `classifier` | 見 `defaults.yaml` | 提示詞、回覆長度，以及 model 是否先推理 |

新增類型時，`core.extract.figure` 的 `types` 也要加同名的提示詞。

**限制**

- 程式不核對分類對不對。表格被分成別的類型時，就不會轉成表格。
- BMP 與 TIFF 圖片只做 OCR，不分類也不描述。單獨上傳的 TIFF 已轉成 PNG，不受影響。
- 提示詞只寫圖片的來源，例如「簡報中的圖片」，不寫領域（D269）。但類型清單有 `wafer_map`（晶圓圖），它只對半導體有用。

程式：[plugins/extract_figure_type/__init__.py](../../plugins/extract_figure_type/__init__.py)。

<a id="core-extract-figure"></a>

### core.extract.figure：把圖片寫成文字描述，並核對數字

**一句話**：OCR 只讀得到字。這個 plugin 請視覺 model 說明圖的意思，例如趨勢與流程，再用 OCR 核對 model 寫的數字。沒有它，圖片只剩零散的字。

| 項目 | 值 |
|---|---|
| 讀什麼 | `core/node.picture@0`、`ocr`、`figure_type`、`text`、`structure` |
| 寫什麼 | `core/node.figure@0` |
| 處理範圍 | 一份文件的全部圖片 |
| 呼叫的服務 | 視覺 model |
| 可以關掉 | 可以 |

**怎麼運作**

1. **選提示詞。** 依圖片的類型選。沒有對應的類型時用 `other`。類型 `logo` 不描述。太小的圖也不描述，門檻和圖片分類相同。
2. **準備上下文。** 有值的才放進提示詞：
   - 頁標題。沒有標題版位時，取頁上最高的一段文字。
   - 離圖片最近的 3 段文字。
   - 圖片所在儲存格的列首與表頭。
   - OCR 讀到的字。
   - 已判斷意義的標示（取自 `structure`）。預設的 pipeline 沒有 plugin 產生這項。
3. **加上數值的規則。** 圖上印著的數字照抄。從圖形估讀的數字前面加「≈」。這條規則寫在程式裡，改提示詞不會把它弄掉。
4. **詢問 model。** 回覆是「看不到圖片」這類句子時，不讀快取再問，最多 2 次。
5. **核對兩個方向。**
   - OCR 讀到的數字與英數詞，描述裡要有。比對英數詞時不計空白、連字號與底線，所以 `chamberleak` 對得上 `chamber leak`。
   - 描述裡的數字與代號，OCR 要讀得到，或標了「≈」。
6. **重問一次。** 兩個方向的問題合併成同一次重問，並列出缺少的與沒有依據的值。
7. **留下較好的一次。** 程式數兩次描述的「漏字加沒有依據的數值」。第二次比較少時留第二次。一樣多或比較多時留第一次（D268）。
8. **寫出描述。** 留下的描述裡，仍沒有依據的值不刪除，列在 `unsupported`。Densify 不拿這些值當依據。

**例子（示意）**：A 第 6 頁的截圖寫著量測值 92 mTorr。model 第一次寫成 95。

1. OCR 有 92，描述沒有。描述有 95，OCR 沒有。
2. 程式把兩個問題一起列出，請 model 重看圖。
3. model 改寫成 92 時，核對通過，沒有 warning。
4. model 仍保留 95 時，輸出如下，並記 `figure_number_unsupported`：

```json
{"type": "core/node.figure@0",
 "payload": {"origin": "model", "target": "<圖片的 id>", "figure_type": "slide_screenshot",
             "text": "腔體壓力在 14:32 達 95 mTorr，上限 85 mTorr。…", "unsupported": ["95"]}}
```

**出錯時**

| 情況 | 代碼 | 結果 |
|---|---|---|
| model 一直回答看不到圖片 | `figure_not_seen`（error） | 這張圖沒有描述。這個 error 會擋住新版自動取代舊版 |
| OCR 讀到的值仍沒有寫進描述 | `ocr_not_covered`（warning） | 描述保留 |
| 描述的值沒有依據 | `figure_number_unsupported`（warning） | 描述保留，值列在 `unsupported` |
| 圖表的描述有數值，但重問後仍沒有名稱 | `figure_values_unpaired`（warning） | 描述保留。Densify 不配對這些值（D282） |
| 這張圖沒有 OCR | `figure_without_ocr`（warning） | 照常描述。描述裡沒標「≈」的值都算沒有依據 |

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `types` | 見 `defaults.yaml` | 每個類型的提示詞、回覆長度、是否略過（`skip`） |
| `nearby` | 3 | 帶入幾段附近的文字 |
| `retries` | 2 | 「看不到圖片」時最多再問幾次 |
| `min_confidence` | 0.8 | OCR 的信心值低於它的行，不要求描述一定要寫 |
| `reasoning` | false | model 是否先推理。開啟後較慢，也要調高 `max_tokens` |

**限制**

- 核對只看數字與英數詞有沒有出現。關係寫錯、中文寫錯都查不出來。
- 標了「≈」的值不核對，所以估錯也會通過。
- OCR 讀錯時，正確的描述也可能被標成沒有依據。
- 試算表與 Markdown 的元素沒有頁面座標，所以它們的圖片沒有頁標題與附近文字可以參考。

程式：[plugins/extract_figure/__init__.py](../../plugins/extract_figure/__init__.py)。

<a id="core-extract-table-image"></a>

### core.extract.table_image：把貼成圖片的表格還原成表格

**一句話**：有人把 Excel 的截圖貼進簡報。這個 plugin 把截圖還原成有列有欄的表。沒有它，這種表只剩一段描述，不能逐列變成事實。

| 項目 | 值 |
|---|---|
| 讀什麼 | `core/node.picture@0`、`core/node.figure_type@0`、`core/node.ocr@0` |
| 寫什麼 | `core/node.table@0` |
| 處理範圍 | 一份文件中類型是 `table` 的圖片 |
| 呼叫的服務 | OCR 服務的 `/table`。它不用生成式 model |
| 可以關掉 | 可以 |

**怎麼運作**

1. 挑出類型是 `table` 的圖片。
2. 送到 OCR 服務。服務傳回圖中每張表的列、欄、儲存格文字與底色。一張圖可以有數張表。
3. 找出表頭。服務沒有標出時，用第一列。
4. 只保留有意義的底色。白、灰與隔列變色不記。
5. 核對有沒有漏字。落在表格範圍內的 OCR 文字，都要出現在表格裡。
6. 寫成 `table`，`origin` 是 `ocr`。位置換算到原來的頁上。

**例子（示意）**：有人把 C 的更換紀錄截圖貼進簡報：

```json
{"type": "core/node.table@0",
 "payload": {"origin": "ocr", "rows": 7, "cols": 4, "header_rows": 1,
             "text": "日期: 2026/5/8 | 機台: EX-07 | 使用月數: 5.9 個月 | 漏率: 8.2\n…"}}
```

格式和原生表格相同，所以 Densify 用同樣的方法逐列拆成事實。`origin` 讓讀者知道這些字由 OCR 讀出。

**出錯時**

| 情況 | 代碼 | 結果 |
|---|---|---|
| 服務找不到表格 | `table_not_read`（warning） | 沒有表格。圖片描述與 OCR 仍在 |
| 有 OCR 文字不在表格裡 | `table_ocr_not_covered`（warning） | 表格照常輸出，要由人確認 |
| 服務拒絕某張圖（4xx，429 除外） | `table_failed`（warning） | 只略過這張圖，其他圖照常。服務修好後不會自動重跑 |

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `types` | `[table]` | 哪些類型的圖片要辨識 |
| `min_confidence` | 0.8 | OCR 信心值低於它的行不列入漏字的核對 |
| `engine` | 見 `defaults.yaml` | 引擎名稱，要和 OCR 服務一致 |

**限制**

- 它依賴圖片分類。關掉 `core.extract.figure_type` 時，它沒有圖片可以處理。
- 整張畫面的截圖裡有一張小表時，圖片的類型不是 `table`，所以不會辨識。A 第 6 頁就可能是這種情況。
- 漏字的核對比對原文。兩次 OCR 讀法不同時會誤報。

程式：[plugins/extract_table_image/__init__.py](../../plugins/extract_table_image/__init__.py)。

<a id="core-extract-blocks"></a>

### core.extract.blocks：找出元素之間的關係

**一句話**：流程圖拆開之後，只剩幾個方框的文字。這個 plugin 依連接線把順序接回來。沒有它，讀者知道有「停機檢漏」與「更換 O-ring」，卻不知道哪個在前。

| 項目 | 值 |
|---|---|
| 讀什麼 | `core/node.text@0`、`table`、`chart`、`picture`、`pptx/connector@0`、`pptx/shape@0` |
| 寫什麼 | `core/node.structure@0` |
| 處理範圍 | 一份文件，逐頁計算 |
| 呼叫的服務 | 無 |
| 可以關掉 | 不可以 |

**怎麼運作**

1. 只取有座標、而且 `anchor` 以 `shape:` 或 `group:` 開頭的元素。背景、母片內容與備忘稿不參與。
2. 每頁依序找五種關係：

| `kind` | 怎麼判斷 | 輸出帶什麼 |
|---|---|---|
| `flow` | 以連接線把圖形串成一組。箭頭的一端沒有接上時，接到距離在頁面 3% 以內的元素 | `edges`：每條線的起點、終點、有沒有方向 |
| `cell` | 一張表，加上中心落在表內某一格的圖片 | `cells`：每張圖片在第幾列第幾欄 |
| `group` | 作者組成群組的圖形 | 成員 |
| `contain` | 一個圖形的範圍包住其他圖形。表格不當外層 | `container`：外層的圖形 |
| `caption_of` | 一頁有兩個以上的圖或表時，緊鄰其中一個的上方或下方的短文字。箭頭從文字指向圖時也算。每頁重複的文字不算 | 成員是圖說與它說明的元素 |

3. 每個關係寫一筆 `structure`。`members` 與 `support` 都是成員的 id。

Densify 把 `flow` 與 `caption_of` 寫成文字，例如「流程：停機檢漏 → 漏率 超標？」。另外三種由程式算出的關係不寫成文字，因為成員的內容已經各自列出。

**例子**：A 第 5 頁是異常處理流程，有 6 個方框與 6 條箭頭。程式輸出一筆 `flow`：

```json
{"type": "core/node.structure@0",
 "payload": {"origin": "program", "kind": "flow", "members": ["<方框的文字與箭頭的 id>"],
             "edges": [{"from": "<id>", "to": "<id>", "directed": true, "from_text": "壓力警報", "to_text": "停機檢漏"},
                       {"from": "<id>", "to": "<id>", "directed": true, "from_text": "漏率 超標？", "to_text": "更換 O-ring"}]}}
```

`edges` 只列出 6 條中的 2 條。

**出錯時**：這個 plugin 不記 check。找不到關係時沒有輸出，元素本身不受影響。

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `max_container_area` | 0.9 | 佔頁面比例超過它的圖形當成背景，不算外框 |

**限制**

- 內建的 plugin 中，只有 `core.extract.pptx` 寫出這種 `anchor`。所以其他格式的檔案沒有這些關係。
- 箭頭的兩端離元素都太遠時，不算流程。
- 連接線旁的文字不會併入那條線。A 第 5 頁的「是」與「否」是獨立的文字，流程裡看不出哪條線是「是」。
- 巢狀的群組只看最內層。

程式：[plugins/extract_blocks/__init__.py](../../plugins/extract_blocks/__init__.py)。

<a id="core-extract-render"></a>

### core.extract.render：把投影片轉成頁面影像

**一句話**：pptx 不記錄每個字畫在哪裡，所以只看檔案不知道一個圈圈住哪幾個字。這個 plugin 把投影片轉成 PDF，再取出影像與字的位置。沒有它，程式讀不到圈、框、底線與勾選。

| 項目 | 值 |
|---|---|
| 讀的檔案 | `pptx`、`ppt` |
| 讀什麼 | `core/source@1` |
| 寫什麼 | `core/node.page_image@0`，另存一份字的位置 `text_boxes` |
| 處理範圍 | 一份文件 |
| 呼叫的服務 | 無。要用本機的 LibreOffice |
| 可以關掉 | 可以 |

**怎麼運作**

1. 先看檔案，找出需要看畫面的頁。有下列一種東西的頁才需要：
   - 沒有文字的圖形。
   - 沒有接上兩端的線。
   - 佔頁面不到 1% 的小圖片。
   - SmartArt 這類物件。
   - 用佈景主題色填滿的儲存格。
   - 只有一個符號的文字方塊。
2. 一頁都不需要時，不啟動 LibreOffice，記 info `render_skipped`。
3. LibreOffice 把整份簡報轉成 PDF。
4. 只把需要的頁存成影像，並記下那一頁每個字的範圍。

**出錯時**

| 情況 | 代碼 | 結果 |
|---|---|---|
| 沒有 LibreOffice，或轉檔失敗、逾時 | `render_unavailable`（warning） | 沒有影像。其他 plugin 照常處理這個檔 |
| `ppt` 而且沒有 LibreOffice | `converter_missing` | 整份文件失敗，因為 `ppt` 的內容也讀不出來 |

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `when_needed` | `true` | 只轉需要的頁。加裝 `core.extract.page` 時設成 `false` |
| `scale` | 1.5 | 影像的倍率，以 72 dpi 為 1 |
| `timeout` | 300 | 轉檔的秒數上限 |

**限制**

- LibreOffice 的排版和 PowerPoint 可能不同，缺字型時更明顯。字的位置跟著變，圈到的字可能差一兩個。
- 裝飾用的圖形也算「沒有文字的圖形」，所以有裝飾的簡報仍會轉圖。
- 後來才裝 LibreOffice 時，處理過的檔不會自動重做。見 [05-operate-and-test.md](05-operate-and-test.md) 第 7 節。

程式：[plugins/extract_render/__init__.py](../../plugins/extract_render/__init__.py)。

<a id="core-extract-marks"></a>

### core.extract.marks：讀簡報上的標記與顏色

**一句話**：它把「一個綠色圓點」接回旁邊的「東湖分館」。沒有它，表格的狀態欄看起來是空的，圈起來的數字和其他數字也沒有分別。

| 項目 | 值 |
|---|---|
| 讀什麼 | `core/node.page_image@0`、`text`、`table`、`picture`、`chart`、`pptx/connector@0`、`pptx/shape@0`，以及 `core.extract.blocks` 寫的 `structure` |
| 寫什麼 | `core/node.structure@0`，`kind` 是 `mark` |
| 處理範圍 | 一份文件，逐頁計算 |
| 呼叫的服務 | 視覺 model，只問程式判斷不出來的 |
| 可以關掉 | 可以 |

**怎麼運作**

1. **顏色。** 程式找出文字旁邊或儲存格裡的小圓點、方塊、三角形與菱形，寫出它的顏色。底色和其他方塊不同的方塊也寫。這一步不需要頁面影像。
2. **圖例。** 另一組圖形的每個顏色都不同，而且包含全部用到的顏色時，程式把它當成圖例。它加上一句「和『運作中』旁邊的圖形同色」。
3. **排除裝飾。** 跨頁重複的圖形、標題底線、分隔線、底板、一排相同的色塊都不算標記。已經寫成流程的箭頭也不算。
4. **位置。** 程式用字的位置算出圈、框、底線、色塊標到哪幾個字，箭頭指到哪一格，勾打在哪一個方格。
5. **問 model。** 剩下的才問視覺 model，例如圖片上的圈。一頁合成一次呼叫。
6. **核對。** model 指出的片段要是原文連續的一段。不是時重問一次，仍不是就不輸出，記 warning `mark_unresolved`。

`origin` 寫明是誰判斷的：`program` 或 `model`。

**例子**：一張表的「狀態」欄只有圓點，頁的右邊有圖例。程式輸出：

```json
{"type": "core/node.structure@0",
 "payload": {"origin": "program", "visibility": "visible", "kind": "mark", "mark": "other",
             "color": "綠", "shape": "圓點", "like": "運作中", "members": ["<圓點的 id>", "<表格的 id>"],
             "cell": {"row": 1, "col": 1, "row_header": "東湖分館", "col_header": "燈號"}}}
```

`core.densify.facts` 在那一列的事實寫「燈號：綠色圓點（和『運作中』旁邊的圖形同色）」。

**程式不解釋顏色。** 它不會寫「綠色表示正常」。圖例判斷錯時，寫出的句子仍然是畫面上的事實。

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `max_box` | 0.06 | 燈號與方格的邊長上限，佔頁面寬的比例 |
| `near` | 0.01 | 標記和對象相距多近才算有關 |
| `max_picture_area` | 0.01 | 圖片小於這個比例時，可能是貼上去的勾 |
| `max_ratio` | 0.6 | 標記和對象的面積比超過這個值時，不當成標記 |

其他的鍵是 model、提示詞與裁圖的大小，見 `defaults.yaml`。

**限制**

- 只有 pptx 與 ppt 有結果。PDF 的圖形沒有讀出來。
- 沒有圖例而且一整排都是同一個顏色時，程式當成項目符號，不寫。所以三個全綠的燈號會漏掉。表格裡的不受影響。
- 沒有圖例而且用到紅、橙、黃、綠以外的顏色時，程式當成裝飾。
- 用文字符號「●」加顏色做的燈號讀不到。

程式：[plugins/extract_marks/__init__.py](../../plugins/extract_marks/__init__.py)。

## 3. Densify：拆成一句一件事

Extract 留下一頁一頁的元素。Densify 把它們整理成兩種單元：一頁一筆的「頁單元」，與一句一件事的「事實」。後面的分群與綜合預設只用事實。兩個 plugin 都讀 Extract 的輸出，彼此不依賴。

<a id="core-densify-basic"></a>

### core.densify.basic：把一頁的元素合成一筆可讀的文字

**一句話**：它把同一頁的文字、表格、圖表、圖片描述接成一段，讓一頁可以單獨閱讀。沒有它，`core.compose.sheets` 就讀不到資料清單，清單也不會變成可以查的表。

| 項目 | 內容 |
|---|---|
| 讀什麼 | `core/node.text@0`、`core/node.table@0`、`core/node.chart@0`、`core/node.figure@0`、`core/node.ocr@0`、`core/node.structure@0` |
| 寫什麼 | `core/unit.page@0` |
| 處理範圍 | 一份文件（`document`） |
| 呼叫的服務 | 無 |
| 可以關掉 | 不可以 |

**怎麼運作**

1. 依位置裡的頁碼把元素分組。
2. 用 `kmp.reading.reader` 把每個元素轉成文字。例如流程寫成「甲 → 乙」，備忘稿前面加〔備忘稿〕。範本的頁首頁尾不寫進文字。
3. 頁上有隱藏的投影片或 sheet 的內容時，第一行加〔隱藏的投影片〕或〔隱藏的 sheet〕。
4. 資料清單的文字最多留 3,000 字，尾端註明完整的列在哪裡。這一步由 `kmp.sheets.preview` 做。
5. 頁上有表格時，另外把表頭與每一列的值放進 `tables`。資料清單的全部列都在這裡。
6. 一頁輸出一筆。依據是這一頁的全部元素。

**例子**：A 第 4 頁有一張批號表格與兩句註解。輸出如下，只列出一部分的列。

```json
{"text": "受影響批號\n批號: LT-24091 | 日期: 10/02 | 缺陷數: 51 | 良率: 91.2% | 處置: 放行\n…\n唯一重工的批號\n發生在警報當天",
 "tables": [{"node": "<表格元素的 id>",
             "headers": ["批號", "日期", "缺陷數", "良率", "處置"],
             "rows": [["LT-24107", "10/09", "58", "88.5%", "重工"]]}]}
```

試算表的表格多出 `layout`、`sheet`、`range`。`layout` 寫它是清單（`list`）或報表（`report`）。xlsx 的表格可能還有 `values`，內容是 cell 的原始值。

**出錯時**：這個 plugin 不記自己的代碼。程式丟出例外時，這份文件在處理報告是 `failed`，下游不處理它。

**主要設定**：沒有設定。

**限制**

- 內建 pipeline 不發佈頁單元的文字。發佈的是事實、知識與資料清單的列。
- `core/unit.page@0` 的 payload 沒有 schema。平台提交時不檢查它的形狀。

<a id="core-densify-facts"></a>

### core.densify.facts：把一頁拆成一句一件事的事實

**一句話**：它把每一頁改寫成可以單獨閱讀的短句，每句只講一件事，並記下依據的元素。沒有它，分群就只能以整頁為單位，一頁裡的多件事會混在同一個主題。

| 項目 | 內容 |
|---|---|
| 讀什麼 | 和 `core.densify.basic` 相同的六種 `core/node.*` |
| 寫什麼 | `core/unit.fact@0` |
| 處理範圍 | 一份文件（`document`） |
| 呼叫的服務 | LLM。表格與程式讀出的標記不呼叫 |
| 可以關掉 | 可以。關掉後，要把 `core.cluster.topics` 的 `unit` 改成 `page` 才有主題 |

**怎麼運作**

```mermaid
flowchart LR
  P[一頁的元素] --> T{是表格？}
  T -- 是 --> R[程式逐列拆]
  T -- 否 --> L[LLM 寫出事實]
  L --> C{程式核對}
  C -- 通過 --> F[事實]
  C -- 不通過 --> Q[重問一次]
  Q --> F
  R --> F
```

1. **找頁的主題。** 取這一頁的第一個標題，沒有標題時取第一個小標題。主題寫進 `topic`。
2. **拆表格。** 程式把每一列寫成「表頭：值；表頭：值」。空白寫「無」。資料清單不逐列拆，程式寫一筆表說明。清單裡文字很長的欄，才和鍵欄一起逐列寫成事實。
3. **寫出標記。** `core.extract.marks` 由程式判斷的標記，程式直接寫成事實，一個標記一筆（D290）。
   - 例外：標記在沒有文字的儲存格時，寫進那一列的事實，例如「目前情形：紅色方塊」。那一格不寫「無」，也不另外寫一筆。
   - 句子只寫看得到的東西，例如「文件用圈標出『晚上九點』，原文是『…』」。它不解釋意思。
   - 依據同時指到被標記的元素與標記。
   - 標記不放進給 LLM 的提示。勾選的題目與選項也不放，因為 LLM 看不到勾時會猜是哪一個。
   - 一頁超過 20 句時，其餘的每 10 句合成一筆。
   - LLM 讀出的標記照舊放進提示。
4. **排除版面文字。** 相同文字在 3 頁以上的同一位置出現時，視為版面文字。帶頁碼的都不送出。不帶頁碼的只送第一次出現的那一頁。
5. **問 LLM。** 剩下的元素編成 `n1`、`n2`，一頁問一次。各頁同時問，上限是 `KMP_WORKERS`，結果依頁序合併（D270）。LLM 回覆每句事實與它引用的代號，也列出略過的元素與理由。回覆不是合格的 JSON 時，程式把元素切成兩半各問一次。
6. **核對。** 引用的代號要存在。句子裡的數字、日期、單位與英數代號，都要出自引用的元素或頁的主題。比對由 `kmp.reading.unsupported` 做。表頭或軸標題寫「（萬元）」時，也算是那些數值的單位（D283）。
7. **改正引用。** 句子有依據、但引用錯元素時，程式改成引用同一頁文字相近的元素。
8. **重問。** 程式把三種問題合成一次重問：不通過的句子、沒有交代的元素、被略過的正文。正文指標題以外、8 個詞以上的元素。重問的回覆要通過同樣的核對。
9. **補上遺失的正文。** 重問後仍沒有交代的正文，由程式用主題加上原文補一筆事實，`origin` 是 `program`（D265）。
10. **輸出。** 依據是備忘稿時，句首加〔備忘稿〕。依據是 OCR 或圖片描述時，`derived` 寫 `ocr`、`figure` 或 `chart_estimate`。

**例子一：文字。** A 第 2 頁有一個元素寫「• W42 更換 O-ring 後，缺陷數降至 23，良率回到 95.8%」。LLM 的回覆是示意：

| LLM 寫的句子 | 核對結果 |
|---|---|
| W42 更換 O-ring 後，缺陷數降至 23，良率回到 95.8% | 通過 |
| EX-07 於 W42 更換 O-ring 後，良率回到 95.8% | 不通過。A 第 2 頁沒有 EX-07 這個代號 |

通過的句子變成下面的事實。A 第 2 頁沒有標為標題的元素，所以 `topic` 是空的。

```json
{"origin": "model", "text": "W42 更換 O-ring 後，缺陷數降至 23，良率回到 95.8%", "topic": ""}
```

**例子二：表格。** C 只有 6 列，所以 Extract 判斷它是報表。程式把 6 列寫成 6 筆事實，沒有呼叫 LLM。第一筆是（數值是示意）：

```json
{"origin": "program", "topic": "O-ring 更換",
 "text": "O-ring 更換：日期：2026-05-08；機台：EX-07；使用月數：5.9 個月；漏率：8.2 mTorr"}
```

它的依據指到 `A2:D2`，也就是原檔的那一列。

**出錯時**

| 代碼 | 級別 | 意思 |
|---|---|---|
| `fact_rejected` | warning | 重問後仍不通過的句子。整句與原因寫在 check |
| `fact_content_skipped` | warning | LLM 兩次都略過的正文 |
| `table_header_unclear` | warning | 判斷不出表頭，整張表留成一筆 |
| `fact_marks_joined` | info | 一頁的標記超過 20 句，其餘的合成較少的事實。內容沒有減少 |
| `fact_refs_repaired` | info | 程式改正了引用 |
| `fact_content_lost` | warning | 重問後仍沒有交代的正文。程式已用原文補上 |
| `fact_reply_invalid` | error | 切成兩半後，回覆仍不是合格的 JSON |
| `no_fact` | error | 這一頁有內容，但沒有任何事實。程式補的原文不算。頁上剛好一個正文而且已補上時不記 |

有 error 時，檔案狀態是 `partial`，其他事實照常輸出。程式整個失敗時，狀態也是 `partial`，因為它是選用的 plugin。

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `prompt` | 見 `defaults.yaml` | 給 LLM 的說明。輸出格式與核對不能改 |
| `max_tokens` | 6000 | 一次回覆的長度上限 |
| `sample_rows` | 3 | 表說明帶幾列樣本。0 是不帶 |
| `top_values` | 3 | 表說明列出幾個常見值。0 是不列 |
| `long_text_chars` | 30 | 清單的文字欄平均超過這個字數時，逐列產生事實 |

**限制**

- 程式補的事實可能缺前後文，例如沒寫是哪一台機台。
- 核對只看數字與代號。方向寫反、比較寫反的句子可能通過。
- LLM 引用了一個元素，卻漏掉它的內容時，沒有 check 會發現。實例：LLM 讀到「電梯保養旁邊的三角形是綠色」，寫成「社區修繕進度包含電梯保養項目」。標記改由程式寫，就是因為這個問題。其他內容仍可能發生。
- 標記的事實位置只到頁，因為它的依據有兩個元素。
- 圖表的描述只列數值、沒有任何名稱時，程式不讓 LLM 看到這些值，只寫一筆事實說明它們沒有對象（D282）。只有一個項目少了名稱時，不會記 warning。類型不是 `chart` 的圖不檢查。
- 同時問各頁時，少數句子的寫法可能和逐頁問時不同。
- 少於 8 個詞的內容遺失時，只有框架的 warning `input_unaccounted`。
- 程式只認最上方的表頭。表頭在左側的表格可能拆錯，或整張留成一筆。
- 這個 plugin 不檢查提示的總字數。內容很多的一頁會整頁送出。

核對的量測見 [07-measurements.md](07-measurements.md) 第 4 節。

## 4. Cluster：分主題

Cluster 把所有文件的事實放在一起，依講的對象分成主題。這是 pipeline 第一次跨檔案處理內容。這一階段只有一個 plugin。

<a id="core-cluster-topics"></a>

### core.cluster.topics：把不同檔案裡講同一件事的事實放在一起

**一句話**：它替整個 project 的事實建立主題，並把每筆事實放進一個主題。沒有它，A、B、C 講的 O-ring 會留在三個檔裡，讀者要自己拼起來。

| 項目 | 內容 |
|---|---|
| 讀什麼 | `core/unit.fact@0`。設定 `unit: page` 時改讀 `core/unit.page@0` |
| 寫什麼 | `core/relation@1`，一個主題一筆 |
| 處理範圍 | 整個 project（`project`） |
| 呼叫的服務 | LLM。平台有設定 embedding 服務時也用 embedding |
| 可以關掉 | 可以。關掉後沒有主題、知識與依據，資料清單照常 |

**怎麼運作**

```mermaid
flowchart TD
  I[全部的事實] --> K{上次分過，<br/>主題不用重分？}
  K -- 是 --> O[留在原主題]
  K -- 否 --> P[LLM 擬主題]
  P --> M[合併同義的主題]
  O --> M
  M --> A[LLM 歸類]
  A --> T[主題]
  A -- 沒有合適的主題 --> X[其他內容]
```

1. **沿用。** 事實的 id 由來源、內容與依據算出。id 沒有變的事實留在上次的主題，不問 LLM。
2. **找出要重分的主題。** 有兩種主題不沿用：
   - 只有一個來源，而別的來源加入了相近的新事實。
   - 失去了成員，而名稱含有現有成員沒有的數字或代號。
3. **擬主題。** 程式只送還沒有主題的事實，每個來源最多 200 筆，依頁平均抽。LLM 回覆主題的名稱與一句說明。事實分批送，後一批看得到前面各批的主題。
4. **合併。** 程式先找出相似的主題配對，再問 LLM 是不是同一件事。兩個名稱都有代號、代號卻不同時，不問。合併後，舊主題的名稱優先。都是新主題時，留下排序在前的名稱。
5. **歸類。** LLM 替每筆事實選一個主題代號，各批同時送出。主題太多、提示放不下時，程式用 embedding 替每筆事實挑 20 個候選。
6. **核對。** 每筆事實要恰好出現一次，主題代號要存在。不通過時重問一次。
7. **收尾。** 只有一個成員的主題取消。還沒有主題的事實放進固定的主題「其他內容」。

有 embedding 時，相似度是 cosine。沒有時，相似度是字元 2-gram 的重疊比例，門檻改用 `merge_similarity_ngram` 與 `provisional_similarity_ngram`，預設都是 0.1。

重整舊主題與文件被取代時的細節，見 [02-general-pipeline.md](02-general-pipeline.md) 第 5 節。

**例子**：第一次上傳 A 與 B，之後加入 C。LLM 的回覆是示意。

| 事實 | 來源 | 主題 |
|---|---|---|
| 項目：O-ring 更換週期由 6 個月縮短為 4 個月… | A 第 9 頁 | O-ring 更換週期 |
| #：2；Action：O-ring PM cycle 6 → 4 個月（PM checklist rev. D）… | B 第 10 頁 | O-ring 更換週期 |
| 批號：LT-24107；日期：10/09；缺陷數：58… | A 第 4 頁 | 缺陷數與良率 |

LLM 另外提議「O-ring 汰換頻率」。合併的步驟判斷它和「O-ring 更換週期」是同一件事，所以只留後者。

加入 C 時，「O-ring 更換週期」已有兩個來源，所以 A 與 B 的事實留在原處。C 的 6 筆事實歸到同一個主題：

```json
{"origin": "model", "kind": "related", "label": "O-ring 更換週期",
 "note": "O-ring 多久換一次與更換紀錄",
 "members": ["<A 的事實>", "<B 的事實>", "<C 的 6 筆事實>"]}
```

之後移除 B 時，主題仍在，`note` 變成空字串。這次沒有新的事實，所以沒有呼叫 LLM，`origin` 是 `program`。

**出錯時**

| 代碼 | 級別 | 意思 |
|---|---|---|
| `unit_not_grouped`、`units_not_grouped` | warning | 歸類失敗的每筆事實，與合計。事實放進「其他內容」，下次重新分 |
| `prompt_too_long` | warning | 提示超過上限，沒有送出 |
| `reply_invalid` | warning | 回覆兩次都不是合格的 JSON |
| `unit_clipped` | warning | 一筆太長，送給 LLM 的文字被截短。發佈的原文不變 |
| `merge_rounds_reached` | warning | 合併到達輪數上限 |
| `provisional_regrouped`、`outdated_label_regrouped`、`topics_reorganized` | info | 有舊主題重新分或合併 |

- 這些代碼不改變檔案的狀態。`unit_not_grouped` 與 `unit_clipped` 的筆數會寫在受影響的檔。
- 服務斷線時，這個單位等待補跑。其他例外使它失敗，平台保留上一次的主題。

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `unit` | `fact` | `page` 是以整頁分群 |
| `propose_per_source` | 200 | 擬主題時每個來源最多取幾筆。避免一張大表決定全部的主題 |
| `merge_similarity` | 0.7 | 主題的 cosine 到達這個值，才問要不要合併 |
| `provisional_similarity` | 0.6 | 新事實和單一來源主題的成員到達這個 cosine，那個主題重新分 |
| `batch_chars`、`prompt_chars` | 12000、40000 | 一批事實、一次提示的字數上限 |

**限制**

- 加入檔案的順序會影響主題。一次上傳與分批上傳的結果可能不同。
- 名稱很像的對象可能分在同一個主題，例如只差一碼的機台。
- 主題的粗細不穩定。同一份事實重跑時，主題數可能差好幾倍。見 [07-measurements.md](07-measurements.md) 第 5.6 節。改用向量分群沒有採用，見第 5.7 節。
- 主題名稱裡不是數字或代號的舊說法，程式認不出來。
- 沒有 embedding 時，主題太多會使歸類的提示超過上限，那些事實都進「其他內容」。

分群的量測見 [07-measurements.md](07-measurements.md) 第 5 節。

## 5. Synthesize：寫重點

Synthesize 讀完一個主題的事實，寫成讀者可以直接看的幾句話。這一階段只有一個 plugin。寫出的每句話稱為一筆「知識」。

<a id="core-synthesize-topics"></a>

### core.synthesize.topics：替每個主題寫出摘要、重點與衝突

**一句話**：它把一個主題的事實濃縮成幾句話，並標出互相矛盾的說法。沒有它，讀者只看到一長串事實，要自己找出重點。

| 項目 | 內容 |
|---|---|
| 讀什麼 | `core/relation@1`、`core/unit.fact@0`、`core/unit.page@0` |
| 寫什麼 | `core/knowledge.insight@0`，一句一筆 |
| 處理範圍 | 整個 project（`project`）。各主題平行處理 |
| 呼叫的服務 | LLM。同類紀錄的彙整不呼叫 |
| 可以關掉 | 可以。關掉後主題頁只列出依據 |

知識有三種：`summary` 說明主題講了什麼，最多一筆。`point` 是一個重點。`conflict` 標出兩筆以上互相矛盾的事實，不判斷誰對。

**怎麼運作**

```mermaid
flowchart TD
  F[一個主題的事實] --> S{同類紀錄<br/>至少 5 筆？}
  S -- 是 --> G[程式彙整成一筆重點]
  S -- 否 --> L[LLM 分批寫重點與衝突]
  L --> C{程式核對}
  C -- 重問後仍不通過 --> D[丟掉那一句]
  C -- 通過 --> K[知識]
  G --> K
  K --> M[需要時另寫一句摘要]
```

1. **合併相同的事實。** 文字相同的事實併成一筆，出處列出全部。每筆編成 `f1`、`f2`，並標上「文件 A 第 9 頁」這樣的出處。
2. **彙整同類紀錄。** 同一種紀錄達到 5 筆時，`kmp.series.find` 寫成一筆 `point`。句子列出筆數、時間範圍、每個量的最小與最大。這些事實不送 LLM。
3. **分批。** 其餘的事實超過 12,000 字時分批。同一個代號的事實會排在一起。
4. **問 LLM。** 只有一批、也沒有彙整時，一次寫出三種知識。其他情況先寫 `point` 與 `conflict`。
5. **核對。** 引用的事實要存在。數字與代號要出自引用的事實。`conflict` 要引用兩個不同的出處。出處是同一頁時，要由 `kmp.series.contested` 確認每一筆都互相矛盾（D273）。每筆事實要被引用，或列為略過。不通過時重問一次。重問後以第二次的回覆為底，再加上第一次已通過、第二次沒有再講到的句子。種類、陳述與 `note` 都相同的兩句合成一句，引用取聯集（D265）。
6. **跨批找衝突。** 兩筆矛盾的事實可能在不同批。程式找出來源不同、有同一個代號、寫法相近、數值不同的配對，每對另問 LLM。
7. **補回例外。** 明顯偏離的值，以及和彙整的紀錄相近、但 LLM 沒有寫到的事實，由程式照原文各寫一筆 `point`。
8. **寫摘要。** 有多批或有彙整時，用已通過的句子另問一次 `summary`。

**例子**：主題「O-ring 更換週期」有 A、B 各一筆事實，與 C 的 6 筆。C 的 6 筆只差在日期與量測值，所以由程式彙整：

```json
{"origin": "program", "kind": "point", "topic": "O-ring 更換週期",
 "statement": "6 筆同一種表格列（表格第 2 至 7 列之間）：O-ring 更換：日期：〔2026-05-08 至 2026-10-09〕；機台：EX-07；使用月數：〔4.0 至 5.9〕 個月；漏率：〔4.6 至 8.2〕 mTorr。〔 〕內是最小到最大。",
 "note": "逐筆的值，依序是 使用月數（個月）、漏率（mTorr）。\n2026-05-08：5.9、8.2\n…"}
```

A 與 B 的事實送給 LLM。有彙整，所以摘要另外問一次。LLM 寫的摘要是示意：

```json
{"origin": "model", "kind": "summary", "topic": "O-ring 更換週期",
 "statement": "O-ring 更換週期由 6 個月縮短為 4 個月"}
```

摘要的依據是全部重點所引用的事實，所以它的出處包含 A、B、C。

**出錯時**

| 代碼 | 級別 | 意思 |
|---|---|---|
| `insight_rejected` | warning | 重問後仍不通過的句子，被丟掉 |
| `prompt_too_long` | warning | 提示超過上限，沒有送出 |
| `reply_invalid` | warning | 回覆不是合格的 JSON，這一批沒有知識 |
| `unit_clipped` | warning | 一筆事實太長，送給 LLM 的文字被截短 |
| `summary_skipped` | warning | 句子合計太長，沒有寫摘要 |
| `conflict_pairs_truncated` | info | 衝突的候選太多，只問最相似的 50 對 |

- 知識被丟掉時，原來的事實仍會發佈成依據。
- 這些代碼只在執行紀錄，不在處理報告。
- 程式失敗時，平台保留上一次的知識。

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `series_min` | 5 | 幾筆同類紀錄才彙整。0 是不彙整，否則最小是 3 |
| `conflict_similarity` | 0.1 | 跨批衝突的候選，文字至少要多相近 |
| `conflict_pairs_max` | 50 | 每個主題最多問幾對。0 是不問 |
| `batch_chars` | 12000 | 一批事實的字數上限 |
| `prompt_chars` | 40000 | 一次提示的字數上限 |

**限制**

- 重問後，程式比對引用與數值來判斷「講過同一件事」。引用與數值都相同、意思不同的句子，會被當成講過。
- 合併重複句時，只統一日期的寫法。其他數值的寫法不同時，兩句都會留下。
- 核對只看數字與代號，看不出關係寫錯。
- 衝突只在同一個主題裡找。沒有代號或寫法差很多的跨批矛盾，可能找不到。
- 同一頁的矛盾，程式不會確認沒有代號也沒有時間的對象，也不會確認寫法不同的兩筆。確認的條件見 [02-general-pipeline.md](02-general-pipeline.md) 第 6.4 節。
- 同一個對象同一天的兩筆紀錄會標成 `conflict`。它們可能是兩件事，要由人判斷。
- 找跨批衝突時，遮住數字後文字都不同的事實仍要兩兩比對。同一個主題有上萬種句子時會慢。
- 彙整不寫平均與趨勢。

彙整的完整條件見 [02-general-pipeline.md](02-general-pipeline.md) 第 6.3 節。量測見 [07-measurements.md](07-measurements.md) 第 6 節。

## 6. Compose：排成 artifact 的 part

Compose 把前面的結果排成 artifact 的 part，不產生新的內容。artifact 是發佈給取用方的一份成品，part 是它的一個部分。前兩個是 plugin，最後的處理報告由平台自己產生。

<a id="core-compose-knowledge"></a>

### core.compose.knowledge：把主題、知識與依據排成三個 part

**一句話**：它把主題排成節點，並讓每句知識與每筆依據都指回主題。沒有它，前面算出的主題與知識只留在平台內部，取用方讀不到。

| 項目 | 內容 |
|---|---|
| 讀什麼 | `core/relation@1`、`core/knowledge.insight@0`、`core/unit.fact@0`、`core/unit.page@0` |
| 寫什麼 | `core/graph.node@0`、`core/chunk@0` |
| 處理範圍 | 整個 project（`project`） |
| 呼叫的服務 | 無 |
| 可以關掉 | 可以 |

**怎麼運作**

1. 找出過時的知識。知識的依據有任何一筆不在這次的輸入時，不發佈那句知識。
2. 每個主題寫一個節點，放進 `topics`。`key` 是主題名稱。有摘要時，`description` 是摘要。
3. 主題的每筆事實寫成一段，放進 `evidence`。
4. 每句知識寫成一段，放進 `insights`。標題寫種類與「模型綜合，未經審核」或「程式彙整，未經審核」。這個 plugin 不知道審核結果。人看過的，平台在發佈時把標示改成「已經人工審核」（D292）。
5. 知識的依據含圖片判讀或 OCR 時，標題再加「（含圖片判讀的數字）」或「（含 OCR 讀取的文字）」。
6. `insights` 與 `evidence` 的每一段都用 `refs` 指到主題的節點。

**例子**：主題「O-ring 更換週期」輸出三種紀錄：

```json
{"key": "O-ring 更換週期", "kind": "topic",
 "props": {"title": "O-ring 更換週期", "members": 8, "review": "none",
           "description": "O-ring 更換週期由 6 個月縮短為 4 個月（模型綜合，未經審核）"}}
{"part": "insights", "text": "# 摘要（模型綜合，未經審核）\n\nO-ring 更換週期由 6 個月縮短為 4 個月",
 "refs": [{"part": "topics", "key": "O-ring 更換週期"}]}
{"part": "evidence", "text": "#：2；Action：O-ring PM cycle 6 → 4 個月（PM checklist rev. D）；Type：PA；Owner：EQ；Due：12/05；Status：Done",
 "refs": [{"part": "topics", "key": "O-ring 更換週期"}]}
```

**出錯時**：有過時的知識時，記 warning `knowledge_outdated`，並寫出句數。常見的原因是 Synthesize 沒有重跑成功。它只在執行紀錄，不在處理報告。

**主要設定**：沒有設定。

**限制**

- 不屬於任何主題的事實不發佈。內建的 Cluster 會把每筆事實都放進主題。
- 主題的 `note` 不發佈，因為程式沒有核對過它。
- `review` 固定是 `none`，因為審核流程未實作。
- part 的名稱是固定的契約，不能用設定改變。

<a id="core-compose-sheets"></a>

### core.compose.sheets：把資料清單變成可以查的表

**一句話**：它把資料清單的每一列寫進資料庫的表，並替每張清單寫一張說明卡。沒有它，取用方只看得到表說明，無法查出某一列或計算加總。

| 項目 | 內容 |
|---|---|
| 讀什麼 | `core/unit.page@0`，只用 `layout` 是 `list` 的表格 |
| 寫什麼 | `core/row@0`、`core/file@0` |
| 處理範圍 | 整個 project（`project`） |
| 呼叫的服務 | 無 |
| 可以關掉 | 不可以。沒有清單時沒有輸出 |

**怎麼運作**

1. 從每個頁單元的 `tables` 挑出資料清單。沒有清單的頁列為略過。
2. 用 `kmp.sheets.listing` 決定表名、欄名、每欄的型別與統計。`core.densify.facts` 的表說明也用這個函式，所以兩邊一致。
3. 每一列寫成一筆 `core/row@0`，放進 part `sheets`。固定欄 `source`、`page`、`row` 指回原檔的那一列。
4. 每張清單寫一張 Markdown 說明卡，放進 part `sheet_cards`。卡上有欄位、樣本列與 `select` 的範例。
5. 一欄混有不同型別時，整欄存成原文的文字。

**例子**：C 只有 6 列，預設是報表，所以這個 plugin 不輸出它。假設在 `core.extract.sheet` 設定 `layout_overrides: [{file: "EX-07-oring.xlsx", layout: list}]`，第一列會變成（表名是示意）：

```json
{"table": "o_ring_2dfd76a508", "key": "o_ring_2dfd76a508/r2",
 "values": {"source": "<C 的來源 id>", "page": 1, "row": 2,
            "h_b6fed9": "2026-05-08", "h_c51e67": "EX-07", "h_9ccbc9": "5.9 個月", "h_779f4a": "8.2 mTorr"},
 "labels": {"source": "來源", "page": "頁", "row": "列",
            "h_b6fed9": "日期", "h_c51e67": "機台", "h_9ccbc9": "使用月數", "h_779f4a": "漏率"}}
```

中文表頭不能當欄名，所以欄名是 `h_` 加上雜湊。原來的表頭在 `labels`。這時共有 6 筆列與 1 張說明卡 `o_ring_2dfd76a508.md`。`select` 的用法見 [04-artifacts-and-mcp.md](04-artifacts-and-mcp.md) 第 2.8 節。

**出錯時**：型別混雜的欄記 info `column_as_text`。它不影響發佈。

**主要設定**

| 鍵 | 預設 | 效果 |
|---|---|---|
| `sample_rows` | 3 | 說明卡帶幾列樣本。0 是不帶 |
| `top_values` | 3 | 說明卡列出幾個常見值。0 是不列 |

這兩個設定只管說明卡。表說明由 `core.densify.facts` 的同名設定控制。

**限制**

- 清單或報表由 Extract 判斷。判斷成報表的表不會進 `sheets`。
- 值帶單位時，整欄是文字，例如「5.9 個月」。這種欄沒有最小與最大，也不能加總。
- 原檔的列被截斷時，`select` 的計數與加總只涵蓋讀進來的列。說明卡會註明。

<a id="core-platform-report"></a>

### core.platform.report：列出每個檔處理得怎麼樣

**一句話**：它告訴讀者每個檔有沒有處理完、讀出多少頁與事實、有什麼問題。沒有它，取用方看不出 artifact 少了哪些內容。

**它不是 plugin。** `plugins/` 沒有它的目錄，它也沒有 manifest。`core.platform.report` 是平台保留的 composer 名稱，也就是「誰產生這個 part」的名稱。程式是 `packages/kmp-platform/src/kmp_platform/report.py`。`samples/pipeline/run.py` 的 `REPORT` 宣告了這個 part。

| 項目 | 內容 |
|---|---|
| 讀什麼 | 來源、Extract 與 Densify 的紀錄、執行紀錄、`pipeline.plan()` 的狀態 |
| 寫什麼 | part `report` 的兩個 `core/file@0`：`processing-report.md` 與 `processing-report.json` |
| 處理範圍 | 整個 project，一個檔一列 |
| 呼叫的服務 | 無 |
| 可以關掉 | 沒有 `optional`。從 artifact 的 part 清單拿掉 `REPORT` 就不發佈 |

**怎麼運作**

1. 發佈時，`artifact.publish_parts` 看到這個名稱，就呼叫 `report.items`。它不經過 pipeline 的排程，結果也不存成 Compose 的紀錄。
2. `report.build` 列出每個有效的來源，並計算頁數、事實數與 check 的數量。
3. 依序判斷每個檔的狀態，第一個成立的就是結果：

   | 狀態 | 條件 |
   |---|---|
   | `unclaimed` | 沒有 plugin 處理這個檔，也沒有 project 層的 plugin 直接讀它。有直接讀它的 plugin 時，狀態取自那個 plugin |
   | `pending` | 還有工作沒做 |
   | `failed` | 必要的 plugin 失敗，或有 plugin 失敗而且 Extract 沒有任何輸出 |
   | `partial` | 選用的 plugin 失敗，或有 error |
   | `complete` | 其他 |

4. 把 Cluster 指到這個檔的 warning 與 error 合計筆數，寫成註記。說明文字取自 manifest 的 `check_notes`。
5. 和先上傳的檔比對文字。相似度到達 0.7 時，註記最相近的那一份。
6. 發佈的版本只留 error 的 plugin 與代碼，不留細節，因為細節可能含原文。等待取代舊版的新版也不列。

`run.py build` 結束時也印出這份報告。那時會多列沒有上傳的檔（`rejected_format`、`skipped_duplicate`）與等待中的新版。

**例子**（數字是示意）：

```text
處理報告：2 個檔，complete 1、partial 1
  [complete] EX-07-oring.xlsx  <來源 id>  頁 1、事實 6、check error 0 / warning 0 / info 1
  [partial] sample-01.pptx  <來源 id>  頁 9、事實 30、check error 1 / warning 2 / info 0
      warning unit_not_grouped：這個檔有 3 筆內容：歸類失敗，還沒有真正分類。內容放在「其他內容」，照樣發佈。下次分群時重新分（core.cluster.topics）
      error core.densify.facts fact_reply_invalid
```

**報告自己加的註記**

| 代碼 | 級別 | 意思 |
|---|---|---|
| `source_unclaimed` | warning | 沒有 plugin 處理這個副檔名 |
| `source_read_directly` | info、warning | 這個檔沒有經過 Extract，由列出的 plugin 直接讀。那個 plugin 失敗或有 error 時是 warning |
| `supersede_waiting` | warning | 新版還沒有取代舊版，並寫出原因與下一步 |
| `near_duplicate_of` | info | 和先上傳的某個檔很像 |

這些註記在讀取報告時才算出，不存在執行紀錄。上游有服務斷線沒補完時，平台不發佈，所以也沒有新的報告。

**主要設定**：沒有設定。相似度門檻 0.7 寫在程式的 `NEAR_DUPLICATE`。

**限制**

- Synthesize 與 Compose 的問題不在報告裡，要看執行紀錄。例外是直接讀來源的 plugin 失敗或有 error 時，報告列出它的代碼。
- 報告不轉成 OKF 頁與檢索段落。取用方要直接讀這個 part 的檔案。
- 檔與檔是兩兩比對。來源上千份時會變慢。
