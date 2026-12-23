## Why

預設 pipeline（`samples/pipeline/`）現在只收 PPTX 與 PDF。pipeline 是把文件逐段處理成 artifact（取用方讀的成品）的流程。使用者要讓所有人都能用它。所以它要收下列 16 種副檔名，並產生一份 OKF artifact：

ppt、pptx、pdf、xls、xlsx、xlsm、csv、txt、md、jpeg、jpg、png、tif、tiff、svg、webp。

OKF artifact 由四種 meta type（part 的型別）的 part 組成：retrieval、rdb、graph、files。part 是 artifact 的組成部分。

目標從問題本身推導：對任何使用者的任何輸入檔，pipeline 都要產生正確、可追溯出處、可查詢的知識。做不到的部分要明確回報。不能無聲略過。

第二版依四份研究報告修改。研究的依據與實驗整理在 `docs/experiments/general-pipeline-research.md`。未決的題目由協調者依研究決定，使用者授權協調者決定。每個決定的選項與理由寫在 design。

## What Changes

新的 Extract plugin（plugin 是 pipeline 裡做一件事的程式）：

- `core.extract.text`：txt、md。頁依標題切、小段合併、大段均分，上限用估計 token。md 用 markdown-it-py 解析。
- `core.extract.image`：png、jpg、jpeg、webp、tif、tiff、svg。一張影像一頁，長擷圖切成重疊的片。SVG 用標準函式庫的 pyexpat 防護解析，用 resvg 轉圖。
- `core.extract.sheet`：xlsx、xlsm、xls、csv。

新的 Compose plugin：

- `core.compose.sheets`：資料清單寫成 rdb part 的資料列，另外輸出每張表的表卡（files part 的 Markdown）。Agent（向平台查資料的 AI 程式）用 MCP 的 `select` 查資料列。

修改既有的 plugin：

- `core.extract.pptx`、`core.extract.render`：也處理 ppt。內嵌 workbook 改用共用的數字格式化函式。開檔前做 zip 檢查，加密時拒收。
- `core.extract.pdf`：加密的 PDF 以固定代碼拒收。只有權限密碼的 PDF 照常處理。
- `core.extract.ocr`：單張圖的錯誤不擋整份文件。太小的圖不送 OCR。
- `core.extract.figure_type`、`core.extract.figure`：新增類別 `screen` 與 `code`，提示詞加變數 `{origin}`。
- `core.densify.facts`：清單不逐列變成事實，改產生一筆表說明。長文字欄逐列變成事實。事實帶 `derived` 標記。
- `core.densify.basic`：頁單元的表格帶種類與 sheet 名稱。
- `core.cluster.topics`：擬主題時每來源有取樣上限。合併重複做到沒有相似的主題。主題太多時先挑候選。記三個分布指標。
- `core.synthesize.topics`：核對依據只有引用的事實。跨批的 conflict 用候選配對逐對判斷。相同的事實併成一個代號。
- `core.compose.knowledge`：知識標出含圖片判讀的數字。同名的來源顯示 sha256 前 8 碼。

SDK（`packages/kmp-sdk`）：

- `kmp.reading`：數字核對改成數值正規化加 token 邊界，並核對估讀值「≈」。圖片描述中沒有核對過的數值加標記。
- `kmp.tables`：依 ECMA-376 的 number format 產生顯示字串。
- `kmp.safety`（新增）：大小、zip、XML（pyexpat 防護）、加密、編碼偵測、上限與拒收訊息。
- `kmp.office`（新增）：在加固設定下呼叫 LibreOffice。
- `kmp.types`：table 的 `layout`、事實的 `derived`、picture 的 `standalone` 等選填欄位。
- `kmp.plugin`：`StageContext` 加 `embed`。

平台核心（`pipeline.py`、`storage.py`、`artifact.py`、`formats.py`、`mcp_server.py`、`gateway.py`、`profile.py`、`control.py`、`access.py`）改三個檔：

- `pipeline.py`：plugin 可以經 `ctx.embed` 呼叫 embedding。
- `gateway.py`：OCR 服務斷線時丟出 `ServiceUnavailable`，處理單位之後重試。
- `artifact.py`：發佈時可以附上處理報告的 files part。

平台核心以外的平台模組：

- `kmp_platform/report.py`（新增）：每個來源的處理報告，包含沒有 plugin 認領的來源（warning `source_unclaimed`）。唯讀。
- `kmp_platform/show.py`：顯示處理報告。

`samples/pipeline/run.py`：裝新的 plugin。上傳前擋下不支援的副檔名與重複的檔。印出處理報告。`<project>/okf-knowledge` 加 `sheets`、`sheet_cards`、`report` 三個 part。

合成測試資料：八組，每組有已知的答案（design 第 11 節）。

## Capabilities

### New Capabilities
- `extract-text`：txt 與 md 的 Extract。
- `extract-image`：點陣影像與 SVG 的 Extract。
- `extract-sheet`：xlsx、xlsm、xls、csv 的 Extract。
- `sheet-records`：資料清單進 rdb part 與表卡，不變成逐列的事實。
- `pipeline-input-formats`：預設 pipeline 收 16 種副檔名，拒收其他格式，混合格式產生一份 OKF artifact。
- `processing-report`：每個來源的處理報告，進 artifact。

### Modified Capabilities
- `extract-pptx`：ppt 轉成 pptx 後照 pptx 處理。內嵌 workbook 用共用的格式化函式。
- `extract-pdf`：加密的 PDF 以固定代碼拒收。
- `gateway-services`：OCR 斷線時之後重試。plugin 經 `ctx.embed` 呼叫 embedding。
- `densify-facts`：數字核對以數值比對。估讀值的標記。`derived` 標記。
- `cluster-topics`：每來源取樣上限、重複合併、候選主題、分布指標。
- `synthesize-topics`：核對依據、跨批 conflict、相同事實的合併。
- `knowledge-compose`：含圖片判讀數字的標示。

## Impact

- 新增 `plugins/extract_text/`、`plugins/extract_image/`、`plugins/extract_sheet/`、`plugins/compose_sheets/`。
- 修改 `plugins/extract_pptx/`、`plugins/extract_render/`、`plugins/extract_pdf/`、`plugins/extract_ocr/`、`plugins/extract_figure_type/`、`plugins/extract_figure/`、`plugins/densify_facts/`、`plugins/densify_basic/`、`plugins/cluster_topics/`、`plugins/synthesize_topics/`、`plugins/compose_knowledge/`。
- 修改 `packages/kmp-sdk/src/kmp/`（`reading.py`、`tables.py`、`types.py`、`plugin.py`，新增 `safety.py`、`office.py`）。
- 修改平台核心 `pipeline.py`、`gateway.py`、`artifact.py`。每項的改動大小與理由見 design 第 9 節。
- 新增 `packages/kmp-platform/src/kmp_platform/report.py`，修改 `show.py`。
- 修改 `samples/pipeline/`（`run.py`、`README.md`），新增合成資料的產生程式。
- 既有的 pptx 與 pdf pipeline 的輸出會改變。要重跑的測試見 design 第 8.4 節。
- 文件：`docs/interfaces/default-pipeline.md`、`design-notes.html`。
- 外部工具：
  - LibreOffice（`soffice`）：ppt、xls、EMF 與 WMF。伺服器目前沒有，也沒有中文字型。使用者已同意安裝。需要它的測試在找不到時略過。
  - resvg（Python 套件 `resvg_py`）：SVG 轉圖。伺服器沒有對外網路，要用離線的 wheel。裝不了時改用 LibreOffice。
- 新的 Python dependency：`markdown-it-py`（repo 的環境已有，plugin 宣告）、`resvg_py`（新的）。
- 成本：影像需要 OCR 服務與 VLM（讀影像的語言模型）。pptx 與 pdf 的圖片也會多出 OCR 與描述的呼叫。圖片的提示詞改變後，既有的描述快取不再命中。
- 不在範圍內：
  - 平台在 publish 之後轉成 unified OKF。publish 是把 artifact 版本寫進 storage 的動作。
  - docx、ods、xlsb、gif、bmp、html 等其他格式。
  - 把 pipeline host 成 service。
  - 數值對但關係錯的陳述的第二層核對。這次只量測。
  - 帶密碼的檔案（第一版不接受密碼）。
