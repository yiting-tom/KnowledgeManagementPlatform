# 內建的 general pipeline

- 這份文件回答：內建的 pipeline 每個階段讀什麼、寫什麼、怎麼判斷、失敗時怎麼辦。
- 給誰讀：要使用、調整或維護內建 pipeline 的工程師。
- 先讀：[01-overview.md](01-overview.md)。每個 plugin 的細節在 [08-plugins.md](08-plugins.md)。

## 1. 全貌

### 1.1 目的

內建 pipeline 把一批格式不同的文件，整理成依主題分頁、每句都找得到出處的知識。

- 輸入是 17 種副檔名的檔案。其中 `json` 只限 AAS（Asset Administration Shell）。
- 輸出是一份 artifact `<project>/knowledge`。
- 入口程式是 `samples/pipeline/run.py`。要裝的 plugin 寫在它的 `PLUGINS`。

```mermaid
flowchart LR
  S[上傳的檔案] --> E[Extract<br/>讀出每頁的元素]
  E --> D[Densify<br/>拆成一句一件事]
  D --> C[Cluster<br/>跨檔案分主題]
  C --> Y[Synthesize<br/>寫摘要、重點、衝突]
  Y --> K[Compose<br/>排成 part]
  D --> K
  C --> K
  K --> P[publish、build、release]
  P --> M[取用方經 MCP 讀]
```

| 階段 | 處理單位 | 做什麼 | 呼叫 model |
|---|---|---|---|
| Extract | 一份文件 | 讀出文字、表格、圖表、圖片，記下位置 | 只有圖片分類與圖片描述 |
| Densify | 一份文件 | 組成頁單元，再拆成原子事實 | 表格不用，其他內容每頁一次 |
| Cluster | 整個 project | 把所有文件的事實依對象分成主題 | 是 |
| Synthesize | 整個 project | 每個主題寫出摘要、重點、衝突 | 是。同類紀錄由程式彙整 |
| Compose | 整個 project | 把結果排成 artifact 的 part | 否 |

上傳（Acquire）由平台做，沒有 plugin。

### 1.2 四個原則

1. **每一筆都有依據。** 每筆輸出的 `support` 指到它依據的上游紀錄。平台沿著它算出來源與頁。
2. **model 寫的內容要通過程式核對。** 核對的重點是數字、代號與引用。核對不通過時重問一次。
3. **內容不能無聲地消失。** 每筆輸入要被引用，或列出略過的理由。讀不到的內容留下 check。
4. **沒有改變的部分不重做。** 平台比對輸入的指紋，相同時不重跑。

### 1.3 全文使用的例子

例子的事件是蝕刻機台 EX-07 的壓力異常。讀者的問題是：「O-ring 多久要換一次，換了之後有改善嗎？」

| 代號 | 檔案 | 內容 |
|---|---|---|
| A | `samples/sample-01.pptx` | 9 頁的分析報告。寫「O-ring 更換週期由 6 個月縮短為 4 個月」「良率回到 95.8%」 |
| B | `samples/sample-02.pptx` | 10 頁的中英夾雜簡報。講同一件事，寫「O-ring PM cycle 6 → 4 個月」「W42 之後 lots ≥ 95.8%」 |
| B2 | `samples/sample-02-v2.pptx` | B 的新版。「≥ 95.8%」改成「≥ 96.2%」，幾個待辦改成 Done |
| C | `EX-07-oring.xlsx` | O-ring 更換紀錄，一張 6 列的表 |

A、B、B2 是 repo 裡的合成資料。C 是本文假設的檔，不在 repo 裡。文中的事實句是說明用的寫法，model 實際寫出的句子可能不同。

## 2. 框架怎麼執行

程式在 `packages/kmp-platform/src/kmp_platform/pipeline.py`。

### 2.1 排出要做的工作

平台沒有從頭跑到尾的流程。它反覆做兩件事：

1. `plan()` 列出每個（plugin、處理單位）的狀態。
2. `run_units()` 執行所有 `pending` 的項目，再依序提交結果。

`run_rounds()` 重複這兩步，直到沒有可執行的項目。處理單位只有 `document` 與 `project`。`group` 未實作。

| 狀態 | 意思 |
|---|---|
| `ok` | 輸入與設定都沒變，不用做 |
| `pending` | 可以執行 |
| `wait` | 同階段、排在前面的 plugin 還沒跑完 |
| `failed` | 上次以同樣的輸入執行，失敗了 |
| `dead` | 同階段、排在前面的必要 plugin 失敗了 |

- 執行順序由 manifest 決定。一個 plugin 寫出的 type 是另一個要讀的 type 時，後者排在後面。兩個 plugin 互讀時，用 manifest 的 `before` 指定先後。
- 一個 plugin 讀得到上一個有 plugin 的階段的輸出。`input_types` 寫了 `core/source@1` 的 plugin 另外讀得到上傳的檔，不論中間裝了哪些階段（D295）。
- 必要的 plugin 失敗時，下游不處理那份文件。選用的 plugin 失敗時，下游照常執行，只是讀不到它的輸出。
- `run_rounds()` 每輪只執行最上游的階段。所以全部文件做完 Densify，才開始 Cluster。一份文件失敗不擋其他文件。
- 用 Dagster 時，平台只等必要的 plugin。Cluster 可能在部分事實還沒產生時先跑一次，之後再重做。
- 平行度由 `KMP_WORKERS` 決定，預設 4。

### 2.2 什麼時候重做

輸入指紋由下列內容算出：plugin 名稱、版本、生效的設定、每筆輸入的 id 與指紋。

- 指紋和上次成功時相同：不執行。
- 指紋和上次失敗時相同：不自動重試。要改設定、換 plugin 版本，或由人重跑。
- 服務斷線不算失敗。見第 9 節。
- 送給 model 的內容和之前相同時，gateway 直接回傳快取的結果。快取以 data project 為界。

紀錄的 id 含內容的雜湊。內容相同，id 就相同。這是「加入新文件時舊的分群可以沿用」的基礎。指紋與 id 的欄位見 [06-data-model.md](06-data-model.md)。

### 2.3 提交前的檢查

| 檢查 | 不通過時 |
|---|---|
| `support` 只能指到這次的輸入 | 移除那筆引用，記 warning `support_not_in_inputs` |
| `support` 不能是空的 | 那一筆不提交，記 error `empty_support` |
| `core/` type 的 payload 符合 `kmp.types` 的 schema | 那一筆不提交，記 error `payload_schema` |
| `origin` 與取得方式相符 | 那一筆不提交，記 error `origin_mismatch` |
| 每筆輸入都被引用，或列為略過 | 記 warning `input_unaccounted`。Cluster 階段不查 |

位置只放在 `lineage.locators`，由框架沿 `support` 算出。payload 裡沒有頁碼與座標。所以在文件前面插入一頁，不會改變後面內容的指紋。

## 3. Extract：讀出每頁的元素

### 3.1 輸入與輸出

輸入是來源檔（`core/source@1`）。輸出是一頁一頁的元素，分成兩層：

- 共用層：`core/node.text`、`table`、`picture`、`chart`、`container`、`page_image`、`ocr`、`figure_type`、`figure`、`structure`。後面的階段只讀這一層，所以不必知道檔案的格式。
- 格式專屬層：`pptx/connector`、`pptx/shape`。manifest 以 `internal_types` 宣告，其他階段讀不到。

每筆元素的 `origin` 寫它怎麼來的：`native`（檔案裡的原文）、`ocr`、`model`、`program`。

例子：平台從 A 讀出第 4 頁的批號表格、第 3 頁的圖表、第 3 頁的備忘稿，以及第 6 頁的監控畫面截圖。

### 3.2 哪個 plugin 讀哪種檔

| Plugin | 讀的檔 | 一頁是什麼 | 位置怎麼顯示 |
|---|---|---|---|
| `core.extract.pptx` | pptx、ppt | 一張投影片 | 第 N 頁 |
| `core.extract.pdf` | pdf | 一頁 | 第 N 頁 |
| `core.extract.sheet` | xlsx、xlsm、xls、csv | 一個 sheet。csv 整檔一頁 | sheet「名稱」 |
| `core.extract.text` | txt、md | 依標題與大小切出的一段 | 第 N 行起 |
| `core.extract.aas` | json，只限 AAS metamodel V3 | 總覽一頁、語意一頁、每種 submodel 一頁。太大時分成數頁 | 頁的名稱，例如「TechnicalData」 |
| `core.extract.image` | png、jpg、jpeg、webp、tif、tiff、svg | 一張影像。TIFF 一個 frame 一頁 | 影像、第 N 個 frame |

各格式的主要規則：

- **pptx**：以讀者看到的畫面為準。畫布外、標為隱藏、被完全蓋住的內容不輸出，各留一筆 info。隱藏的投影片與備忘稿照常讀出，標為 `visibility: retained`。母片與版面配置上的內容一份文件只記一次。
- **pdf**：每次把一頁送到 OCR 服務的 `/document`。有文字層的頁是 `native`。沒有可用文字層的頁改用整頁 OCR，標為 `ocr`。
- **txt、md**：估計 token 是中日韓字數加上其他字元數的一半。相鄰的小段合併到 `page_target`，超過 `page_max` 時切開。很長的一行依句末、標點、空白的順序找切點。
- **試算表**：隱藏的 sheet、列、欄預設不輸出。註解預設輸出內文，不輸出作者。
- **AAS 的 JSON**：每個元素是元素表的一列。列帶資產、submodel、路徑、值與單位。取用方用 `select` 查列。定義與說明放在 `semantics` 表，文字搜尋找得到。其他 JSON 都拒收。要由自己的 Compose 讀其他 JSON 時，在 project 的設定關掉它，見 [03 第 9.7 節](03-write-a-pipeline.md)。細節見 [08-plugins.md](08-plugins.md#core-extract-aas)。
- **影像**：平台轉成去掉 metadata 的 PNG。長邊超過短邊 3 倍時切成重疊的片。
- **編碼**：沒有 BOM 時，依設定 `encodings` 的順序嚴格解碼，預設是 utf-8、cp950。
- **讀不到的內容**：SmartArt、公式、動畫、註解、xlsx 以外的嵌入物件留下 `unsupported_*` 的 warning。

逐格式的完整情況見 [design.md 第 4 節](../../openspec/changes/general-pipeline-formats/design.md)。

### 3.3 試算表：清單或報表

一張表是清單還是報表，決定後面怎麼處理。`kmp.sheets.judge` 依序判斷，第一條成立就決定：

1. 設定 `layout_overrides` 有指定：照指定。
2. 來源是 csv，或區塊是 Excel 的 Table 物件：清單。
3. 有總計列：報表。
4. 下列條件全部成立：清單。否則：報表。
   - 表頭剛好一列，而且沒有空的表頭。左右最外側各兩欄可以是空的。
   - 資料至少 20 列，沒有合併的 cell。
   - 每欄至少 90% 是同一種型別。

- 報表的每一列變成一筆事實。
- 清單的列不逐列變成事實。取用方用 `select` 查列。

每張表留一筆 info `table_layout`，寫出判斷結果。判斷錯時用 `layout_overrides` 改。例如 `[{file: "季報*.csv", layout: report}]`。

例子：C 只有 6 列，所以是報表。6 列變成 6 筆事實。

### 3.4 圖片怎麼變成文字

```mermaid
flowchart LR
  P[圖片] --> O[OCR]
  P --> T[圖片分類]
  O --> F[圖片描述]
  T --> F
  T -- 類型是 table --> X[貼圖表格]
  O --> F2[程式核對數值]
  F --> F2
```

1. `core.extract.ocr` 把圖片送到 OCR 服務。小圖先放大，最多 3 倍。預設不送 pdf 的整頁影像（D267）。
2. `core.extract.figure_type` 問視覺 model 圖片的類型。例如表格、圖表、流程圖、截圖、商標。
3. `core.extract.figure` 依類型用不同的提示詞描述圖片。類型是 `logo` 的不描述。
4. `core.extract.table_image` 把類型是 `table` 的圖片送到 OCR 服務的表格辨識。這一步不用生成式 model。
5. `core.extract.blocks` 依位置算出元素的關係：流程、儲存格、群組、包含。它不呼叫 model，而且只對 pptx 有作用。

圖片描述有兩個方向的核對，不符時合併成一次重問：

- OCR 讀到的數字與英數詞，描述要有。比對英數詞時不計空白、連字號與底線。重問後仍缺時記 warning `ocr_not_covered`。
- 描述裡的數值，OCR 要讀得到，或標成估讀值（≈）。重問後仍不符時記 warning `figure_number_unsupported`。描述保留，數值列在 `unsupported`。後面的階段不拿它當依據。

類型是 `chart` 的圖還有一個核對：表格有數值時，要寫出每個值屬於哪個名稱。缺名稱時也併入同一次重問。重問後仍缺時記 warning `figure_values_unpaired`，後面的階段不配對這些值（D282）。

重問後，程式數兩次描述的「漏字加沒有依據的數值」。第二次比較少時才留第二次，否則留第一次（D268）。

例子：A 第 6 頁的截圖寫著量測值 92 mTorr。OCR 也讀到 92，所以描述裡的 92 可以用。描述寫成 95 時，程式要求 model 重看。

model 回答「看不到圖片」時最多再問 2 次。仍看不到時記 error `figure_not_seen`。OCR 服務拒絕單張圖（4xx，429 除外）時，只略過那張圖，其他圖照常。讀字時記 warning `ocr_failed`，辨識表格時記 warning `table_failed`。服務的引擎名稱和 plugin 不符時不算單張圖的問題，plugin 會失敗，見 [05-operate-and-test.md](05-operate-and-test.md) 第 8.1 節。

### 3.5 表格的來源與底色

| 來源 | 怎麼讀 | `origin` |
|---|---|---|
| 檔案的原生表格 | 程式讀檔 | `native` |
| pptx 內嵌的活頁簿 | 程式讀嵌入時顯示的範圍，值取顯示的值 | `native` |
| 貼成圖片的表格 | OCR 服務的表格辨識 | `ocr` |

規則在 `kmp.tables`。從影像判讀的底色只保留有意義的：表頭、黑白灰、隔列變色不記。pptx 檔案裡寫明的色碼照原樣記下。xlsx 的底色不讀。貼圖表格辨識不到表格時記 `table_not_read`。表格範圍內有 OCR 文字沒進表格時記 `table_ocr_not_covered`。

### 3.6 簡報上的標記與顏色

作者常在投影片上加圈、框、箭頭、打勾與紅黃綠燈。這些圖形本身沒有文字，要和旁邊的內容一起看才有意思。兩個 plugin 負責讀它們，預設都有裝（D290）。它們只處理 pptx 與 ppt。

| Plugin | 做什麼 |
|---|---|
| `core.extract.render` | 用 LibreOffice 把需要看畫面的投影片轉成頁面影像，並記下每個字的位置 |
| `core.extract.marks` | 依位置與顏色判斷標記標到什麼。程式判斷不出來的才問視覺 model，一頁最多問一次，核對不通過時重問一次 |

例：表格的「燈號」欄只有一個綠色圓點。程式在那一列的事實寫「燈號：綠色圓點」。頁上有圖例時加上「（和『運作中』旁邊的圖形同色）」。

- 程式只寫看得到的顏色，不解釋顏色的意思。
- 顏色只是裝飾時不寫。例如同色的項目符號、時間軸上的圓點、跨頁重複的圖形。
- 沒有需要看畫面的頁時，不啟動 LibreOffice，記 info `render_skipped`。
- 沒有 LibreOffice 時跳過轉圖，記 warning `render_unavailable`。其他內容照常處理。燈號與底色仍讀得到，圈、框、底線與勾選讀不到。
- PDF 沒有這些結果，因為 PDF 的圖形沒有讀出來。
- 程式判斷的標記由程式寫成事實，不經過 model，見第 4.2 節。

怎麼關掉與多花多少時間，見 [samples/pipeline/README.md](../../samples/pipeline/README.md) 的「簡報上的標記與顏色」。

**預設沒有裝的兩個 plugin。** 要用時加進 `run.py` 的 `PLUGINS`。

| Plugin | 做什麼 | 核對 |
|---|---|---|
| `core.extract.highlight` | 判斷底色與螢光標示的意思 | 說明的原文要在頁上找得到。不通過記 `highlight_unresolved` |
| `core.extract.page` | 看整頁影像，找元素之間的關係與沒有元素對應的內容 | 引用的元素要存在。不需要看的頁記 info `page_not_read` |

它們沒有進預設的理由：

- `highlight` 在 10 頁的資料上多約 7 次呼叫。它多抓到的主要是沒有圖例的燈號，這些現在由程式寫出。
- `page` 在同一份資料上，省成本的設定下沒有呼叫 model。量測見 [07-measurements.md](07-measurements.md) 第 3.9 節。

加裝 `core.extract.page` 時改兩個設定，因為它要看每一頁：

- `core.extract.ocr` 的 `page_images` 改成 `True`。
- `core.extract.render` 的 `when_needed` 改成 `False`。

### 3.7 外部工具

| 內容 | 工具 | 沒有工具時 |
|---|---|---|
| ppt、xls | LibreOffice（`soffice`） | 拒收 `converter_missing` |
| pptx 的頁面影像 | LibreOffice | 沒有影像，warning `render_unavailable`。其他內容照常處理 |
| EMF、WMF 圖片 | LibreOffice | 沒有內容可讀，warning `unsupported_image`。pptx 仍保留原檔，試算表略過那張圖 |
| svg | Python 套件 `resvg_py`，沒有時用 LibreOffice | 只留 SVG 的文字，warning `svg_render_failed` |

- 轉檔的程式是 `kmp.office`。每次用自己的暫時 profile，關掉 macro 與外部連結。暫時 profile 從準備好的 profile 複製，見 [05-operate-and-test.md](05-operate-and-test.md) 第 1 節。LibreOffice 低於 24.8.4 時記 warning `office_outdated`。
- xls 轉檔時 LibreOffice 會重算公式。用到隨時間改變的函式或外部參照的 cell 留空，記 warning `legacy_recalculated`。
- 轉過的文件有 info `converted_from_legacy`。
- `KMP_NO_TOOLS=1` 讓程式當作沒有這些工具，用來重現伺服器的情況。

### 3.8 拒收

檔案不合格時，讀檔的 plugin 丟出代碼，那份文件沒有輸出。處理報告列出原因與建議。規則在 `kmp.safety`。

| 類別 | 代碼 |
|---|---|
| 檔案有問題 | `empty_file`、`corrupt_file`、`format_mismatch`、`encrypted`、`strict_ooxml`、`text_encoding_unknown`、`image_mode_unsupported` |
| JSON 不能讀 | `json_not_aas`（不是 AAS，或是 Value-only 的寫法）、`aas_v2_unsupported`、`aas_invalid`、`json_duplicate_key`、`json_invalid_number`、`json_too_deep` |
| 安全上限 | `too_large`（100 MB，SVG 是 10 MB）、`zip_limits`、`xml_dtd`、`too_many_cells`（1,000,000）、`image_too_large`（89,478,485 像素） |
| 成本上限 | `too_many_pages`（文字 500 頁、TIFF 200 頁）、`too_many_rows`（200,000）、`too_many_cols`（256） |
| AAS 的上限 | `too_many_elements`、`too_many_cells`、`too_much_text`、`too_many_tables`、`too_many_ids`。值見 [08-plugins.md](08-plugins.md#core-extract-aas) |
| 轉檔 | `converter_missing`、`conversion_timeout`、`conversion_failed` |

成本上限預設拒收。AAS 的上限只能拒收。其他格式設定 `on_limit: truncate` 時只處理前面的部分，並留下 warning。預設拒收的理由：截斷的 artifact 看起來完整，取用方不會發現少了內容。

### 3.9 圖片的成本

| 呼叫 | 每張圖的次數 | 不送出的圖 |
|---|---|---|
| OCR 服務 | 1 | 短邊小於 16 px。相同的圖只算一次 |
| 圖片分類（視覺 model） | 1 | 短邊小於 16 px，或面積小於頁面的 0.3% |
| 圖片描述（視覺 model） | 1，核對不通過時加 1 | 同上，加上 `logo` 類型 |
| 貼圖表格（OCR 服務） | 類型是 `table` 時 1 | 其他類型 |

- 單獨上傳的影像不看面積。
- pdf 的整頁影像不送 OCR（D267）。`run.py` 的 `PROFILE` 把 `core.extract.ocr` 的 `page_images` 設成 `False`，因為只有 `core.extract.page` 讀這份結果。掃描頁的文字由 `core.extract.pdf` 讀出，不受影響。
- 圖片分類、圖片描述、貼圖表格可以在設定關掉。
- OCR 不是選用的 plugin，不能用設定關掉。要完全不讀圖片時，從 `PLUGINS` 拿掉四個圖片 plugin，也從 `PROFILE` 拿掉 `core.extract.ocr`。那時影像檔沒有知識。

各樣本的呼叫次數見 [samples/pipeline/README.md](../../samples/pipeline/README.md) 的「圖片的成本」。

## 4. Densify：拆成一句一件事

### 4.1 為什麼要拆

一頁投影片常常講好幾件事。整頁放進檢索時，讀者查一件事會拿到整頁。跨檔案比對時，也要以「一件事」為單位才比得起來。

Densify 有兩個 plugin，兩種輸出並存：

| Plugin | 輸出 | 用途 |
|---|---|---|
| `core.densify.basic`（必要） | 頁單元 `core/unit.page@0`，一頁一筆，帶 `text` 與 `tables` | 給需要整頁或表格的 Compose。不呼叫 model |
| `core.densify.facts`（選用） | 原子事實 `core/unit.fact@0`，一句一筆 | 分群、綜合、發佈的依據 |

### 4.2 不同內容怎麼拆

| 內容 | 怎麼拆 | 呼叫 model |
|---|---|---|
| 一般表格 | 一列一筆，寫成「表頭：值；表頭：值」。空白寫「無」。空白的 cell 有程式讀出的標記時，寫看到的標記，例如「紅色方塊」（D290）。合併的 cell 註明「同上」「同左」 | 否 |
| 判斷不出表頭的表格 | 整張一筆，warning `table_header_unclear` | 否 |
| 資料清單 | 一筆表說明：欄名、型別、筆數、最小與最大、常見值、3 列樣本 | 否 |
| 清單中平均超過 30 字的文字欄 | 與鍵欄一起，一列一筆 | 否 |
| 程式讀出的標記（圈、框、底線、色塊、箭頭、勾選、燈號） | 一個標記一筆。一頁超過 20 句時，其餘的每 10 句合成一筆，記 info `fact_marks_joined` | 否 |
| 其他內容 | 一頁問一次，model 回覆事實與引用的元素 | 是 |

例子：

- A 第 4 頁的一列變成「批號：LT-24107；日期：10/09；缺陷數：58；良率：88.5%；處置：重工」。
- A 第 2 頁的一句變成「W42 更換 O-ring 後，缺陷數降至 23，良率回到 95.8%」。這一頁沒有寫 EX-07，所以 model 加上 EX-07 時不會通過核對。
- 一個圈圈住「晚上九點」時，變成「閱覽室使用公告：文件用圈標出『晚上九點』，原文是『平日開放到晚上九點，假日提早兩小時』」。程式不解釋作者為什麼圈它。
- A 第 3 頁的備忘稿變成「〔備忘稿〕W41 的缺陷數 58 是近一年最高值」。

隱藏的投影片前面加〔隱藏的投影片〕。這兩種事實都帶 `visibility: retained`。

一份文件的各頁同時問，上限是 `KMP_WORKERS`（D270）。結果依頁序合併。真模型同時回答多頁時，少數句子的寫法可能和逐頁問時不同。

### 4.3 程式怎麼核對

`kmp.reading.unsupported` 比對事實與它引用的元素。下列內容要在引用的元素或頁標題裡找得到：

- 數字、日期、百分比與單位。寫法先正規化再比。
- 含數字的代號，以及全大寫的縮寫。
- 估讀值要保留「≈」或「約」。
- 標成〔未核對〕的數值不能當依據。
- 單位的萬、億、千可以寫在別處（D283）。程式認得括號裡的「（萬元）」、「單位：萬元」與「以萬元為單位」，也認得只寫「萬元」的一行或一格。

單位寫在別處時，程式這樣決定它屬於哪些數值：

1. 先看同一格或同一句。
2. 再看表格同一欄的上方與同一列的左方。
3. 最後看表格外的標題或圖的軸標題。
4. 分不出是萬元還是元時，不放寬。

例子：表頭是「損益（萬元）」，格內是 12.4。「12.4 萬元」與「124,000 元」都通過。「12.4 億元」、「12.4 元」與「12.4 萬人」都不通過。表頭是「損益（元）」時，「12.4 萬元」不通過。

例子：A 寫「O-ring 更換週期由 6 個月縮短為 4 個月」。model 寫成「縮短為 3 個月」時，元素裡沒有這個 3，程式丟掉這一句並重問。

### 4.4 核對不通過時：每頁重問一次

三種問題合併成同一次重問，每頁最多一次。重問的回覆要通過同樣的核對。

1. 核對不通過的事實。
2. model 沒有提到的元素。
3. model 略過、但有 8 個詞以上的正文。標題不算正文。

為了減少誤擋，程式先做這些整理：

- 同一位置、同樣文字在 3 頁以上出現時，視為版面文字。帶頁碼的不問 model，不帶頁碼的只在第一次出現的頁問。
- 句首與括號裡的元素代號（`n3`）、自己這頁的「第 N 頁」由程式去掉。
- 引用錯元素、但內容在別的元素找得到時，程式改正引用，記 info `fact_refs_repaired`。

重問後仍沒有解決的內容：

| 代碼 | 級別 | 意思 | 影響 |
|---|---|---|---|
| `fact_rejected` | warning | 一筆被丟掉的事實，帶整句與原因 | 不影響狀態 |
| `fact_content_skipped` | warning | model 兩次都略過的正文，帶理由 | 不影響狀態 |
| `input_unaccounted` | warning | 沒有交代的短文字 | 不影響狀態 |
| `fact_content_lost` | warning | 沒有事實、也沒有略過理由的正文。程式用原文補一筆事實（D265） | 不影響狀態 |
| `fact_reply_invalid` | error | 回覆不是合格的 JSON。程式先把元素切兩半各問一次 | 檔案狀態 `partial`，新版不自動取代舊版 |
| `no_fact` | error | 這一頁沒有任何事實通過。程式補的原文不算 | 同上 |

程式補的事實是主題加上完整的原文，`origin` 是 `program`。它可能缺前後文，例如沒寫是哪一台機台。頁上剛好只有一個正文，而且程式已補上它時，不記 `no_fact`。

### 4.5 `derived`：標出不是原文的依據

事實引用 OCR 或圖片描述時，payload 帶 `derived`：

- `ocr`：依據是 OCR 讀出的文字。
- `figure`：依據是圖片描述。
- `chart_estimate`：依據是圖上估讀的數值。

`derived` 一路帶到 artifact。讀者在標題看到「（含圖片判讀的數字）」或「（含 OCR 讀取的文字）」。

## 5. Cluster：跨檔案分主題

### 5.1 輸入、輸出與目的

`core.cluster.topics` 讀整個 project 的事實，把講同一個對象的事實放在一起。輸出是 `core/relation@1`，一個主題一筆。

- 主題依對象分，不依文件、時間或數值的種類分。
- 每筆事實恰好在一個主題。沒有合適主題的事實放進固定的主題「其他內容」。
- 所以每筆 Densify 產生的事實都會發佈，包括分群失敗的事實（D258）。

例子：「O-ring 更換週期」這個主題會收到三種來源的事實。它們是 A 第 9 頁的表格列、B 第 10 頁表格中寫「PM cycle 6 → 4 個月」的那一列、C 的 6 列更換紀錄。三個檔的格式不同，到這裡都是同一種事實。

### 5.2 步驟

```mermaid
flowchart TD
  I[全部的事實] --> K{上次已經分過？}
  K -- 是 --> Q{主題要重新分？}
  Q -- 否 --> R[留在原主題]
  Q -- 是 --> P
  K -- 否 --> P[擬主題]
  P --> G[合併同義的主題]
  R --> G
  G --> A[歸類新的事實]
  A --> V{程式核對通過？}
  V -- 是 --> T[主題]
  V -- 重問後仍否 --> X[其他內容]
```

1. **沿用。** id 沒變的事實留在原主題，不問 model。5.4 與 5.5 節的兩種主題例外，它們的事實會重新分。
2. **擬主題。** 只看新的事實。每個來源最多取 200 筆（`propose_per_source`），依頁平均抽。這個上限避免一張大表主導全部的主題。
3. **合併。** 程式先挑出相似的配對，再問 model 是不是同一件事。有 embedding 服務時用 cosine，門檻 0.7。沒有時用字元 2-gram 的 Jaccard，門檻 0.1。最多 5 輪。兩個名稱都有代號、代號卻不同時，不送判斷。合併後，舊主題的名稱與說明優先。都是新主題時，留下排序在前的名稱。
4. **重整。** 沿用的主題中，單一來源的主題超過一半，而且有新事實時，舊主題之間也比對。發生時記 info `topics_reorganized`。
5. **歸類。** 每批事實問一次。主題清單太長時，每筆事實只列 embedding 最相近的 20 個候選。
6. **核對。** 每筆事實恰好出現一次，主題代號要存在。不通過時重問一次。

歸類的各批同時送出，上限是 `KMP_WORKERS`。擬主題與合併仍依序送，因為後一批要看前一批的結果（D261）。

### 5.3 「其他內容」

下列事實進入「其他內容」：

- model 說所有主題都不合適。這不是失敗，沒有 warning。
- 主題只有它一個成員。
- 歸類失敗：核對兩次都不通過，或提示太長沒有送出。

歸類失敗時，每筆事實記 warning `unit_not_grouped`，另記一筆合計 `units_not_grouped`。處理報告在受影響的檔寫出筆數。檔案的狀態不變，也不擋新版。下次執行 Cluster 時，「其他內容」的事實會重新分。

### 5.4 加入的順序會影響結果

分兩次加入 A 與 B，和一次加入 A 與 B，主題可能不同。建議第一次就上傳多份文件。第一次只有一批時，提示詞會說明之後還會加入更多文件，請 model 不要把不同對象併在一起。

程式會改正一部分早期的錯（D259）：

- 事實只來自一個來源的主題是**暫定**的。別的來源有相近的新事實時，這個主題的事實和新事實一起重新分。名稱可能改變。
- 「相近」是 cosine 達到 0.6（`provisional_similarity`）。沒有 embedding 時用字元 2-gram，門檻 0.1。
- 有兩個以上來源的主題照舊沿用，不會再拆開。
- 發生時記 info `provisional_regrouped`。

仍可能分錯的情況：

- 名稱相似的對象，例如 SB-11 與 SB-12，可能併在一起。
- 錯在最後一份文件時，沒有下一份文件來觸發重新分。

### 5.5 文件被取代或移除時

主題失去事實時，程式這樣處理名稱與說明（D260）：

- 清空主題的說明（`note`）。之後的執行也不補回。
- 名稱含有現有事實沒有的數字或代號時，不沿用這個名稱。事實重新分，記 info `outdated_label_regrouped`。
- 事實全部消失時，名稱的代號改和還沒有主題的事實核對。所以文件改版後，同一個對象仍可以用原來的名稱。

限制見 12.1 節。

## 6. Synthesize：寫出知識

### 6.1 輸入與輸出

`core.synthesize.topics` 讀每個主題與它的事實。輸出是 `core/knowledge.insight@0`，一句一筆。各主題平行處理。

| 種類 | 意思 | 例子 |
|---|---|---|
| `summary` | 這個主題講了什麼，最多一筆 | EX-07 的 O-ring 更換週期由 6 個月縮短為 4 個月 |
| `point` | 一個重點 | 更換前的 O-ring 已使用 5.5 個月 |
| `conflict` | 兩筆以上的事實互相矛盾，只標出，不判斷誰對 | 見 6.4 |

每筆的 `support` 只放它引用的事實。文字相同的事實先併成一筆，出處列出全部來源。例子：A 與 B 都寫同一句時，重點的出處有兩份文件。

### 6.2 程式核對

- 引用的事實代號要存在於這一批。
- 句子與說明裡的數字、代號要出自引用的事實。主題名稱與出處字串不算依據。
- 估讀值的規則和 4.3 節相同。
- `conflict` 至少引用兩筆，而且出處（來源與頁）不同。出處相同時，要由程式確認，見 6.4。只差在圖表估讀誤差（5%）內的不算。
- 每筆事實要被引用，或列為略過。

不通過時附上問題重問一次。重問後以第二次的回覆為底，再加上第一次已通過、第二次沒有再講到的句子（D262）。種類、陳述與 `note` 都相同的兩句合成一句，引用取聯集。比較時先統一日期的寫法（D265）。仍不通過的句子丟掉，記 warning `insight_rejected`。原來的事實仍在依據段落，所以內容不會因此消失。

### 6.3 同類紀錄由程式彙整

一張大表的每一列，model 常常各寫一個重點，讀者看不出整體。規則在 `kmp.series`，不呼叫 model。

例子：C 的 6 列只差在日期與量測值。程式寫成一筆重點：

```text
6 筆同一種表格列（表格第 2 至 7 列之間）：O-ring 更換：日期：〔2026-05-08 至 2026-10-09〕；機台：EX-07；
使用月數：〔4.0 至 5.9〕 個月；漏率：〔4.6 至 8.2〕 mTorr。〔 〕內是最小到最大。
```

**成立條件**（全部符合）：

- 同一個主題裡至少 5 筆（`series_min`。0 是不彙整）。
- 除了時間、鍵與量的數字，文字完全相同。
- 每筆至少有一個量，而且有時間、第 N 次，或表格裡每列不同的代號。

**寫什麼：** 筆數、列的範圍、時間範圍、每個量的最小與最大。50 筆以內在說明逐筆列值。超過時列出最小與最大在哪一筆。數字照原文，不寫平均與趨勢。`support` 是全部的原始事實。`origin` 是 `program`。

**不彙整的情況**（照原樣送 model）：

- 單位不同，或數字的寫法混雜。
- 估讀值。
- 同一對象、同一時間、同一個量有不同的值。
- 多寫了別的內容，例如警報或停機。

**例外不能被藏起來**，所以有兩個保底：

- 同一張表或寫法相近、卻沒有進入彙整的事實，model 沒寫到時，程式照原文寫成一筆重點。
- 離四分位數超過 3 倍四分位距的值，計入範圍，另外也照原文寫成一筆。

### 6.4 衝突

對象、量、時間、種類都相同，值卻不同，才是衝突（D239）。實際值與規格不同，或不同時間的值不同，都不是衝突。

合成資料 `samples/formats/g4-conflicts` 是給這項功能用的。例如同一台機台同一次的腔體壓力，一份寫 35.0 mTorr，另一份寫 38.5 mTorr。

**同一頁的衝突（D273）。** model 把同一頁的事實寫成 `conflict` 時，程式用 `kmp.series.contested` 確認。引用的每一筆都確認和另一筆互相矛盾，才留下。兩筆要符合下列條件：

- 除了數字，文字相同。標題也相同。
- 有代號或時間，而且代號與時間都相同。
- 至少一個數字不同，而且不是四捨五入造成的差。
- 不是估讀值。不同的數字不是流水號。
- 不只一個數字不同時，不同的數字裡沒有編號或條件，例如「第 1 班」「在 25 °C」。

程式不能確認時，照舊附上問題重問。句子沒有寫出每一筆的數值時，程式在 `note` 附上事實的原文。

主題太大、要分成多批時，兩筆矛盾的事實可能不在同一批。程式另外找配對：來源不同、有同一個代號、遮住數字後文字相近、數值不同。每對問 model 一次，每個主題最多 50 對。超過時記 info `conflict_pairs_truncated`。

### 6.5 大的主題分批

1. 事實依第一個代號排序，再切成每批最多 12,000 字。
2. 每批各自寫 `point` 與 `conflict`，引用只能指到該批。
3. 程式找跨批的衝突配對。
4. `summary` 由通過核對的句子另外問一次。句子合計太長時不寫，記 warning `summary_skipped`。

## 7. Compose：排成 artifact 的 part

| Plugin | part | 型別 | 內容 |
|---|---|---|---|
| `core.compose.knowledge` | `topics` | graph | 一個主題一點。`key` 是主題名稱，`description` 是主題的 `summary`，並標明未經審核。沒有 `summary` 時不寫 |
| | `insights` | retrieval | 一句知識一段。標題寫「模型綜合，未經審核」或「程式彙整，未經審核」。人看過的在發佈時改成「已經人工審核」（D292） |
| | `evidence` | retrieval | 主題裡的每筆事實一段 |
| `core.compose.sheets` | `sheets` | rdb | 資料清單的每一列，固定欄是 `source`、`page`、`row` |
| | `sheet_cards` | files | 一張清單一張說明卡 |
| `core.platform.report`（平台） | `report` | files | 處理報告。列出每個檔的狀態、頁數、事實數與問題 |

- `evidence` 讓 Synthesize 關閉或失敗時，讀者仍看得到依據。
- 主題的 `note` 不發佈，也不送進 Synthesize。
- 知識引用的紀錄已經不在時，不發佈那句知識，記 warning `knowledge_outdated`。這個 warning 只在執行紀錄，不在處理報告。
- `build` 從這些 part 做出 OKF 頁（`okf_*`）與檢索段落（`rag_chunks`）。只有 `rag_chunks` 有向量。
- 超過 200 列的表不逐列切成檢索段落。取用方用 `select` 查。
- 表說明與說明卡帶樣本列與常見值。資料不宜出現在檢索文字時，把 `sample_rows` 與 `top_values` 設成 0。
- 主題頁標 `review: none`。人看過這個主題與它的摘要時，發佈的內容標 `review: human-reviewed`（D292）。

例子：讀者查「O-ring 多久要換一次」。他先看到摘要，再看到 C 的彙整，往下是 A、B、C 的每筆依據與頁次。

publish、build、release 與查詢方法見 [04-artifacts-and-mcp.md](04-artifacts-and-mcp.md)。

## 8. 加入、改版、移除檔案

### 8.1 分批加入

例子：project 已有 A 與 B，之後加入 C。

| 階段 | 做什麼 |
|---|---|
| Extract、Densify | 只處理 C |
| Cluster | A、B 的事實留在原主題。只替 C 的事實擬主題與歸類 |
| Synthesize | 重跑。內容沒變的主題提示相同，命中快取。收到 C 的主題重問 |
| Compose | 重新輸出全部的 part 紀錄 |
| 發佈 | 多一個新版本。取用方要等 release 才讀到 |

只有一批的主題把新事實排在最後。多批的主題依代號插入，插入點之後的批重問。

上傳時先擋下兩種檔：

- 沒有 plugin 支援的副檔名，`rejected_format`。
- 內容和已上傳的檔完全相同，`skipped_duplicate`。

文字很像但不相同的檔照常處理，處理報告留 info `near_duplicate_of`。

### 8.2 取代

同名、內容不同的檔，上傳的人要選一個。沒有選時整批都不上傳（D250）。

```bash
uv run python samples/pipeline/run.py build --replace 檔案            # 取代同名的舊版
uv run python samples/pipeline/run.py build --replace=<來源id> 檔案   # 檔名改了：指定取代哪一份
uv run python samples/pipeline/run.py build --keep-both 檔案          # 兩份都有效
```

例子：B2 取代 B。

```mermaid
flowchart TD
  U[上傳 B2，指定取代 B] --> X[處理 B2 的 Extract 與 Densify]
  X --> Q{全部成功、沒有 error、有輸出？}
  Q -- 是 --> S[停用 B，改用 B2]
  Q -- 否 --> W[B 維持有效<br/>報告寫 supersede_waiting]
  W --> H{人看處理報告}
  H -- 可以接受 --> S
  H -- 不要新版 --> R[移除 B2]
  S --> C[重做 Cluster 到 Compose]
```

- 新舊兩版不會同時進入主題。等待時 project 層只讀舊版。
- warning 不擋切換。error 與選用 plugin 的失敗會擋，但人可以用 `accept` 接受。
- 必要的 plugin 失敗、還沒處理完、沒有輸出時，`accept` 也拒絕。
- 沒有 Extract 與 Densify 的 plugin 處理這個檔，而有 project 層的 plugin 直接讀它時，平台立刻切換（D295）。那個 plugin 之後失敗時，平台拒絕發佈，已發佈的版本不變。
- 沒有任何 plugin 讀得到的檔不能取代舊版。
- 切換之後不會自動換回來。
- 一份舊版只能被一個新版取代。還沒處理完又要改版時，取代最後上傳的那一版。

程式是 `pipeline.obstacles`、`pipeline.accept` 與 `pipeline.plan`。

### 8.3 移除與還原

```bash
uv run python samples/pipeline/run.py sources            # 查來源 id 與狀態
uv run python samples/pipeline/run.py accept <來源id>    # 接受有 error 的新版
uv run python samples/pipeline/run.py remove <來源id>    # 移除一份來源
uv run python samples/pipeline/run.py restore <來源id>   # 還原被取代或移除的來源
uv run python samples/pipeline/run.py build              # 重新處理並發佈
```

- 移除只停用，不刪除。檔案副本、處理結果、已發佈的版本都還在（D254）。
- 移除有效的版本時，更早的舊版不會自己回來。
- 有新版在等待時，不能移除舊版。先移除新版。
- 還原把舊檔當成新的一版上傳，遵守同樣的取代規則。沒有舊版在等時立刻生效。已有另一份同名的檔時拒絕。
- 移除最後一份來源後，`build` 發佈空的內容。

### 8.4 取用方什麼時候看到改變

上面的動作都不改變已發佈的版本。順序是：`build` 產生新版本，資料提供者執行 `release`，取用方才讀到新內容。鎖定舊版本的取用方仍讀得到舊內容。

切換後 Compose 的輸出仍指到停用的來源時，平台不發佈，並說明原因。人對舊版的修改會沿用到新版。對不上時平台也不發佈，並列出要確認的項目，見 [05-operate-and-test.md](05-operate-and-test.md) 第 4.4 節。取代或移除後，主題說明可能留下舊的內容，見 12.1 節。

## 9. 服務斷線：等待，不發佈

LLM、OCR、embedding 服務斷線時，平台不把單位記為失敗，也不發佈缺少內容的 artifact（D253）。

1. gateway 先重試，再等服務恢復。同一個服務最多等約 5 分鐘（D247）。
2. 仍沒有恢復時，那個單位不提交，維持 `pending`。
3. `run_rounds` 繼續處理其他文件的 Extract 與 Densify，不跑 project 層。
4. 最後丟出 `OutagePending`。`run.py build` 印出哪個服務、幾個單位、哪些檔，以結束碼 1 結束。
5. 服務恢復後再執行 `build`，不用帶檔案。已完成的單位不重做。

`publish_parts` 也檢查同一件事，所以自己寫的程式也不能跳過。等待取代舊版的新版不擋發佈，因為 artifact 不讀它。

用 Dagster 時，平台在第 1 次斷線後等 10 分鐘、第 2 次後等 60 分鐘再試。滿 3 次後由人重跑（D256）。

一份檔每次都讓服務當掉時，它會一直擋住發佈。處理方法見 [05-operate-and-test.md](05-operate-and-test.md) 第 6.4 節。

embedding 只在 `build` 做向量時斷線的話，內容版本已經在。執行 `run.py rebuild` 只重做這一步。

## 10. 設定

### 10.1 怎麼改

每個 plugin 的預設值在 `plugins/<目錄>/defaults.yaml`。project 只記錄改過的鍵。在 `run.py` 的 `PROFILE` 寫：

```python
PROFILE = {
    "core.extract.ocr": {"page_images": False},       # repo 原有的設定，要留著
    "core.extract.figure": {"enabled": False},        # 關掉選用的 plugin
    "core.synthesize.topics": {"series_min": 10},     # 只改一個值
}
```

再執行 `run.py profile` 與 `run.py build`。只有設定改變的 plugin 與它的下游會重做。

- 每次存整份設定，產生一個新版本。`rollback_profile` 退回舊的一版。
- 值寫 `null` 是移除那個鍵。清單整個取代，不合併。
- `trial(project, overrides, [來源id])` 試跑候選設定，不提交，回傳新增、消失、改變的紀錄 id。
- `refresh` 強制重跑一格，不讀快取。它在 `kmp_platform.driver`。
- `profile_status` 列出 project 改過、而平台後來也改了預設值的項目。
- 不合規定的設定在儲存時就被拒絕。

### 10.2 可以改與不能改

| 可以改 | 不能改 |
|---|---|
| 提示詞、門檻、上限、圖片類型清單（要保留 `other`）、選用 plugin 的開關 | 輸出的格式、知識的種類、程式核對 |
| model，只能選 manifest 列出的 | 關閉必要的 plugin |

### 10.3 主要的設定

| Plugin | 鍵 | 預設 | 作用 |
|---|---|---|---|
| `core.extract.text` | `page_target`、`page_max`、`node_max`、`split_level`、`max_pages` | 1000、1500、500、2、500 | 切頁的大小與上限 |
| `core.extract.sheet` | `list_max_rows`、`max_cols`、`max_cells` | 200000、256、1000000 | 大小上限 |
| | `hidden`、`comments`、`layout_overrides` | exclude、include、空 | 隱藏內容、註解、清單或報表 |
| `core.extract.aas` | `enabled` | `true` | 設成 `False` 時不讀 JSON |
| | `max_elements`、`max_cells`、`max_text_bytes`、`max_tables`、`max_ids`、`max_depth` | 520000、6200000、60000000、500、20000、32 | 大小上限 |
| `core.extract.image` | `max_side`、`tile_aspect`、`tile_height`、`tile_overlap` | 8000、3、1.8、0.1 | 縮小與長擷圖切片 |
| `core.extract.ocr` | `min_side`、`min_confidence`、`enlarge_to`、`enlarge_max` | 16、0.8、2000、3 | 小圖與低信心值 |
| | `page_images` | `true`。`run.py` 設成 `False` | 整頁影像要不要做 OCR |
| `core.extract.figure` | `min_area`、`types`、`max_tokens`、`reasoning` | 見 `defaults.yaml` | 每種圖片類型可以有自己的提示詞 |
| `core.densify.facts` | `sample_rows`、`top_values`、`long_text_chars` | 3、3、30 | 清單的表說明 |
| `core.cluster.topics` | `unit` | `fact` | `page` 是以頁分群 |
| | `propose_per_source`、`merge_similarity`、`merge_similarity_ngram`、`merge_rounds` | 200、0.7、0.1、5 | 擬主題與合併 |
| | `assign_candidates`、`reorg_single_source_ratio` | 20、0.5 | 歸類的候選數、重整的門檻 |
| `core.synthesize.topics` | `series_min` | 5 | 程式彙整的最少筆數 |
| | `conflict_similarity`、`conflict_pairs_max` | 0.1、50 | 跨批衝突 |
| Cluster 與 Synthesize | `batch_chars`、`prompt_chars` | 12000、40000 | 每批與每次呼叫的字數上限 |
| `core.compose.sheets` | `sample_rows`、`top_values` | 3、3 | 說明卡的樣本 |

門檻多數依合成資料選定，真實文件可能要調整。`reorg_single_source_ratio` 在量測時沒有觸發過，沒有依據。量測見 [07-measurements.md](07-measurements.md)。

### 10.4 關掉一段會怎樣

| 關掉 | 結果 |
|---|---|
| `core.extract.figure` | 圖片只剩 OCR 的文字 |
| `core.extract.figure_type` | 每張圖都用 `other` 的提示詞。貼圖表格不會辨識 |
| `core.densify.facts` | 沒有事實。要把 Cluster 的 `unit` 改成 `page`，才有主題 |
| `core.cluster.topics` | 沒有主題、知識與依據。資料清單照常 |
| `core.synthesize.topics` | 主題頁只列依據 |

## 11. 文件很多時，提示會不會太長

每次呼叫都有上限，大的內容分批處理。

| 呼叫 | 一次送出的內容 | 上限 |
|---|---|---|
| Densify | 一頁的元素 | 由切頁大小控制 |
| 擬主題、歸類 | 主題清單加一批事實 | 一批 `batch_chars` |
| 合併主題 | 一批主題配對 | 一批 `batch_chars` |
| 綜合 | 一個主題的一批事實 | 一批 `batch_chars` |
| 跨批衝突 | 兩筆事實 | 每個主題最多 `conflict_pairs_max` 次 |

- Cluster 與 Synthesize 在送出前算字數。超過 `prompt_chars` 時不送出，記 warning `prompt_too_long`。
- 一筆事實超過一批時，送出的文字截短，記 warning `unit_clipped`。發佈的原文不變。
- 回覆不是合格的 JSON、而且一批有 8 筆以上時，切兩半各問一次。
- 這是字數，不是 token 數。實際 token 數看 gateway 的回報。

## 12. 限制

### 12.1 會影響使用者的已知問題

- **主題名稱可能留下舊說法。** 文件被取代或移除後，程式只核對名稱裡的數字與代號（5.5 節）。下列情況仍會留下舊內容：
  - 舊說法不是數字或代號，例如人名、「由值班長核准」。
  - 舊數值剛好也在這個主題的其他事實裡。
  - 主題在升級到 `core.cluster.topics` 0.8.0 之前就失去事實。它的名稱不會自動更正。
  - 主題沒有失去事實，但名稱提到別的主題的舊數值。
- **關係寫錯的句子可能通過核對。** 核對只看數字與代號有沒有出現。方向相反（由 95% 降到 93%）、中文數字（兩倍、三倍）、比較寫反都可能放過。
- **量級的單位可能套錯對象。** 圖的 OCR 文字沒有欄。標題寫「（萬元）」時，後面沒有單位的別種數值寫成萬元，也會通過（D283）。
- **有些量級寫法還不認得。** 英文的 k、M、million、thousand 只比原來的數字。「百萬」寫在數字後面時也一樣。「營收/萬元」這種斜線寫法不認得。表格最上面一列合併成「單位：萬元」時也不認得。正確的句子可能被擋。寫錯量級的句子可能通過。
- **用文字表示負值的句子會被擋。** 來源是 -8.6，句子寫「虧損 8.6」時不通過。
- **找不到的衝突。** 沒有代號或寫法差很多的矛盾，可能偵測不到。清單裡的列不進事實，也不比對。
- **同一份文件內的衝突。** 程式不另外找，只核對 model 寫出來的。同一頁的矛盾，程式不會確認沒有代號也沒有時間的對象。例如「本季平均良率為 98.5%」與「本季平均良率為 95.8%」。
- **不是衝突卻被標出。** 同一台車同一天的兩筆紀錄會標成 `conflict`。它們可能是兩趟車，要由人判斷。
- **長條圖的值可能配錯對象。** 圖片描述有時只列數值，沒有寫出對象。Densify 改依 OCR 的順序配對，所以可能配反。沒有檢查會擋下它。量測見 [07-measurements.md](07-measurements.md) 第 10.6 節。
- **主題的粗細不穩定。** 同一份事實重跑時，同類的對象有時合成一個主題，有時一個對象一個主題。量測見 [07-measurements.md](07-measurements.md) 第 5.6 節。改用向量分群沒有通過條件（D287），見第 5.7 節。
- **短的正文遺失時沒有 error。** 少於 8 個詞的內容只有 warning。同一個元素少掉的另一件事，只有 `fact_rejected`。
- **被丟掉的事實不在 artifact 裡。** 「每筆事實都會發佈」只包括通過 Densify 核對的事實。

### 12.2 程式彙整的限制

- 保底只看同一個主題。
- 對象只認英文字母加數字的代號。以名稱為鍵的表不彙整。
- 同一個量有兩種寫法時，分成兩個序列。
- 一筆彙整最多 2,000 筆事實。超過時切成幾筆。
- 保底可能和 model 寫的重點重複。

### 12.3 規模的限制

- 沒有 embedding 服務時，歸類送整份主題清單。約 600 個主題時會到上限（推估）。
- 主題的重整是兩兩比對。主題上萬時要改作法。
- 處理報告的近似比對也是兩兩比對。來源上千份時要改作法。

### 12.4 未實作

- 處理單位 `group`。
- 主題的人工合併與拆分、同義關係、次要主題、實體頁。
- 趨勢與平均。
- 第二層的語意核對。
- 框架層的數字檢查與自動重試。現在由各 plugin 自己核對。

## 13. 換掉一段時要遵守的契約

schema 在 `kmp.types.SCHEMAS`。

**主題 `core/relation@1`**

```json
{"origin": "model", "kind": "related", "members": ["<事實 id>", "<事實 id>"], "label": "O-ring 更換週期", "note": "EX-07 的 O-ring 更換週期與更換紀錄"}
```

- `support` 就是成員。`label` 在 project 內唯一，也是主題頁的檔名。
- 每筆事實最多在一個主題，而且要在某個主題裡。不在任何主題的事實不會發佈。
- Cluster 的 check 要出現在處理報告時，`target` 寫事實的 id。代碼的說明寫在 manifest 的 `check_notes`，不能含文件內容。

**知識 `core/knowledge.insight@0`**

```json
{"origin": "model", "kind": "point", "statement": "更換前的 O-ring 已使用 5.5 個月", "topic": "O-ring 更換週期", "derived": ["ocr"]}
```

- `kind` 是 `summary`、`point`、`conflict` 之一。`topic` 是主題的 `label`。`note` 與 `derived` 選填。
- `support` 是引用的事實。

**part 名稱。** `topics`、`insights`、`evidence` 是固定的，後兩個的 `part` 標籤與 part 同名。改了名稱，取用方的查法就失效。

怎麼寫自己的一段見 [03-write-a-pipeline.md](03-write-a-pipeline.md)。

## 相關文件

- 操作與故障處理：[05-operate-and-test.md](05-operate-and-test.md)
- 指令與實例：[samples/pipeline/README.md](../../samples/pipeline/README.md)
- 設計的理由與數字依據：[general-pipeline-formats/design.md](../../openspec/changes/general-pipeline-formats/design.md)
- 決策紀錄：[design-notes.html](../../design-notes.html)
