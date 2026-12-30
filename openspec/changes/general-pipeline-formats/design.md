## Context

本文是第二版。第一版的未決問題已由協調者依四份研究報告決定。使用者授權協調者決定，原話：「你直接研究最佳解然後使用opsx開發」。所以本文的每個決定都是「協調者依研究結果做的決定」，不是使用者逐項確認的結果。

依據的來源：

1. repo 的程式，附檔案與行號（2026-12-23 讀）。
2. 研究紀錄 `docs/experiments/general-pipeline-research.md`（以下稱「研究」，例「研究 2.14」指第 2.14 節）。它整理四份報告：報告 A（表格與資料清單）、報告 B（純文字、切頁、上限、編碼）、報告 C（影像、SVG、轉檔、加密）、報告 D（Cluster、Synthesize、去重、回報、驗收）。查證程度的標記沿用研究的寫法：〔讀了原文〕、〔子代理讀了原文〕、〔只讀摘要〕、〔做了實驗〕、〔讀了 repo 程式〕、〔推論〕。
3. 第一版引用的三份 Excel 研究報告（不在 repo 內），本文稱「Excel 報告 A、B、C」，與上面的報告 A 到 D 不同。

「沒有依據」表示：程式、文件與研究都沒有支持這個值。這種值都寫成設定，tasks 有量測的工作項。

名詞：

- stage：pipeline 的階段。共六個：Acquire（收檔）、Extract（擷取）、Densify（整理成單元）、Cluster（分群）、Synthesize（綜合）、Compose（組成 part）。
- 頁：一個來源檔內的容器序號。框架以 locator 的 `page` 記它。Densify 以頁為單元。
- 原子事實：`core/unit.fact@0`，一句只講一件事的陳述。本文簡稱事實。
- 頁單元：`core/unit.page@0`，一頁的全部內容。
- 主題：Cluster 的一群事實（`core/relation@1`）。
- check：plugin 回報的一筆 info、warning 或 error。
- 拒收：plugin 對整份文件丟出例外。框架把這個處理單位記為 failed。訊息只寫固定的原因代碼與數字，不寫檔案內容。
- 清單：一列一筆紀錄、有表頭的表。報表：其他的表。
- 表說明：程式為一張清單產生的一筆說明事實。表卡：表說明加樣本列與查詢範例的一頁 Markdown。
- 估計 token：中日韓字數加上其他字元數除以 2。它是推論，要用 gateway 回報的 token 數校正。
- LLM：大型語言模型。VLM：讀影像的語言模型。OCR：從影像讀出文字。embedding：把文字轉成向量。

## Goals / Non-Goals

**Goals:**

1. 對 16 種副檔名的任何輸入，產生正確、可追溯出處、可查詢的知識。做不到的部分以 check 或拒收明確回報。
2. Densify 之後的 stage 不認識格式。Extract 只輸出共用 node type。
3. 每一個設計選擇列出選項、選擇與理由，並指向研究的章節。
4. 程式簡潔：重用現有 plugin 與 SDK，不加沒有第二個使用者的抽象。
5. 平台核心只做研究證明必要、而且其他位置做不到的改動。

**Non-Goals:**

- publish 之後的 unified OKF、embedding 管理、ontology 管理。
- 把 pipeline host 成 service。
- docx、ods、xlsb、gif、bmp、html 等格式。它們在 `run.py` 被擋下並回報。
- 數值對但關係錯的陳述的第二層核對。這次只量測（第 13 節）。
- 接受密碼。

## 0. 決策紀錄

下表是協調者的決定。理由的細節在各節。

| # | 題目 | 選擇 | 本文 | 研究 |
|---|---|---|---|---|
| 1 | plugin 呼叫 embedding | `ctx.embed`，改 `pipeline.py` | 9.1 | 2.25 |
| 2 | 沒有輸出的來源 | warning `source_unclaimed`。讀程式確認不必改核心，放在新的唯讀模組 `report.py` | 9.2 | 2.28 |
| 3 | OCR 斷線 | 丟出 `ServiceUnavailable`，之後重試，改 `gateway.py` | 9.3 | 2.20 |
| 4 | 處理報告進 artifact | `artifact.py` 的保留 composer，發佈時產生 files part | 9.4 | 2.29 |
| 5 | 隱藏的列、欄、sheet | 預設不輸出，只記數量與位置。設定 `hidden: include` 打開 | 4.6 | 2.9 |
| 6 | Cluster 與 Synthesize | 研究的改動全部採用。沒有依據的參數寫成設定並量測 | 8 | 2.25、2.26 |
| 7 | md 解析 | markdown-it-py，plugin 宣告 dependency，加三個前處理 | 3 A15、4.3 | 2.12 |
| 8 | SVG 轉圖 | resvg（`resvg_py`）。裝不了時改用 LibreOffice | 3 A5、10 | 2.22 |
| 9 | 影像類別 | 新增 `screen`、`code`，提示詞加 `{origin}` | 4.4 | 2.17、2.19 |
| 10 | pptx 內嵌 workbook | 改用共用的格式化函式 | 7.3 | 2.6 |
| 11 | 數值對但關係錯 | 這次不實作第二層核對，只量測 | 13 | 2.26 |
| 12 | LibreOffice | 伺服器安裝（需要 sudo）。測試找不到工具時略過 | 10 | 2.23 |
| 13 | 其餘研究有明確建議的題目 | 照研究的建議 | 各節 | 各節 |

## 1. 從目標推導每個 stage 的需求

| Stage | 要做到的事 | 不做到的後果 |
|---|---|---|
| Acquire | 保存原檔的每一個位元組。辨識不支援的格式並回報。 | 出處無法回到原檔。不支援的檔案無聲消失。 |
| Extract | 讀出讀者看得到的全部內容，標出讀者看不到但作者保留的內容。每筆 node 帶穩定的頁與位置。讀不到的內容留 check。 | 知識缺漏或混入看不到的內容。出處錯位。 |
| Densify | 把一頁的內容變成可單獨閱讀的單元與事實。數字照原文，估讀值保留「≈」。 | 事實的數字與原文不符，或估計值變成確定的值。 |
| Cluster | 不論格式，把談同一件事的事實分在同一群。單一來源不主導。 | 同一主題的事實散在不同群，或被大量的單一來源淹沒。 |
| Synthesize | 只根據引用的事實寫知識，標出不同出處的衝突。 | 寫出沒有依據的數字。漏掉跨批的衝突。 |
| Compose | 每段知識可追回來源與頁。結構化的資料可以用 `select` 查詢。沒有進入知識的內容列在處理報告。 | 取用方查不到明細，看不到出處，也不知道缺了什麼。 |

### 1.1 推導出的四個原則

1. 原檔不改。轉檔與正規化都在 Extract 的 plugin 內做。理由：Acquire 逐位元保存副本（`pipeline.py` 第 134、140 行，D80）。
2. 每一種「讀不到」都要有固定的原因代碼，而且出現在處理報告。理由：使用者看不到原檔內部，Agent 看不到 `runs` 表。
3. 頁的編號只由原檔決定，不受設定影響。理由：Synthesize 以（來源、頁）判斷 conflict，Cluster 與 Synthesize 以（來源、頁）排序（`plugins/synthesize_topics/__init__.py` 第 65 到 68、85 行，`plugins/cluster_topics/__init__.py` 第 40 到 43 行）。
4. 數字寫成讀者看到的樣子，核對以數值比對。理由：LLM 讀到什麼就寫什麼。數值比對讓同一個值的不同寫法都通過（第 7.1 節）。

## 2. 讀程式確認的現況

### 2.1 Acquire

- `pipeline.upload` 只讀位元組、存成 blob、記下檔名與 sha256（`pipeline.py` 第 133 到 151 行）。它不看格式，也不檢查重複。
- Acquire 沒有 plugin 機制。`plan` 從 `STAGES[1:]` 開始排程。
- `upload` 的呼叫者除了 `run.py`，還有 `samples/graphrag/e2e.py`、`samples/dictionary/demo.py`、驗收測試的 driver。

### 2.2 格式 routing

- 宣告了 `formats` 的 document 層 plugin，只收副檔名在清單內的文件（`pipeline.py` 第 176 到 179 行）。
- 沒有任何 plugin 認領的副檔名，Extract 沒有輸出。`plan` 對空輸入記為 `ok`（第 230 到 231 行）。所以這份文件沒有任何 check。

### 2.3 `run.py`

- `PLUGINS` 列出要裝的 plugin（`samples/pipeline/run.py` 第 25 行）。`build` 依 `plan` 逐階段執行，只回報 status 不是 ok 的單位（第 57 到 62 行）。
- `artifacts()` 定義三份 artifact（第 38 到 42 行）。

### 2.4 現有 Extract plugin 能不能直接接受影像頁

OCR、圖片分類、圖片描述、貼圖表格四個 plugin 可以直接處理影像檔產生的 `core/node.picture`。條件是新的 plugin 把影像存成 PNG。

| Plugin | 對影像檔的限制 | 依據 |
|---|---|---|
| `core.extract.ocr` | 接受 png、jpeg、gif、webp、bmp、tiff。沒有 `formats`。非 optional。 | `plugins/extract_ocr/__init__.py` 第 8 行、manifest |
| `core.extract.figure_type` | 只接受 png、jpeg、gif、webp。提示詞只有 `{types}` 一個變數。 | `plugins/extract_figure_type/__init__.py` 第 8、13 行 |
| `core.extract.figure` | 只接受 png、jpeg、gif、webp。上下文只取同一頁的文字。 | `plugins/extract_figure/__init__.py` 第 18、115 到 129 行 |
| `core.extract.table_image` | 範圍框可以沒有。 | `plugins/extract_table_image/__init__.py` |

另外兩個事實：

1. Densify 只取對象是 `picture` 的 OCR。對象是 `page_image` 的 OCR 被略過（`kmp/reading.py` 第 68 到 69 行）。所以影像檔必須輸出 `picture`。
2. gateway 以影像的 sha256 當 OCR 快取的鍵（`gateway.py` 第 91 行）。

### 2.5 Densify 對「頁」的假設

| 假設 | 依據 | 對新格式的意義 |
|---|---|---|
| 每筆 node 的 `lineage.locators[0]` 有整數 `page`。 | `plugins/densify_facts/__init__.py` 第 63 行 | 每個新格式都要定義頁。 |
| 一頁的主題取第一筆 `title` 或 `heading`。 | 同檔第 73 到 74 行 | md 的頁要先輸出標題路徑。 |
| 表格由程式逐列拆成事實。 | 同檔第 81 到 98 行 | 大的 sheet 會產生大量事實。 |
| 事實以 `unsupported(body, topic + 引用的元素文字)` 核對。 | 同檔第 121 行 | node 越大，核對越寬鬆。 |

### 2.6 共用 type

- 容器與 locator 的 `kind` 有 `page`、`slide`、`sheet`、`document`（`kmp/types.py` 第 14 行，`kmp/contract.py` 第 13 行）。
- 保留內容的種類有 `hidden_container`、`notes`、`comment`、`revision`、`hidden_range`（`types.py` 第 7 行）。
- locator 可以帶 `range` 與 `anchor`（`contract.py` 第 11 到 19 行）。
- 合格檢查要求每個（來源、頁）都有一筆 container（`tests/conformance/extract.py`）。
- part 的名稱只能是小寫英數字與底線（`types.py` 第 91 行的 `PART_NAME`）。

### 2.7 依賴規則

- SDK 只能 import `kmp` 與標準函式庫（`tests/test_dependency_rules.py`）。
- plugin 不能 import `kmp_platform`（同檔，`BANNED` 的預設值）。
- plugin 之間不能互相 import。

### 2.8 plugin 拿得到的服務

- `ctx` 有 `model`、`ocr`（`read`、`table`、`document`）、`blob`、`map`、`log`、`metric`（`pipeline.py` 第 350 到 353 行附近的 `SimpleNamespace`）。
- 沒有 embedding。`gateway.embed` 存在，說明寫「由平台自己呼叫，不是 plugin 的 handle」（`gateway.py` 第 73 行）。
- `StageContext` 的說明寫「新增 handle 屬於 spec 變更」（`kmp/plugin.py` 第 93 行）。

### 2.9 服務失敗的處理

- gateway 的 `_post` 對逾時、連不上、429、5xx 重試兩次，之後丟出原本的例外（`gateway.py` 第 36 到 49 行）。
- `_execute` 只把 `services.ServiceUnavailable` 記為 `unavailable` 並保留待處理。其他例外記為 failed，同樣的輸入之後不重跑（`pipeline.py` 的 `_execute`，`plan` 第 228 到 229 行）。
- 所以 OCR 服務斷線時，文件記為 failed，服務恢復後不會自動補跑。

### 2.10 回報

- check 存在 `runs` 表，主鍵是（plugin, unit），重跑時覆蓋（`storage.py` 第 74 到 78 行）。
- Compose 讀的是紀錄，讀不到 check（`pipeline.py` 的 `_inputs`）。
- `publish_parts` 只選 composer 的 Compose 紀錄（`artifact.py` 的 `_select`）。

## 3. 架構決策

| # | 問題 | 選項 | 選擇 | 理由與依據 |
|---|---|---|---|---|
| A1 | ppt、xls 在哪裡轉檔 | (a) 上傳前在 `run.py` (b) 新增 Acquire plugin (c) 在 Extract plugin 內 | (c) | (a) 讓出處指向轉出的檔。(b) 要改 `pipeline.py` 的排程。(c) 只要在 `formats` 加上 `ppt`、`xls`。 |
| A2 | 影像用哪個 plugin 讀 | (a) 擴充 `core.extract.pdf` (b) 新增 `core.extract.image` | (b) | PDF plugin 依賴 OCR 服務的版面解析，影像不需要。 |
| A3 | 影像檔輸出哪些 node | (a) 只有 `page_image` (b) `container` 加 `picture` (c) 三者 | (c) | (a) 的 OCR 不進 Densify（2.4 節）。OCR 對兩筆 node 只算一次。 |
| A4 | 影像的儲存格式 | (a) 保留原格式 (b) 一律轉成 8-bit RGB 的 PNG | (b) | 圖片分類與描述不收 tiff。實驗確認：重新存成 PNG 且不傳 `exif=`、`xmp=`、`pnginfo=` 時，EXIF、GPS、XMP、`tEXt` 都消失（研究 2.21，〔做了實驗〕）。 |
| A5 | SVG 怎麼轉成點陣圖 | (a) cairosvg (b) resvg（`resvg_py`） (c) LibreOffice 轉 PDF 再用 pypdfium2 (d) rsvg-convert、Inkscape | (b)，退路 (c) | resvg 在 resvg 測試集通過 1,518 項，最高（〔子代理讀了原文〕）。它不執行 script，不發網路請求，在程序內呼叫。(a) 要系統的 cairo，有 SSRF 與 `<use>` 的 CVE。(c) 的 SVG 繪製品質沒有量測，每次要啟動 LibreOffice。(d) 文字繪製較弱。`resvg_py` 在伺服器裝不了時用 (c)（第 10 節）。研究 2.22。 |
| A6 | 不可信的 XML 怎麼防 | (a) defusedxml (b) 位元組事前掃描 `<!DOCTYPE`、`<!ENTITY` (c) 標準函式庫 pyexpat 加 handler (d) lxml | (c) | (b) 被 UTF-16 繞過，也拒收 Illustrator 的正常 SVG（〔做了實驗〕〔只讀摘要〕）。(a) 是新 dependency，三年沒有正式版。(d) 不能放進 SDK。(c) 擋下全部 6 個攻擊樣本（〔做了實驗〕）。研究 2.22。 |
| A7 | zip 類檔案怎麼防 zip bomb | (a) 交給函式庫 (b) 開檔前以 `zipfile.infolist()` 檢查 | (b) | 沿用第一版。另加成員的加密旗標與 AES（壓縮方法 99）。研究 2.24。 |
| A8 | 共用的安全檢查與轉檔放哪裡 | (a) 每個 plugin 各寫 (b) SDK 的 `kmp.safety`、`kmp.office` | (b) | 使用者是 5 個 plugin。只用標準函式庫，符合依賴規則。 |
| A9 | Excel 用哪個函式庫 | (a) openpyxl 一般模式 (b) python-calamine (c) pandas | (a) | 沿用第一版（Excel 報告 C 第 7 節）。記憶體約每個 cell 500 位元組，所以開檔前要檢查 cell 數（研究 2.4）。 |
| A10 | Excel 的圖片與圖形 | (a) openpyxl 的 `ws._images` (b) `zipfile` 加 ElementTree 讀 drawing | (b) | 沿用第一版。ElementTree 走 A6 的防護。 |
| A11 | Excel 的 chart | (a) 不讀 (b) python-pptx 的 `Chart` | (b) | 沿用第一版。 |
| A12 | 清單怎麼進 artifact | 見第 5 節 | | |
| A13 | 副檔名與內容不符 | (a) 只信副檔名 (b) 讀檔頭 | (b) | txt、md 另檢查二進位簽章（研究 2.16）。不改走別的 plugin。 |
| A14 | txt、md、csv 的編碼 | (a) charset-normalizer (b) 第一版的串接 (c) 研究的串接 | (c) | 213 個合成例：第一版 14 例無聲亂碼，研究的串接 1 例，charset-normalizer 4 例（〔做了實驗〕）。charset-normalizer 一定給答案，短文會變成亂碼。研究 2.14。 |
| A15 | md 的解析器 | (a) 自寫逐行解析 (b) markdown-it-py 加三個前處理 (c) 再加 mdit-py-plugins (d) mistune | (b) | (a) 在 29 個情況中錯 10 個（〔做了實驗〕）。(b) 已在 repo 的環境，純 Python，MIT。plugin 要在 `pyproject.toml` 宣告，否則 dagster 改版時可能消失。(c) 是新的 dependency。研究 2.12。 |
| A16 | 數字的顯示格式化 | (a) 第一版的最小函式 (b) ssf (c) q2numfmt (d) 只用標準函式庫的完整函式 | (d) | 38 個案例：(a) 21、(b) 32、(c) 12（〔做了實驗〕）。(b) 與 babel 2.13 以上不相容，也是新 dependency。研究 2.7。 |
| A17 | 數字核對 | (a) 現行的子字串比對 (b) token 邊界 (c) 數值正規化加 token 邊界 (d) NLI 小模型 (e) LLM | (c) | 31 個案例：現行誤放 15/17、誤擋 8/14，(c) 2/17、0/14（〔做了實驗〕，案例是研究者設計的）。只用標準函式庫。研究 2.26。 |
| A18 | 加密的檔 | (a) 讓函式庫丟出例外 (b) 開檔前偵測，拒收 `encrypted` (c) (b) 加上只有權限密碼的 PDF 照常處理 | (c) | 研究 2.24。 |

## 4. 每類格式的情況清單

處理方式的寫法：

- 「處理」：輸出內容。
- 「標記」：輸出內容並標出它的狀態。
- 「略過＋代碼」：不輸出，留一筆 check。
- 「拒收＋代碼」：整份文件不處理，處理單位記為 failed。

拒收訊息一律帶三項：實際值、上限值、建議的作法。例：「本檔 742 頁，上限 500 頁。請分割檔案，或把 `max_pages` 調高。」訊息不帶檔案內容，也不帶函式庫的例外文字。plugin 接住函式庫的例外，改丟出只含代碼的例外（`raise ... from None`）。理由：框架把例外訊息的前 500 字寫進 check（`pipeline.py` 的 `_execute`）。研究 2.15。

### 4.1 共通情況

| 情況 | 處理方式 | 由誰做 | 研究 |
|---|---|---|---|
| 副檔名不在 16 種之內 | 不上傳，`build` 印出 `unsupported_format`。處理報告的狀態是 `rejected_format`。 | `run.py` | 2.28 |
| 上傳了但沒有 plugin 認領 | warning `source_unclaimed`，狀態 `unclaimed`。 | `report.py`（9.2 節） | 2.28 |
| 空檔（0 位元組，或 txt、md 沒有可讀文字） | 拒收 `empty_file`。 | 每個 Extract plugin | 2.16 |
| 內容完全相同（sha256 相同） | 不上傳，`build` 印出已存在的來源 id。狀態 `skipped_duplicate`。 | `run.py` | 2.27 |
| 檔名相同、內容不同 | 2026-12-27 改變（D252）：`build` 要求選 `--replace`（取代舊版）或 `--keep-both`（兩份都有效）。沒有選時停下。出處的顯示名稱加 sha256 前 8 碼。 | `run.py`、`core.synthesize.topics`、`core.compose.knowledge` | 2.16 |
| 同一內容的不同格式、近似的新舊版本 | 都處理，不刪。Extract 的文字 5-gram Jaccard 超過 `near_duplicate` 時記 info `near_duplicate_of`。相同的事實在 Synthesize 合併（8.3 節）。 | `report.py`、`core.synthesize.topics` | 2.27 |
| 損壞的檔 | 拒收 `corrupt_file`。 | 每個 Extract plugin | |
| 副檔名與內容不符 | Office 依檔頭選讀法，讀不了就拒收 `format_mismatch`。txt、md 的內容是 ZIP、PDF、PNG、JPEG、GIF、WebP、CFB 的簽章時，拒收 `format_mismatch`，訊息寫偵測到的格式。 | `kmp.safety` | 2.16 |
| 加密 | 開檔前偵測，拒收 `encrypted`，detail 是 `pdf_password`、`pdf_security_unsupported`、`ooxml_password`、`legacy_password`、`zip_member` 之一。只有權限密碼的 PDF 照常處理，info `pdf_permissions_only`。工作表保護不是加密。 | `kmp.safety`、`core.extract.pdf` | 2.24 |
| 超過上限 | 依第 10 節的三類處理。 | `kmp.safety` 與各 plugin | 2.15 |
| zip bomb | 開檔前檢查 part 數、解壓縮大小、壓縮比。拒收 `zip_limits`。 | `kmp.safety` | |
| XML 的 DTD 與 entity | OOXML 的 part 有 DOCTYPE 就拒收 `xml_dtd`。SVG 只接受短的純文字內部 entity（4.5 節）。判斷用 pyexpat 的 handler，不用位元組掃描。 | `kmp.safety` | 2.22 |
| 外部連結 | 不連線、不下載。只記數量，info `external_link`。 | 各 plugin | |
| macro | 不讀、不執行。info `has_macro`。macro sheet 略過＋`macro_sheet_skipped`。 | sheet | |
| 巢狀嵌入的物件 | pptx 內嵌的 xlsx 照現有規則讀。其他不展開，略過＋`unsupported_embedded`。 | pptx、sheet | |
| 編碼 | 依 A14 的串接（4.2 節）。 | `kmp.safety` | 2.14 |
| 轉檔工具找不到 | 拒收 `converter_missing`。 | `kmp.office` | |

### 4.2 純文字：txt

編碼的判斷順序（研究 2.14）：

1. BOM：UTF-8、UTF-16LE、UTF-16BE。
2. UTF-16 的 NUL 樣式：偶數或奇數位元組的 NUL 比例大於 30%，另一邊小於 5%。
3. 二進位檢查：還有 NUL 或 0x01 到 0x08 時拒收 `format_mismatch`。
4. 嚴格 UTF-8。
5. cp950，加 `looks_gb`：雙位元組字至少 8 個，且第二位元組在 0x40 到 0x7E 的比例低於 8% 時，判成 GB 系列並拒收 `text_encoding_unknown`，訊息寫「可能是簡體中文（GBK）或日韓文編碼」。
6. 都不成立時拒收 `text_encoding_unknown`。訊息寫嘗試過的編碼與「請以 UTF-8 另存後重新上傳」。

設定 `encodings` 只能從固定的清單選（`utf-8`、`utf-16`、`cp950`、`gbk`、`shift_jis`、`euc-kr`）。使用者確定檔案是 GBK 時，可以把 `gbk` 放在 `cp950` 之前。第一版的「不可列印字元超過 2% 就拒收」拿掉。理由：實驗中它一例也沒有擋下。

頁：依空行切成段落區塊，依序裝頁（4.3 節的大小規則）。

| 情況 | 處理方式 | 研究 |
|---|---|---|
| 換行（CRLF、CR、LF） | 先把 `\r\n`、`\r` 轉成 `\n`，再以 `\n` 切行。不用 `splitlines()`，它還會在 `\x0b`、`\x85`、`\u2028` 等切行，行號會和編輯器不同。 | 2.13 |
| `\f`（form feed） | 強制的頁界。 | 2.13 |
| 控制字元 | 移除 C0 控制字元，保留 Tab、換行、`\f`。有移除時留 info `control_chars_removed`（帶數量）。 | 2.13 |
| 行首空白 | 保留。固定寬度的表與程式碼靠它對齊。 | 2.13 |
| 無結構的長文 | 依序在空行、換行、句末切。句末是「。！？」，以及後面接空白的「. ! ?」。小數點不是句末。都沒有時硬切，留 info `paragraph_split`。 | 2.11 |
| 固定寬度的表、設定檔、程式碼 | 當成文字。一個區塊不跨頁，除非它超過 `page_max`。 | 2.13 |
| log（超過一半的非空行以日期時間開頭） | 當成文字。留 info `looks_like_log`。 | 2.13 |
| 頁數超過 `max_pages` | 成本上限（第 10 節）：預設拒收 `too_many_pages`。 | 2.15 |
| 很長的單行 | 硬切，留 info `paragraph_split`。 | 2.13 |

每頁一筆 container（`kind: document`）。每個段落一筆 `core/node.text`（`role: body`）。段落超過 `node_max`（預設 500 估計 token）時依句子切成數筆。locator 帶 `page`、`kind: document`、`order`、`anchor`。`page` 與 `anchor` 的規則見第 6 節。

### 4.3 純文字：md

解析用 markdown-it-py（commonmark 預設加 table 與 strikethrough），A15。解析前做三個前處理：

1. front matter：第一行是 `---` 時，找下一個 `---` 或 `...`。中間的原文輸出成 `role: body` 的文字，`anchor` 註明 `front_matter`。不以 YAML 解析。
2. 註腳定義：符合 `^\[\^[^\]]+\]:` 的行先取出，輸出成 `role: footnote`。理由：markdown-it-py 把它當成連結參照，文字會消失。
3. 數學式：`$...$`、`$$...$$`、`\(...\)`、`\[...\]` 的原文先保護，輸出時照原文。理由：markdown-it-py 把 `$a*b*c$` 變成 `$abc$`，會改變數字與符號。

頁的大小（研究 2.11）：

- 上限用估計 token。`page_target` 預設 1,000，`page_max` 預設 1,500。兩個值沒有直接證據，是成本與漏抽的折衷。tasks 有在伺服器量測的工作項。
- 層級小於等於 `split_level`（預設 2）的標題是可以切的位置。
- 同一個父標題下相鄰的小段合併到 `page_target`。
- 超過 `page_max` 的段平均切開，不留很小的尾段。
- 頁不重疊。續頁重複輸出標題路徑。
- 頁的第一筆是標題路徑的 `heading`（例「第 3 章 > 3.2 漏率」）。合併的頁用共同的父標題路徑。理由：Densify 取第一筆 heading 當主題。

| md 內容 | node | 保留原文 |
|---|---|---|
| ATX、Setext 標題 | `text`，`role: heading`，`level` | 文字 |
| 段落、引用區塊 | `text`，`role: body` | 文字（用 token 的內容，不用 HTML 輸出） |
| 清單 | `text`，`role: list_item`，`level` | `[ ]`、`[x]` 照原文 |
| GFM table | `table`，以 `tables.finish` 產生可讀文字 | cell 文字。超過 `page_max` 時依列切開，每段重複表頭 |
| 程式碼區塊 | `text`，`role: body` | 原文含縮排。超過 `page_max` 時在空行切開 |
| 數學式 | `text`，`role: body` | 原文 |
| 連結 | 文字照輸出，網址進 `spans` 的 `link` | 網址。不連線 |
| 網址與相對路徑的圖片 | 輸出「〔圖片：alt〕」，略過＋`image_reference_not_loaded` | alt。不讀檔，不連線 |
| `data:` URI 的圖片 | 以 `base64` 解碼。檔頭是 PNG、JPEG、WebP 且不超過 10 MB 時輸出 `picture`。其他略過＋`image_reference_not_loaded` | 影像 |
| 註腳定義 | `text`，`role: footnote` | 文字 |
| 刪除線 | 文字前後加「〔已刪除〕」 | 文字 |
| HTML 區塊 | 以 `html.parser` 取文字，`<script>`、`<style>` 丟掉 | 文字 |
| HTML 註解 | `text`，`visibility: retained`，`retained_as: comment` | 原文 |
| `<details>` | 一般文字 | 文字 |

`data:` 的圖片不需要 Pillow：檔頭判斷只用標準函式庫，OCR 與圖片描述直接收 PNG、JPEG、WebP（研究 2.12，〔推論〕）。

### 4.4 點陣影像：png、jpg、jpeg、webp、tif、tiff

頁：一張影像一頁。多頁 TIFF 一個 frame 一頁。每頁輸出 container（`kind: page`，寬高是像素數）、`page_image`、`picture`。picture 的 payload 帶 `standalone: true`，表示它是單獨上傳的影像檔。

| 情況 | 處理方式 | 研究 |
|---|---|---|
| 開檔 | `Image.open(..., formats=["PNG", "JPEG", "WEBP", "TIFF"])`。 | 2.21 |
| 空檔 | 拒收 `empty_file`。 | 4.1 |
| 內容是這四種以外的格式（GIF、PDF、ZIP 等） | 拒收 `format_mismatch`，訊息寫 `kmp.safety.sniff` 偵測到的格式。認不出格式時拒收 `corrupt_file`。 | 4.1 |
| 像素數超過 `max_pixels`（89,478,485） | 在 `Image.open` 之後、解碼之前比對 `size`。拒收 `image_too_large`。理由：Pillow 在 1 到 2 倍之間只發警告。兩倍以上時 Pillow 在開檔就丟出 `DecompressionBombError`，同樣拒收 `image_too_large`。多頁 TIFF 每個 frame 各自比對。`max_pixels` 是安全上限，manifest 的 `maximum` 是預設值，使用者只能調低。 | 2.21 |
| 大 JPEG | 用 `draft` 在解碼時縮小。 | 2.21 |
| 長寬比大於 `tile_aspect`（預設 3） | 不只縮小。沿長邊切成重疊的片：片長等於短邊的 `tile_height`（預設 1.8）倍，相鄰的片至少重疊 `tile_overlap`（預設 10%）。片數取最少，起點平均分布，最後一片貼齊尾端。直的長擷圖切成上下的片，橫的長圖切成左右的片。每片一筆 `picture`，同一頁，帶各自的範圍框。整張另存一筆 `page_image`（照 `max_side` 縮小）。留 info `image_tiled`。三個值沒有依據。 | 2.21、第 3 節的不一致 |
| 其他任一邊超過 `max_side`（預設 8,000 px） | 等比例縮小，留 info `image_downscaled`。 | 2.15 |
| 任一邊小於 `min_side`（預設 16 px） | 不輸出 picture，略過＋`image_too_small`。container 仍輸出。 | 2.20 |
| EXIF 方向 | `ImageOps.exif_transpose`。多頁 TIFF 每頁各自套用。EXIF 讀不出來時不轉方向，留 info `exif_orientation_ignored`。 | 2.21 |
| EXIF、GPS、XMP、文字 chunk | 存檔時不傳 `exif=`、`xmp=`、`pnginfo=`，並清空影像的 `info`（PNG 的存檔會沿用 `info` 的 ICC 與透明色）。測試檢查輸出沒有 `eXIf`、`tEXt`、`iTXt`、`zTXt`、`iCCP`，payload 沒有 GPS。 | 2.21 |
| ICC profile | 用 `ImageCms` 轉成 sRGB，再丟掉 ICC。ICC 讀不出來或和色彩模式不合時不轉換，留 info `icc_ignored`。 | 2.21 |
| CMYK | 有 ICC 時用 ICC 轉，沒有時 `convert("RGB")`。 | 2.21 |
| 16-bit、12-bit、浮點 | 不能用 `convert`。依實際的最小與最大值線性拉伸到 0 到 255，留 info `image_rescaled`。48-bit 與 64-bit 的 PNG，Pillow 開檔時已轉成 8-bit 的 RGB、RGBA。 | 2.21 |
| 調色盤、1-bit、YCbCr、LAB | `convert("RGB")`。調色盤有透明色時轉成 RGBA，再照透明背景處理。Pillow 的 LAB 轉換和 `ImageCms` 的結果相同（〔做了實驗〕）。 | |
| 不能轉成 RGB 的色彩模式 | 拒收 `image_mode_unsupported`，訊息寫模式。四種格式目前沒有這種模式，這是防護。 | |
| 透明背景 | 依不透明像素的平均亮度選底色：亮的內容疊黑底，暗的內容疊白底。留 info `image_flattened`。 | 2.21 |
| 動畫 WebP、APNG | 取第一格，留 info `animation_first_frame`（帶格數）。第一格的不透明像素少於 5% 時，改留 warning `animation_frames_ignored`。 | 2.21 |
| 多頁 TIFF | 每頁各自轉模式與方向。頁數超過 `max_pages`（預設 200）時是成本上限（第 10 節）：預設拒收 `too_many_pages`。`on_limit: truncate` 時只處理前面的 frame，留 warning `pages_truncated`。 | 2.21、2.15 |
| 截斷或損壞 | 拒收 `corrupt_file`。不打開 `LOAD_TRUNCATED_IMAGES`。 | 2.21 |
| 副檔名寫 png、內容是 jpeg | 依內容處理。 | 2.21 |

頁標示（第 6 節）：

- `page` 是 frame 的序號。單張影像是 1。
- `label` 寫給人看的位置。單張影像寫「影像」，多頁 TIFF 寫「第 N 個 frame」。同一頁的 container、page_image、picture 都帶相同的 `label`。出處顯示成「<來源>，影像」「<來源>，第 2 個 frame」。
- 長擷圖的片在 `anchor` 寫範圍：「tile:第幾片/共幾片 y:起-迄」，橫的長圖寫 `x`。單位是正規化（套用方向）後影像的像素。片的 `region` 是同一個範圍除以長邊。
- container 的寬高是原圖套用方向之後的像素數（JPEG 以 `draft` 縮小之前）。page_image 的寬高是 asset 的像素數。
- 沒有切片的影像，page_image 與 picture 是同一份 PNG：OCR 以影像的 sha256 快取，只算一次。
- check 的 detail 在多頁 TIFF 以「第 N 個 frame：」開頭。

影像進入四個現有 plugin 之後的改動：

| 改動 | 位置 | 研究 |
|---|---|---|
| 新增類別 `screen`（應用程式、網頁、dashboard）與 `code`（程式碼）。`screen` 的描述寫出畫面名稱、各區塊、欄位與值、狀態。dashboard 內圖表的數值照 7.4 節加「≈」。`code` 的描述保留縮排與換行。`logo` 的說明加上「圖示」。不新增 `scan`。 | `plugins/extract_figure_type/defaults.yaml`、`plugins/extract_figure/defaults.yaml` | 2.17、2.19 |
| 提示詞加變數 `{origin}`。picture 帶 `standalone: true` 時填「單獨上傳的影像檔，沒有周圍的文字」。locator 的 `kind` 是 `slide` 時填「簡報中的圖片」，其他填「文件中的圖片」。預設提示詞只在單獨上傳的影像檔用到它（見下方的取捨）。 | `plugins/extract_figure_type/__init__.py`、`plugins/extract_figure/__init__.py` | 2.19 |
| 任一邊小於 `min_side` 的圖片不送 OCR、分類、描述。三個 plugin 各有設定 `min_side`（預設 16）。尺寸只讀檔頭。 | `plugins/extract_ocr/`、`plugins/extract_figure_type/`、`plugins/extract_figure/` | 2.20 |
| 單獨上傳的影像檔不看 `min_area`。理由：面積是相對於整張影像，長擷圖的片可能小於 0.003。 | `plugins/extract_figure_type/`、`plugins/extract_figure/` | |
| 單張圖的 OCR 回 4xx 時，這張圖留 warning `ocr_failed`，其他圖照常。描述仍執行，留 warning `figure_without_ocr`。服務斷線見 9.3 節。 | `plugins/extract_ocr/`、`plugins/extract_figure/` | 2.20 |
| OCR 不改成 optional。理由：optional 失敗時描述沒有 OCR 依據，品質無聲下降。 | | 2.20 |

`{origin}` 不用另一個 project 設定。理由：設定以 plugin 為單位（`pipeline.py` 的 `_effective`），另一組設定要另一個 project，違反「混合格式產生一份 artifact」。

`{origin}`、`screen`、`code` 怎麼進提示詞（第 4 階段實作時決定）：

| 選項 | 說明 | 選擇 |
|---|---|---|
| (a) 一份提示詞，三種來源都填 `{origin}`，類別清單都加 `screen`、`code` | 簡報與文件的提示詞改變。既有 project 的圖片分類與描述全部重新呼叫 VLM。pdf 的提示詞原本也寫「簡報」，改成「文件中的圖片」一定會改變 | 不選 |
| (b) 簡報與文件用原本的提示詞與類別清單。單獨上傳的影像檔用另一份提示詞與清單 | 簡報與文件送出的提示詞和改動前逐字相同，gateway 的快取仍然命中。`{origin}` 仍依來源填值，project 改寫提示詞時三種來源都可以用 | 選這個 |

(b) 的寫法：

- 圖片分類：`classifier.prompt` 用於簡報與文件，`classifier.standalone.prompt` 用於單獨上傳的影像檔。每個類型有 `description`（簡報與文件）與選填的 `standalone`（影像檔）。只有 `standalone` 的類型（`screen`、`code`）只在影像檔提供。回答的類型不在這次提供的清單內時算 `other`。`logo` 的「圖示」、`text` 與 `other` 不再含程式碼與螢幕畫面，都寫在 `standalone` 的說明。
- 圖片描述：上下文的第一行「圖片來源：…」只在影像檔列出。`screen`、`code` 有自己的提示詞，不影響其他類型。
- 證明：`tests/test_plugins.py` 的 `test_prompts_of_slides_and_documents_are_unchanged` 比對 pptx 與 pdf 的圖片送出的呼叫（提示詞與選項）的 sha256，和改動前（`core.extract.figure_type` 0.3.0、`core.extract.figure` 0.7.0）相同。
- 代價：簡報與文件中的螢幕擷圖仍歸到 `text`、`slide_screenshot` 或 `other`。要讓它們也用 `screen`、`code` 時，把這兩個類型加上 `description`。這會改變簡報與文件的提示詞，既有的快取不再命中。

版本號與既有 project（輸入指紋含 plugin 版本與生效設定的雜湊，`pipeline._input_fp`）：

| Plugin | 版本 | 既有 project |
|---|---|---|
| `core.extract.ocr` | 0.2.0 → 0.3.0 | 重跑。圖片的位元組不變，gateway 的 OCR 快取命中。上次因單張 4xx 而 failed 的文件會重新處理。小於 16 px 的圖不再有 OCR |
| `core.extract.figure_type` | 0.3.0 → 0.4.0 | 重跑。提示詞逐字相同，VLM 的快取命中，輸出相同 |
| `core.extract.figure` | 0.7.0 → 0.8.0 | 重跑。提示詞逐字相同，VLM 的快取命中。小於 16 px 的圖不再描述。沒有 OCR 紀錄的圖多一筆 warning |
| `core.extract.table_image` | 0.2.0 不變 | 不重跑。它只處理 `types` 列出的類型（預設 `table`），`screen`、`code` 不經過它 |

三個 plugin 的設定（`defaults.yaml`）都改了，所以版本號不變也會重跑。版本號照 repo 的慣例加一。
重跑的輸出即使內容相同，producer（版本與設定的雜湊）不同，也會寫入新的 rev，下游因此重跑（`pipeline._execute`）。這一個 change 前面的階段已經把 `core.extract.pptx`、`core.extract.pdf`、`core.densify.facts` 的版本號加一，既有 project 本來就會從 Extract 重跑。這三個 plugin 的版本號沒有多造成下游的重跑。下游的 LLM 呼叫在提示詞不變時命中快取。

單獨上傳的影像不重複讀（第 4 階段驗收後補）：

- `page_image` 也帶 `standalone: true`（`kmp.types` 加選填欄位）。它的內容已由同一頁的 picture 或各片涵蓋。
- `core.extract.ocr` 不送 `standalone` 的 `page_image`。理由：Densify 不讀整頁影像的 OCR（`kmp.reading`），長擷圖的整張圖送 OCR 只是成本。pptx 與 pdf 的 `page_image` 沒有這個欄位，照常送出。
- `core.extract.page` 跳過 `standalone` 的頁，`always: true` 也一樣，留 info `page_not_read`。理由：整張圖已由圖片描述處理。整頁解讀找的是元素之間的關係，影像檔只有一個元素，`unmatched` 會重複圖片描述的內容。它不在 `run.py` 的預設清單，自己裝上它時也不會多呼叫 VLM。
- 版本號：`core.extract.page` 不變（0.5.0）。既有 project 沒有 `standalone` 的頁，輸出不變，不重跑（同第 6 節 `core.synthesize.topics` 的理由）。`core.extract.ocr` 在這個 change 已經加一（0.3.0），不再加。

長擷圖重疊區的 OCR 只讀一次：

| 選項 | 說明 | 選擇 |
|---|---|---|
| (a) Extract 切片時不重疊 | 切線上的行會被切成兩半，兩片都讀不完整 | 不選 |
| (b) OCR plugin 刪掉重疊區的行 | 每片的 OCR 不再是這張圖完整的讀法。圖片描述以同一片的 OCR 核對數值（D150），刪掉的行會讓描述的數值被誤報為沒有依據 | 不選 |
| (c) Densify 的 `kmp.reading` 讀的時候分配 | OCR 的紀錄保持完整。重複只在 Densify 造成問題，`reader` 本來就看得到同一份文件的全部 node。只用標準函式庫 | 選這個 |

`kmp.reading.tile_lines` 的規則：

- 片由 locator 的 `anchor`（「tile:k/n y:起-迄」）認出。同一來源、同一頁、同一軸的片依起點排序。
- 每一行都有 `bbox` 時依位置分配：行的中心換算到整張圖，落在哪一片的範圍就歸給哪一片。相鄰兩片以重疊區的中線為界。被切線切到的行在另一片完整出現，而且完整那一行的中心離中線較遠，所以留下的是完整的一行。條件是一行的高度小於重疊的一半（預設重疊至少是短邊的 0.18 倍）。
- 有一行沒有 `bbox` 時比對文字：找前一片結尾與後一片開頭最長的重疊。兩端的行可能被切到，一行包含另一行就算相同。只有一行重疊時要求完全相同。後一片去掉重疊的行，重疊的最後一行留後一片的。
- 片與片的圖片描述仍各自寫出重疊區的內容。描述不是逐行的文字，沒有去重。

片被縮小時（短邊超過 `max_side / tile_height`，約 4,444 px）留 info `image_tiles_downscaled`，寫出片數與縮小後的長邊。

`run.py` 的預設清單（第 4 階段驗收後補）：

- `PLUGINS` 加上 `extract_ocr`、`extract_figure_type`、`extract_figure`、`extract_table_image`。上傳的影像一定要能產生知識。執行順序由 manifest 決定。`extract_blocks` 已在清單內。`extract_render`、`extract_marks`、`extract_highlight`、`extract_page` 不加：影像檔用不到，pptx 加上它們要 LibreOffice 與更多 VLM 呼叫。（2026-12-30：D290 改為預設加裝 `extract_render` 與 `extract_marks`，見 `read-marks-and-colours`。）
- pptx、pdf、md 內的圖片也會送 OCR 與 VLM。成本與關法寫在 `samples/pipeline/README.md` 與 `docs/interfaces/default-pipeline.md` 的「圖片的成本」。
- `run.py build` 在上傳前檢查服務：`KMP_OCR_URL` 沒有設定、又有需要 OCR 的檔（pdf、影像檔、含 `ppt/media/` 的 pptx、含 `data:image/` 的 md）時，印出缺哪一個與影響的檔名，結束碼 1，不上傳。裝了不確定性的 plugin（呼叫 model）而沒有 `KMP_GATEWAY_URL`、`KMP_GATEWAY_KEY` 時也一樣。理由：OCR 不是選用的 plugin，它失敗時同一份文件的下游都不執行，成品會沒有這份文件的知識。

### 4.5 SVG

頁：一頁。輸出 container、`page_image`、`picture`（轉出的 PNG），以及 SVG 內的文字。

處理順序：

1. 大小檢查（`max_svg_bytes`，預設 10 MB）。副檔名是 svg、內容是 gzip 時拒收 `format_mismatch`。
2. 以 `kmp.safety` 的 pyexpat 防護解析（A6）：
   - 拒收外部 entity、外部 DTD、參數 entity、unparsed entity。
   - 內部 entity 只接受值是純文字、不含 `&`、長度不超過 1,024 字的宣告。這讓 Illustrator 的檔可以讀，也擋下巢狀放大。
   - 不符時拒收 `xml_dtd`。解析失敗時拒收 `corrupt_file`。
3. 取出文字。
4. 清除危險的內容，重新寫出不含 DOCTYPE 的 SVG。
5. 以 resvg 依 `max_side` 轉成 PNG。resvg 不可用時，以 LibreOffice 轉 PDF，再以 pypdfium2 轉圖（第 10 節）。

| 情況 | 處理方式 | 研究 |
|---|---|---|
| `text`、`tspan`、`textPath` | 每個 `text` 一筆 `core/node.text`（`role: body`），不帶範圍框。`title` 與 `desc` 輸出成 `role: caption`。 | |
| 轉成路徑的文字 | OCR 從轉出的圖讀字。 | |
| 文字與 OCR 重複 | 兩者都進 Densify。沒有去重的依據。 | |
| `script`、`foreignObject`、`on*` 屬性 | 移除，info `svg_script_removed`。 | 2.22 |
| `href`、`xlink:href` | 只保留 `#` 開頭與 `data:image/png`、`data:image/jpeg`、`data:image/webp`。其他移除，info `svg_external_removed`。`data:image/svg+xml` 也移除（巢狀 SVG 會繞過清除）。 | 2.22 |
| `<style>`、`style` 屬性 | 移除 `@import` 與指向外部的 `url()`，保留 `url(#id)`。 | 2.22 |
| `xi:include` | 移除。 | 2.22 |
| `<use>` | 展開前計算總元素數。超過 `svg_max_elements`（預設 100,000，沒有依據）時不轉圖，略過＋`svg_render_failed`，文字仍輸出。 | 2.22 |
| 很大的 viewBox | 輸出大小只由 `max_side` 決定。 | |
| 轉圖失敗、逾時或轉出空白 | 圖片略過＋`svg_render_failed` 或 `svg_render_empty`。文字仍輸出。 | |

resvg 預設的影像解析器會讀本機檔。清除規則已移除外部參照，所以這個風險變小。`resvg_py` 能不能設定自訂的解析器沒有驗證（tasks 的安裝確認一併檢查）。

### 4.6 Excel：xlsx、xlsm、xls

頁：一個 sheet 一頁。頁碼是 sheet 在 workbook 內的順序，從 1 起算，含隱藏與略過的 sheet。略過的 sheet 留下空號。每頁輸出 container（`kind: sheet`，`title` 是 sheet 名稱）與一筆 `role: title` 的文字。

開檔前：

1. `kmp.safety` 檢查大小、zip、加密、XML 的 DTD。
2. 計算 cell 數：讀每個 sheet XML 的 `<dimension ref>`。沒有時用 openpyxl 的 read_only 模式串流計數。超過 `max_cells`（預設 1,000,000）時拒收 `too_many_cells`。理由：openpyxl 一般模式約每個 cell 500 位元組，截斷不減少記憶體（研究 2.4，〔做了實驗〕）。實測 100 萬個 cell 的最大記憶體約 1.7 GB。Unstructured 的 5,000,000 沒有實測，推算約 8 GB，所以預設與 manifest 的最大值都是 1,000,000。升級路徑是串流讀取。

讀法：openpyxl 一般模式讀兩次，一次取快取值，一次取 formula。

| 情況 | 處理方式 | 研究 |
|---|---|---|
| 合併的 cell | 保留 `rowspan`、`colspan`，值只在左上角。 | 第一版 |
| 多層表頭 | 有 Table 物件時用 `headerRowCount`。沒有時從區塊頂端找表頭帶（最多 4 列），找不到時退回第一列，留 info `header_guessed`。 | 第一版 |
| 凍結窗格 | 凍結的列數在 1 到 4 之間時當成表頭列數的提示。 | 第一版 |
| 一個 sheet 多個表 | 先取 Table 物件。其餘以四方向的連通區塊切開，左右不合併。上下兩塊只隔一列空白、欄數相同、下方第一列不是全文字時，併成一張表。 | 2.2 |
| 隱藏的 sheet（hidden、veryHidden） | 預設略過＋`hidden_sheet_skipped`，帶數量與位置（第幾個 sheet），不帶名稱。 | 2.9，決定 5 |
| 隱藏的列與欄（含篩選隱藏的列） | 預設不輸出，也不進 rdb。info `hidden_rows_skipped`、`hidden_cols_skipped`，帶數量與位置（列號、欄號）。其他列的列號不變。 | 2.9，決定 5 |
| 設定 `hidden: include` | 隱藏的 sheet 照常輸出，標 `visibility: retained`、`retained_as: hidden_container`。隱藏的列與欄的 cell 帶 `hidden: true`，可讀文字加「（隱藏）」，rdb 加欄 `row_hidden`。 | 決定 5 |
| formula 與快取值 | `text` 是快取值的顯示寫法。formula 存在 cell 的 `formula`，不進可讀文字。 | 第一版 |
| formula 沒有快取值 | `text` 留空，info `formula_without_cache`（帶數量）。不重算。 | 第一版 |
| 快取值可能過期 | 照用，info `cache_may_be_stale`。 | 第一版 |
| 錯誤值 | 照原樣寫進 `text`。 | 第一版 |
| 數字與日期 | 第 7.2 節。 | 2.5、2.7 |
| 序號 60、超出範圍的日期序號 | 寫原始序號，info `date_out_of_range`。openpyxl 回傳 `#VALUE!` 時，改從 `data_only=False` 的讀法取原始數字。這個做法沒有驗證。 | 2.5 |
| 文字型的數字 | 照原字串。 | 第一版 |
| pivot table | 讀畫面上的 cell，info `pivot_cache_not_read`。 | 第一版 |
| chart、chart sheet | `core/node.chart`。數值先取快取。沒有值時 warning `chart_no_values`。 | 第一版 |
| chartex、sparkline、Place in Cell 圖片、背景圖、SmartArt | 各自略過＋固定代碼。 | 第一版 |
| 圖片 | `core/node.picture`，PNG。locator 的 `range` 是錨定的 cell 範圍。中心落在表格內時 payload 的 `cell` 帶列欄與表頭。 | 第一版 |
| EMF、WMF 圖片 | 以 `kmp.office` 轉成 PNG。LibreOffice 不可用時略過＋`unsupported_image`。 | 第一版 |
| 圖形與文字方塊 | `role: body` 的文字，群組遞迴展開。 | 第一版 |
| 註解（note、threaded comment） | `role: comment`、`visibility: retained`、`retained_as: comment`。不輸出作者。內文第一段等於 comments XML 的作者清單中的名稱時，去掉這個「作者名稱:」前綴。設定 `comments: include | exclude`，預設 include。內文中提到的人名不會被去掉。 | 2.9 |
| 資料驗證、命名範圍、文件屬性、填色 | 不輸出。 | 第一版 |
| 外部連結 | 值用快取值，info `external_link`。 | 第一版 |
| 列數與欄數 | 清單超過 `list_max_rows`（預設 200,000）或任何表超過 `max_cols`（預設 256）時是成本上限（第 10 節）。報表超過 `report_max_rows`（預設 500）時留 warning `large_report`，訊息建議用 `layout_overrides`。 | 2.4、2.2 |
| 截斷（設定 `on_limit: truncate` 時） | 頁上加「〔已截斷：本 sheet 有 N 列，只讀前 M 列〕」，warning `sheet_truncated`，表說明與表卡寫「`select` 的計數與加總只涵蓋前 M 列」。 | 2.4 |
| 空 sheet | 只輸出 container 與名稱，info `empty_sheet`。 | 第一版 |
| Strict OOXML | 拒收 `strict_ooxml`。 | 第一版 |
| `.xls` | 4.8 節。 | |

### 4.7 csv

頁：整個檔一頁（`kind: sheet`），sheet 名稱用「CSV」。csv 一律是清單。用標準函式庫的 `csv` 模組串流讀，不受 openpyxl 的記憶體限制。

| 情況 | 處理方式 | 研究 |
|---|---|---|
| 編碼 | 4.2 節的串接。 | 2.14 |
| 分隔符號 | 從前 64 KB 判斷，候選只有逗號、分號、Tab、`|`。程式以每個候選切開，選各列欄數最一致的。同分時照候選的順序。每個候選都只切出 1 欄時用逗號，info `csv_dialect_guessed`。不用 `csv.Sniffer`：引號內有分號時它判斷錯（測試 `test_delimiters_inside_quotes_do_not_mislead`）。 | 第一版、第 5 階段 |
| 引號、欄內換行 | 交給 `csv` 模組，先以 `strict` 讀。引號沒有關上時拒收 `corrupt_file`。關上的引號後面還有字時以寬鬆規則重讀，info `csv_quote_lenient`。列號是 csv 的第幾筆紀錄，欄內換行不多算一列。 | 第一版、第 5 階段 |
| 欄數不一 | 補空格。欄數與最常見的欄數差 2 欄以上時 warning `csv_ragged`，帶列數與前 5 個列號。 | 第一版 |
| 表頭之前的說明列 | 開頭最多 10 列，非空的格不超過最常見欄數的三分之一時，當成說明列，輸出成 `role: body` 的文字，info `csv_preamble`。 | 第 5 階段 |
| 空白列、空檔、只有表頭 | 空白列沒有 cell，其他列的列號不變。沒有可讀文字的檔拒收 `empty_file`。只有表頭時輸出表格，info `no_data_rows`。 | 第 5 階段 |
| 控制字元、很長的 cell | 移除 C0 控制字元（保留 Tab 與換行），info `control_chars_removed`。PostgreSQL 的文字不收 NUL。`csv` 模組的欄位上限調到整份文字的長度，很長的 cell 完整保留。 | 第 5 階段 |
| 欄數 | `max_cols`（預設 256），與 `list_max_rows` 一樣依 `on_limit` 拒收或截斷。 | 4.6 |
| 有沒有表頭 | 預設第一列是表頭。第一列的每個值都是數字或日期、且和下面的資料同型時，才判成沒有表頭。不用 `csv.Sniffer.has_header`（4 個有表頭的檔錯了 3 個）。沒有表頭時欄名是「第 N 欄」。 | 2.2 |
| 以 `=`、`+`、`-`、`@` 開頭的值 | 照原文存成文字。 | 2.8 |
| 數字 | 可讀文字照原字串。rdb 的值依 5.3 節的欄型別正規化。 | 2.10 |
| 列數 | 同 4.6 的 `list_max_rows`。 | 2.4 |

### 4.8 舊格式：ppt、xls

| 情況 | 處理方式 |
|---|---|
| 正常的 ppt | `core.extract.pptx` 以 `kmp.office` 轉成 pptx，再照 pptx 處理。`core.extract.render` 也先轉。兩者頁碼一致。info `converted_from_legacy`。 |
| 正常的 xls | `core.extract.sheet` 轉成 xlsx，再照 4.6 處理。info `converted_from_legacy`。 |
| 檔頭其實是 zip | 不轉檔，直接照新格式讀。 |
| 檔頭是 HTML 或文字 | 拒收 `format_mismatch`。 |
| 加密（`.xls` 的 FILEPASS，`.ppt` 的 UserEditAtom 加密參照） | 開檔前拒收 `encrypted`，detail `legacy_password`。 |
| 轉檔失敗、逾時 | 拒收 `conversion_failed`、`conversion_timeout`（`timeout` 預設 300 秒）。 |
| 轉檔失真 | 無法自動偵測。全部標 `converted_from_legacy`。已知的失真：veryHidden 變成 hidden、SmartArt 與動畫可能遺失、缺字型時替換。README 寫出。 |
| 同一份 ppt 被轉三次 | 接受。`ponytail:` 註解寫明上限與升級路徑。 |

### 4.9 pptx 與 pdf

pptx 與 pdf 沿用現有 plugin。這次加：

- pptx 開檔前做 `kmp.safety` 的 zip 檢查。加密時拒收 `encrypted`，detail `ooxml_password`。
- pptx 內嵌 workbook 改用 `kmp.tables.show`（7.3 節）。
- pdf：pypdfium2 的 `PdfiumError` 帶 `err_code == 4` 時拒收 `encrypted`，detail `pdf_password`。`err_code == 5` 時 detail `pdf_security_unsupported`。檔內有 `/Encrypt`、不給密碼可以開啟時照常處理，info `pdf_permissions_only`（`plugins/extract_pdf/__init__.py` 第 74 行）。

## 5. 資料清單進 rdb part

### 5.1 設計

- 清單的資料列寫進 OKF artifact 的 rdb part `sheets`。Agent 用 MCP 的 `select` 查詢。資料列不變成事實，不進 Cluster 與 Synthesize。
- 程式為每張清單產生一筆表說明的事實（`origin: program`），進 Cluster 與 Synthesize。
- 長文字欄逐列變成事實（5.2 節）。
- 報表照一般頁處理：表格逐列拆成事實（現有行為）。
- `core.compose.sheets` 另外輸出每張清單的表卡（files part `sheet_cards`）。

表說明的欄位全部由程式算，不用 model（研究 2.1）：

1. 表名、sheet 名稱、範圍、列數。截斷時寫「只讀前 M 列，原有 N 列」。
2. 每欄：原表頭、rdb 欄名、型別、非空值數、不同值數。
3. 數字欄與日期欄：min 與 max。依據 TableRAG。
4. 類別欄（不同值不超過 10 個）：前 3 個最常見的值與次數。依據 TableRAG 與 Snowflake 的分界。
5. 3 列樣本。依據 Rajkumar 等人（3 列 67.0、10 列 63.3）與 LangChain 的預設。
6. 數字欄的 number format，例「顯示為百分比，0.0%」。
7. 隱藏列的數量（`hidden: exclude` 時）。

### 5.2 依據與限制

研究 2.1 的結論：

- 大表的聚合題用結構化查詢較可靠。TableRAG 的整表讀 4.6%，schema 加 cell 檢索 49.2%（〔讀了原文〕）。TQA-Bench 的計算題隨 context 變長下降最多（〔讀了原文〕）。
- LlamaIndex、LangChain、Bedrock、Snowflake、Databricks 都讓資料留在資料庫，LLM 只看 schema 與說明（〔讀了原文〕）。
- 沒有系統明寫「資料列不進分群與綜合」。上面的系統沒有分群與綜合這一層，所以它們只能間接支持這個設計（〔推論〕）。
- 逐列事實會讓 Cluster 被一份 sheet 主導（研究 2.25 的實驗）。

長文字欄的規則：一欄的平均長度超過 `long_text_chars`（預設 30 字，沒有依據）時，這一欄與該列的鍵欄一起逐列變成事實，進 Cluster 與 Synthesize。鍵欄是第一個值不重複、不是長文字的欄。沒有時用第一欄。理由：術語表、問題追蹤表的「原因」「對策」欄的每一列是一段知識，不是量測值（研究 2.1，〔推論〕，實驗 E3 顯示全文字的術語表被判成清單）。

已知的限制：資料列與其他文件的 conflict 偵測不到。例：簡報寫良率 95%，清單的某一列寫 93%。升級路徑：Synthesize 讀表說明時，附上被其他事實提到的資料列。合成測試的 conflict 不放在「簡報與清單的資料列」之間（第 11 節）。

### 5.3 現有程式要改的地方

| 改動 | 位置 | 平台核心 |
|---|---|---|
| table 加選填欄位 `layout`（`list` 或 `report`） | `kmp.types` | 否 |
| Extract 判斷種類並寫入 `layout` | `core.extract.sheet` | 否 |
| 頁單元的 `tables` 帶 `layout` 與 sheet 名稱 | `core.densify.basic` | 否 |
| `layout: list` 的表產生一筆表說明，長文字欄逐列產生事實 | `core.densify.facts` | 否 |
| `core.compose.sheets`：`layout: list` 的表轉成 `core/row@0`，另輸出表卡 `core/file@0` | 新 plugin | 否 |
| `<project>/okf-knowledge` 加 rdb part `sheets` 與 files part `sheet_cards`。通用 OKF Compose 的 `conversions` 加入 `sheet_cards`，不加入 `sheets` | `samples/pipeline/run.py` | 否 |

`core.compose.sheets` 寫 rdb 前正規化每一欄（研究 2.10）。理由：rdb 同一欄有兩種 JSON 型別時整次拒絕（`formats.py` 的 `_check_rows`），openpyxl 把 `1` 讀成 int、`0.95` 讀成 float。

1. 空值與空值字樣（5.4 節）寫成 None。
2. 欄內有任何小數時，整欄的數字轉成 float。
3. 布林寫成 boolean。
4. 日期寫成 ISO 8601 文字（7.2 節）。經過時間寫成小時數，欄說明註明單位。
5. 數字存原始值，不存顯示字串。
6. 仍有兩種型別時，整欄寫成文字，info `column_as_text`。

表名由 sheet 名稱的英數字與（來源版本、sheet 名稱、範圍）的雜湊產生（符合 `kmp.types.IDENT`）。同一個 project 的不同檔、同一檔的不同表不會同名。欄名用 `kmp.compose.column_names`，原表頭當顯示名稱（截到 256 字）。固定欄 `source`、`page`、`row`。`row` 是原檔的列號，每列的 support 另以 `within` 的 `range` 與 `anchor`（`sheet:<名稱> row:<列號>`）指回原檔的那一列。第 5 階段加 `row`：`page` 只能追到 sheet，追不到列。`hidden: include` 時另加 `row_hidden`。

型別混雜而寫成文字的欄存原文，不存 `kmp.tables.show` 的寫法。日期欄存 ISO 8601，可讀文字（表說明、表卡、頁單元）寫原文。

頁單元（`core.densify.basic`）的可讀文字中，清單只留前 3,000 字，尾端說明全部的列在 `sheets`。`tables` 仍帶全部的列給 `core.compose.sheets`。理由：naive-rag 一頁一段，段落有 Milvus 的大小上限（`META_MAX`），大清單會讓發佈失敗。

隱私：表說明與表卡帶樣本列與類別欄最常見的值，資料的內容會進入檢索的文字與知識庫。這是刻意的（研究 2.1 的依據）。`core.densify.facts` 與 `core.compose.sheets` 的設定 `sample_rows`、`top_values` 設成 0 時不帶。表說明的數字（計數之外）都是原表的值，所以引用它的知識能通過 `kmp.reading.unsupported` 的核對。

`rag-knowledge` 與 `naive-rag` 不帶表卡與 `sheets`。理由：表卡的 `select` 範例要有 `sheets` 部件才查得到。表說明已經是原子事實，經主題頁與 evidence 進入 `rag-knowledge`。naive-rag 的頁段落有清單的前段與截斷說明。

表卡的內容：表說明的全部欄位、3 列樣本、一個 `select` 的範例（表名與欄名）、截斷的說明。不列全部的資料列，不產生 CSV 附件。理由：大表轉成 Markdown 對 LLM 沒有幫助，與 `select` 重複，CSV 附件也有注入的風險（研究 2.3、2.8）。

### 5.4 判斷清單或報表

判斷以表格（區塊）為單位。規則依序，第一條成立就決定（研究 2.2）：

1. `layout_overrides`（依檔名與 sheet 名稱指定）。
2. 來源是 csv：清單。
3. 區塊是 Excel 的 Table 物件：清單。
4. 有總計列：報表。總計列是符合任一條的列：
   - 有 `SUM`、`SUBTOTAL` 等 formula，指向同欄上方。
   - 文字欄含 `total_words`（預設「小計」「合計」「總計」「Total」「Subtotal」）。
5. 下列條件全部成立：清單。否則：報表。
   - 表頭恰好一列。
   - 資料列至少 `list_min_rows` 列（預設 20）。
   - 資料區沒有合併的 cell。
   - 每一欄去掉空值字樣後，至少 90% 是同一種型別。空值字樣 `null_words` 預設空白、`-`、`—`、`N/A`、`#N/A`、`NA`、`無`。文字寫的日期算日期。
   - 沒有空表頭。左右邊緣 1 到 2 欄除外（依據 Pytheas），它們的欄名用「第 N 欄」。

每張表留一筆 info `table_layout`，帶判斷結果與不成立的條件。

20 列、90% 沒有依據。20 列的門檻保留，理由：少於 20 列的清單走報表路徑，只多出最多 20 筆事實，不遺失內容。

判斷錯誤的後果：

| 錯誤 | 後果 | 嚴重度 |
|---|---|---|
| 報表被判成清單 | 內容不變成事實，主題頁看不到它，只剩表說明。檢索仍搜尋得到原文。 | 高 |
| 清單被判成報表 | 每列一筆事實。大表時成本可能很高（10,000 列就是 10,000 筆事實），主題可能被這份 sheet 主導。`large_report` 會提醒。 | 中到高 |

## 6. 出處的頁標示

| 格式 | 頁 | locator 的 `kind` | 會變動的情況 |
|---|---|---|---|
| pptx、ppt | 投影片序號 | `slide` | 無 |
| pdf | 頁碼 | `page` | 無 |
| xlsx、xlsm、xls | sheet 在 workbook 的順序，含隱藏與略過的 sheet | `sheet` | 使用者調換 sheet 順序（新版本） |
| csv | 1 | `sheet` | 無 |
| md、txt | 頁首在正規化後文字中的字元位移，從 1 起算。位置說明寫在 `label` | `document` | 只有起點改變的頁會換號 |
| png、jpg、jpeg、webp、svg | 1。`label` 是「影像」 | `page` | 無 |
| tif、tiff | frame 序號。`label` 是「第 N 個 frame」，只有一個 frame 時是「影像」 | `page` | 無 |

md 與 txt 的選擇（研究 2.11）：

| 選項 | 說明 | 選擇 |
|---|---|---|
| (a) 頁的序號 | 改 `page_target`、`split_level` 時全部重編 | 不選 |
| (b) 頁的第一行的行號 | 行號只由原檔決定。很長的一行切成數頁時，數頁的 `page` 相同 | 不選 |
| (c) 頁首的字元位移，加上 `label` | 位移只由原檔決定，同一行內的續頁也唯一。整數可以排序，符合 Cluster 與 Synthesize 的排序。給人看的位置寫在 `label` | 選這個 |

- `anchor` 寫 `line:起-迄` 與標題路徑（例 `line:120-168 §第 3 章 > 3.2 漏率`）。依據：W3C Web Annotation 說只用位置的 selector 很脆弱（〔讀了原文〕）。
- `page` 只用來排序與分組。正規化是：解碼、`\r\n` 與 `\r` 轉成 `\n`、移除 C0 控制字元與 `\f`。`page` 在一份文件內唯一且遞增。頁首不動時 `page` 不變。
- locator 可帶頁層級的欄位 `label`（字串），寫給人看的位置。同一頁的 container 與每筆 node 帶相同的 `label`。`label` 是通用欄位：之後 Excel 可寫 sheet 名稱，影像寫「影像」或「第 N 個 frame」（4.4 節）。`kmp.contract.Locator` 宣告它。
- `core.extract.text` 的 `label`：
  - 一般的頁寫「第 N 行起」。
  - txt 同一行內的續頁寫「第 N 行第 K 字起」。K 是原檔那一行的字元位置。
  - md 經過 render，行內位置只是近似值。md 同一行內的續頁寫「第 N 行（續 k）」，不寫可能錯的字數。
- 出處的顯示由 `kmp.okf.place` 統一產生。locator 有 `label` 時用 `label`。沒有時照舊寫「第 N 頁」，pptx 與 pdf 的顯示不變（tasks 3.6）。用到它的地方有四處：`core.synthesize.topics` 的出處字串、`kmp.okf.sources` 的註腳標題、`core.compose.okf_any` 的段落標題、`kmp.chunking` 的段落標頭。`core.densify.facts` 的 check 說明與 `show.py` 也在有 `label` 時用 `label`。`show.py -p` 仍以整數 `page` 篩選。
- 很長的一行切成數頁。切點依序是句末、逗號類標點或空白，都沒有時才硬切。切點不落在一個字元之內，也不落在數字與單位之間。每頁不超過 `page_max`。例外只有不能切的單一表列，這時記 info `block_over_page_max`。
- `core.synthesize.topics` 與 `core.compose.okf_any` 的版本號不加一。理由：只有 `kind: document` 的輸出改變，既有 project 沒有這種紀錄。加一會讓既有 project 的 Synthesize 全部重跑，多花 LLM 呼叫，輸出卻不變。
- sheet 名稱寫在 container 的 `title` 與 locator 的 `anchor`（`sheet:<名稱>`）。
- 試算表的 `label` 是「sheet「<名稱>」」，同一頁的每筆 node 相同。csv 的 sheet 名稱是「CSV」，`label` 是「sheet「CSV」」。xlsx 寫 sheet 的名稱。表格的 locator 另帶 `range`。表頭之前的說明列的 `anchor` 是 `sheet:<名稱> row:<列號>`。
- 長擷圖的片在同一頁，以範圍框與 `anchor`（「tile:1/12 y:0-1944」）區分（4.4 節）。

## 7. 數字

### 7.1 數字核對（`kmp.reading.unsupported`）

現行的行為（`kmp/reading.py` 第 17、25 到 29 行）：取出 `[A-Za-z0-9][A-Za-z0-9_.%/+-]*` 的 token，只核對含數字與全大寫的 token，token 是來源文字的子字串就通過。正負號被丟掉。

研究的實驗（研究 2.26，〔做了實驗〕，案例是研究者設計的）：31 個案例中現行誤放 15/17、誤擋 8/14。來源有 8 個數時，錯的 1 位整數有 92.4% 被放過。

新的規則（A17）：

1. token 邊界：整個 token 相等才通過。`5` 不再因為 `15.3` 通過。代號 `EX-1` 不再因為 `EX-12` 通過。
2. 數值正規化後比對：千分位、尾零、科學記號、正負號（含 `-5`、`10^-6`）、中文量級字（萬、億）。`1,234` 與 `1234`、`15.30` 與 `15.3`、`1.5e-3` 與 `0.0015`、`1.2 萬` 與 `12000` 都通過。
3. 百分比等於小數（`15.3%` 與 `0.153`）、日期的不同寫法（`2026-01-05`、`2026/1/5`、`2026年1月5日`）：做成可以關掉的規則，預設開啟。理由：它們放寬比對。研究的殘餘誤放來自這條（例：陳述 5 對來源 0.05），tasks 有量測項。
4. 單位：同一個數在來源帶了別的單位，而陳述的單位不在來源任何地方時才擋。理由：表格事實的單位常在表頭。
5. 估讀值：7.4 節。

這個函式也用在 Densify（`plugins/densify_facts/__init__.py` 第 121 行）與 Synthesize。改它會同時改變兩者的輸出（8.4 節）。

已知仍放過的情況：中文數字（「增加三倍」對「增加兩倍」）、方向與關係（「由 95% 降到 93%」對「由 93% 降到 95%」）。第 13 節。

### 7.2 Excel 的顯示寫法（`kmp.tables.show`）

依 ECMA-376 的 number format 語法實作，只用標準函式庫（A16，研究 2.7）：

| 項目 | 規則 |
|---|---|
| 區段 | 最多 4 個（正、負、零、文字）與條件區段（`[<0]`） |
| 字面值 | `"..."`、`\x`、`_x`（一個空白）、`*x`（省略）、`[$NT$-404]` 取出貨幣符號。顏色標記去掉 |
| 數字 | `0`、`#`、`?`、千分位、結尾逗號的縮放、`%`、`E+`、分數 `# ?/?` |
| 捨入 | `decimal` 的 `ROUND_HALF_UP`，先以 `repr` 轉成 Decimal。`#,##0` 的 1234.5 寫成 `1,235` |
| 科學記號 | 大寫 `E` |
| General | 整數寫全部位數，小數最多 15 位有效數字。刻意和 Excel 不同，理由：關鍵字搜尋要查得到完整的料號 |
| 讀不懂的格式 | 退回 General，info `number_format_fallback`（帶數量） |

日期（研究 2.5）：

| 位置 | 規則 |
|---|---|
| rdb 的值 | `YYYY-MM-DD`、`YYYY-MM-DDTHH:MM:SS`、`HH:MM:SS`。不加時區。理由：`select` 的範圍過濾與排序只對 ISO 8601 正確 |
| 可讀文字，格式明確（例 `yyyy/m/d`） | 寫顯示的字。和 ISO 8601 不同時加「（2026-01-05）」 |
| 可讀文字，格式依地區而變（內建 14、22 號、開頭有 `*`、`[$-...]` 的日期） | 只寫 ISO 8601。理由：顯示的字依看的人的電腦而變，不是檔案的內容 |
| General 格式的日期序號 | 照數字 |

範圍：csv 的可讀文字照原字串。txt、md、影像的數字本來就是讀者看到的字。

### 7.3 pptx 內嵌 workbook

| 選項 | 說明 | 選擇 |
|---|---|---|
| (a) 不改 | `_show` 只處理百分比 | 不選 |
| (b) 改用 `kmp.tables.show` | pptx 與 Excel 同一套規則 | 選這個 |

理由：同一份 Excel 內容嵌在 pptx 與單獨上傳，應該得到相同的文字。`_show` 在 38 個格式中只有 9 個和顯示相同（研究 2.6，〔做了實驗〕）。

影響：

- `plugins/extract_pptx/__init__.py` 第 321 到 327 行的 `_show` 與第 401 行的 `_num` 改用 `tables.show`。`core.extract.pptx` 的版本號加一。
- 含內嵌 workbook 的投影片，頁單元與事實的文字可能改變。事實的 id 是內容的雜湊，所以改變的事實會重新分群。
- repo 內含內嵌 workbook 的樣本只有 `samples/sample-03.pptx` 第 9 張。它的值是 General 格式的 45.2、46 等，新舊寫法可能相同。要跑測試確認。
- 要更新的測試與答案：`tests/test_extract_score.py`（讀 `samples/*.extract.json`）、`samples/sample-03.extract.json`、`samples/sample-03.expected.json`、`tests/test_plugins.py` 中 pptx 的測試。改變時更新答案，並在 commit 訊息寫明原因。
- README 寫明：已處理的 pptx 重跑時，含內嵌 workbook 的頁可能重新分群。

### 7.4 估讀值與取得方式

規則（研究 2.18、2.26）：

1. 估讀值的標記：來源文字中，一個數值只以「≈ 數值」或「約 數值」出現時，事實或知識引用這個數值也要帶「≈」或「約」，否則 `unsupported` 回報它。理由：實驗中「1月良率為45%」對來源「≈45%」通過現行核對，估計值變成確定的值。這是程式核對，不靠提示詞。
2. 圖片描述中沒有核對過的數值（D150 的 `unsupported` 欄位）：`kmp.reading` 寫出 figure 的文字時，在這些數值前加「〔未核對〕」。Densify 的提示要求帶「〔未核對〕」的數值不寫成事實。
3. `derived` 標記：Densify 在事實的 payload 加選填欄位 `derived`，值是被引用 node 的取得方式的集合：`ocr`（OCR 的文字）、`figure`（圖片描述）、`chart_estimate`（圖片描述中帶「≈」的數值）。Synthesize 的知識取被引用事實的聯集。`core.compose.knowledge` 在含 `figure` 或 `chart_estimate` 的知識標題加註「（含圖片判讀的數字）」。
4. 原生圖表（pptx、xlsx 的 chart part）有精確的資料，不帶 `derived`。

`derived` 是新欄位，`kmp.types` 的 `core/unit.fact@0` 與知識的 schema 加選填欄位。依據：Wikidata 以限定詞 P1480 標出「約」「推測」（〔子代理讀了原文〕）。沒有找到量測。

## 8. Cluster 與 Synthesize

### 8.1 Cluster（`core.cluster.topics`）

現況（研究 2.25，〔讀了 repo 程式〕）：切批依（來源、頁、id）排序，一批通常只含一份文件。只有一批時不合併（`plugins/cluster_topics/__init__.py` 第 120 行）。主題清單整份放進每一批的歸類提示，超過 `prompt_chars` 時那一批不送出（第 132 到 137、159 到 160 行）。舊事實留在原主題（第 101 到 108 行）。

選項：

| 選項 | 說明 | 選擇 |
|---|---|---|
| (a) 現行 | LLM 擬主題、一輪合併、整份清單歸類 | 不選 |
| (b) embedding 分群加 LLM 命名（BERTopic） | TopicGPT 的表中 ARI 最低 | 不選 |
| (c) 階層式（GraphRAG 的 Leiden、RAPTOR） | 要先有實體圖。新內容會改變大部分結構 | 不選 |
| (d) TopicGPT 式的混合 | LLM 擬主題與歸類，embedding 輔助合併與候選 | 選這個 |

改動：

| 改動 | 設定 | 預設 | 依據 |
|---|---|---|---|
| 擬主題時每來源最多取 N 筆，依頁平均抽。歸類仍處理全部事實 | `propose_per_source` | 200 | 實驗：大表佔擬主題批次的比例從 80% 降到 20%（〔做了實驗〕，只量批次組成）。200 是實驗用的值，沒有品質依據 |
| 合併重複做，直到沒有相似的配對。每輪把相似的配對送 LLM 判斷 | `merge_similarity` | 0.7（原本 0.5） | 第 9 階段實測：bge-m3 上 0.7 送出全部 15 對同義名稱，0.8 漏 2 對（8.5 節） |
| 有 `ctx.embed` 時用主題名稱與說明的 embedding 的 cosine。沒有時用字元 2-gram 的 Jaccard | `merge_similarity_ngram` | 0.1（原本 0.5） | 第 9 階段實測：0.5 只送出 15 對同義名稱的 1 對，0.1 送出全部。它分不出同義與相關 |
| 每次執行，新主題與全部主題（含沿用的舊主題）一起合併。只有一批時也合併 | | | 研究 2.25 |
| 主題清單超過 `prompt_chars` 時兩層歸類：先為每筆事實挑 top-k 候選主題，再由 LLM 在候選中選 | `assign_candidates` | 20 | Infer–Retrieve–Rank、TopicGPT 的程式碼。k 沒有依據 |
| 一筆事實維持一個主題 | | | 沒有依據證明多重歸屬較好 |
| 重整：單一來源主題的比例超過門檻時，舊主題之間也比對並合併。合併的舊主題，事實移到合併後的主題，留 info `topics_reorganized` | `reorg_single_source_ratio` | 0.5 | GraphRAG 說新內容會改變結構。門檻沒有依據 |
| 三個 info：每個主題的來源數、單一來源主題的比例、各來源佔擬主題批次的比例 | | | 讓單一來源主導看得見（〔推論〕） |

重整是「既有的群組保持穩定」的例外。只在門檻成立時發生，而且有 info。

第 7 階段實作時補的決定（design 沒有寫）：

- 合併的判斷是逐對的是非題（`merge.prompt` 改寫，回覆 `{"pairs": [{"pair", "same"}]}`），不是讓 LLM 重寫主題清單。併後保留排序在前的名稱與說明（沿用的舊主題在前），所以舊主題的名稱不變。
- 每輪一個主題最多出現在一對（第 9 階段改成 5 對，見 8.5 節）。併後的主題沿用原本的文字，下一輪只會和跟它相似的主題再比。這樣 A 像 B、B 像 C 時，A 與 C 不會因為串接而併在一起。
- 輪數上限 `merge_rounds` 預設 5，沒有依據。到上限仍有相似的配對時記 warning `merge_rounds_reached`。
- 重整只在有新單元的執行發生。沒有新單元時 Cluster 不呼叫 model，群原樣輸出。
- 兩層歸類只在有 `ctx.embed` 時做。沒有時照舊送整份清單（使用者決定）。擬主題的「現有主題」清單太長時，也只列和這一批最相近、放得下的主題。
- embedding 一律在同一步的 LLM 呼叫之前取，最後一次呼叫是 LLM。平台記在 producer 的 model 是最後一次呼叫的 model（`pipeline._execute`），所以是 LLM。

### 8.2 Synthesize（`core.synthesize.topics`）

| 改動 | 位置 | 依據 |
|---|---|---|
| 數字核對換成 7.1 節的新規則 | `kmp.reading` | 研究 2.26 |
| 核對依據只有引用的事實的文字。去掉主題名稱與出處字串「〔文件 A 第 N 頁〕」 | `plugins/synthesize_topics/__init__.py` 第 105 到 106、162 行 | 實驗：「漏率為 7」因為「第 7 頁」而通過，主題名稱「2025 年第 4 季」讓 `2025`、`4` 通過（〔做了實驗〕） |
| 切批前依事實裡的代號（機台、批號）排序，同一個實體的事實落在同一批 | `order`（第 65 到 68 行） | 研究 2.26 的建議 b |
| 跨批 conflict：程式找出候選配對，送 LLM 逐對判斷 | 新的步驟 | WikiContradict、DRAGged：明確地逐對提問較好（〔子代理讀了原文〕） |
| 正規化後完全相同的事實（文字、數字、代號都相同、來源不同）併成一個代號，出處列出全部來源 | 建代號的地方（第 80 到 92 行） | 研究 2.27 |
| 知識的 `derived` 取被引用事實的聯集 | 輸出 | 7.4 節 |
| 出處字串依 locator 的 `kind` 寫（第 6 節）。同名的來源加 sha256 前 8 碼 | `where`（第 86 行） | 研究 2.11、2.16 |

候選配對的規則：

1. 兩筆事實的來源不同。
2. 兩筆事實含同一個代號（用 7.1 節的 token 規則取出）。
3. 把數字遮住後，兩筆的字元 2-gram Jaccard 不低於 `conflict_similarity`（預設 0.1，原本 0.6。第 9 階段實測，見 8.5 節）。
4. 兩筆的數值正規化後不同。
5. 每個主題最多 `conflict_pairs_max`（預設 50）對。超過時留 info `conflict_pairs_truncated`。

選項 c（以各批的句子再問一次）不採用。理由：它只看到通過核對的句子，看不到原始事實，也沒有依據證明比逐對判斷好。

第 7 階段實作時補的決定（design 沒有寫）：

- 依代號排序只在一群要分成多批時做。只有一批時順序與提示和改動前相同，既有 project 的快取仍命中。代號取事實裡第一個代號，沒有代號的事實排在最後。
- 候選配對只找落在不同批的兩筆。同一批的矛盾由那一批的呼叫處理。逐對判斷的回覆是 `{"conflict", "statement", "note"}`，statement 與 note 也要通過數字核對。
- 陳述提到引用事實自己的頁或行（「第 7 頁的表格」）時，先去掉「第 N 頁／張／行／列」再核對。N 只限引用事實的頁（txt、md 取 `label` 裡的數字）。「漏率為 7」仍被擋下。
- 正規化後相同的事實合併時不限來源不同。同一份文件內重複的事實也併成一個代號，出處列出每一頁。
- `core.compose.knowledge` 另在只含 `ocr` 的知識標題加「（含 OCR 讀取的文字）」。理由：使用者要求取用方看得出知識引用了 OCR 的文字。

### 8.3 同一內容重複出現

| 情況 | 處理 | 研究 |
|---|---|---|
| sha256 相同 | `run.py` 略過，不上傳 | 2.27 |
| 檔案或頁的近似重複 | 不刪。`report.py` 比對 Extract 文字的 5-gram Jaccard，不低於 `near_duplicate`（預設 0.7，沒有依據）時記 info `near_duplicate_of`，帶對方的來源 id 與相似度 | 2.27：只改一個數字的新版本 Jaccard 0.941，刪掉會遺失 conflict |
| 事實正規化後完全相同、來源不同 | Synthesize 併成一個代號（8.2 節） | 2.27 |
| 事實相近、數字不同、來源不同 | conflict 候選（8.2 節） | 2.27 |
| 使用者宣告的新版本（`supersedes`） | 2026-12-27 由 D250 在平台核心實作，plugin 不用讀來源紀錄。原本的決定：這次不處理。plugin 要讀到來源紀錄，要改 `pipeline.py` 的 `_inputs`，研究沒有確認 | 2.27 |
| 同一文件內重複（頁尾） | 現有的範本規則（D154） | |
| SVG 的文字與 OCR 重複 | 接受 | |

不用 embedding 或感知雜湊去重。理由：13 個 embedding model 分辨「成長 2%」與「成長 20%」的準確度約 0.54（〔只讀摘要〕）。dHash 把「只改了標籤數字」的圖表判成相同（〔做了實驗〕）。

### 8.4 對現有 pptx 與 pdf pipeline 的影響

| 改動 | 影響 | 要重跑的測試 |
|---|---|---|
| 數字核對（7.1） | Densify 被拒收的事實改變（較少誤擋、較少誤放）。事實的集合改變，Cluster 為新的事實重問 model | `tests/test_plugins.py` 的 densify 與 synthesize 測試、`tests/test_knowledge.py`、`tests/test_figure_numbers.py`、驗收測試（fake driver） |
| 估讀值與〔未核對〕（7.4） | 引用圖片描述的事實可能被拒收或改寫 | 同上，加 `tests/test_figure_numbers.py` |
| Synthesize 的核對依據（8.2） | 原本因頁碼或主題名稱而通過的句子不通過 | `tests/test_knowledge.py`、`tests/test_plugins.py` |
| Cluster 的改動（8.1） | 主題清單與歸類改變。舊主題在重整時可能合併 | `tests/test_plugins.py` 的 cluster 測試、`samples/pipeline/score.py`（BCubed，合成語料，`docs/experiments/default-pipeline.md` E1） |
| 圖片類別與 `{origin}`（4.4） | 提示詞改變，描述的快取不再命中。pptx 的圖片可能被分到 `screen` 或 `code` | `tests/test_plugins.py` 的 figure 測試。伺服器上 sample-02、sample-03 的分類比對（tasks 第 9 階段） |
| 內嵌 workbook（7.3） | sample-03 第 9 張可能不變 | `tests/test_extract_score.py`、`samples/sample-03.extract.json` |
| 出處的顯示（第 6 節） | pptx、pdf 的顯示不變（`slide`、`page`） | `tests/test_knowledge.py` |
| OCR 失敗的處理（4.4、9.3） | 單張圖的 4xx 不再擋整份文件 | `tests/test_platform.py` 的 OCR 測試 |

伺服器上的比對：用 sample-01、02、03 重跑，和 `docs/experiments/default-pipeline.md` 的 E5、E6 比較事實數、主題數、被拒收的句子數。

### 8.5 第 9 階段依實測做的改動

量測的方法與數字在 `docs/experiments/general-pipeline-stage9.md`。決策是 D238 到 D241、D244、D245。

Cluster（`core.cluster.topics` 0.5.0，「其他內容」的規則到 0.6.0）：

- 擬主題的 Prompt 寫明依對象分主題，不依文件種類、時間或數值種類分。一個對象有 3 到 30 個單元時自成一個主題，超過時再依面向分。
- 後面的批看得到前面各批的提議。多批時 Prompt 說明這一批只是全部單元的一部分。只有一批時（通常是第一份文件），Prompt 說明之後還會加入更多文件，不要把不同的對象併成一個主題（D245）。
- 合併時每輪一個主題最多和 5 個主題比。名稱的代號不同時不送出。
- 回覆不是合格的 JSON 時，把這一批切成兩半各問一次（擬主題與歸類）。
- 歸類後沒有主題的單元放進固定的群「其他內容」。這個群不沿用，也不列給 LLM，下次重新分。2026-12-28 起，它可以只有一個成員，歸類失敗的單元也放進去。歸類失敗的每個單元各記一筆 warning `unit_not_grouped`，另記一筆 `units_not_grouped` 寫出筆數。處理報告在受影響的檔寫出筆數（D258）。
- 有 `ctx.embed` 而呼叫失敗時，錯誤往上傳，不改用字元 2-gram（D244）。服務中斷時的處理見 9.3 節的 2026-12-27 更新。沒有設定 embedding 服務時照舊用字元 2-gram。
- `prompt_too_long` 寫出那一批的事實數。

Synthesize（`core.synthesize.topics` 0.4.0）：

- 回覆格式的 `refs` 只能是這一批的代號，清單有長度上限，而且排在 `note` 之前。
- Prompt 定義 conflict：對象、量、時間、種類都相同，值卻不同。事實沒有寫明時間不同時，不可以自己推測。
- 程式擋下只靠估讀誤差成立的 conflict（相差不超過 5%）。
- 回覆被截斷時切成兩半各問一次。

Densify（`core.densify.facts` 0.4.0）：

- 引用了錯的元素、但同一頁有依據的元素時，程式改正引用，留 info `fact_refs_repaired`。
- 頁上只剩 sheet 名稱時不問 model，也不報 `no_fact`。

Extract：

- `core.extract.ocr` 0.4.0：小圖先放大再送 OCR（`enlarge_to`、`enlarge_max`）。
- `core.extract.image` 0.2.0：SVG 指定的字型沒有安裝時，改用已安裝的 CJK 字型。

`kmp.reading`：估讀字樣接受「約為」「約是」「約有」「約在」。不含數字的代號（ET）可以由來源代號的開頭整段（ET-97）支持。

## 9. 平台核心

平台核心檔是 `pipeline.py`、`storage.py`、`artifact.py`、`formats.py`、`mcp_server.py`、`gateway.py`、`profile.py`、`control.py`、`access.py`。協調者決定採用四項改動。協調者讀程式逐項確認：三項要改核心，一項不必（9.2）。第 3 階段另加一項 1 行的改動（9.4b）。

### 9.1 `pipeline.py`：plugin 經 `ctx.embed` 呼叫 embedding

| 項目 | 內容 |
|---|---|
| 要改的檔 | `packages/kmp-platform/src/kmp_platform/pipeline.py`（`_execute` 建 `ctx` 的地方）。SDK 的 `kmp/plugin.py` 加型別說明（不是核心） |
| 改什麼 | `ctx` 加 `embed`。有設定 embedding 服務（`gateway.embed_model()` 不是 None）時，`ctx.embed(texts)` 經 `gateway.embed(project, model, texts)` 回傳向量，用 `_calls` 限制並行數，並把 model 記進這次執行用到的 model。沒有設定時 `ctx.embed` 是 None |
| 改動大小 | 約 5 行 |
| 為什麼一定要改核心 | plugin 不能 import `kmp_platform`（2.7 節），`ctx` 是 plugin 唯一的服務入口（2.8 節）。`StageContext` 的說明寫新增 handle 屬於 spec 變更 |
| 不改時的代價 | Cluster 的合併與候選主題只能用字元 n-gram。它能不能代替 embedding 沒有驗證（研究 2.25） |
| 已知的上限 | 輸入指紋不含 embedding model。換 model 時 Cluster 不會自動重跑。`ponytail:` 註解寫明 |

plugin 要處理 `ctx.embed` 是 None 或不存在（驗收測試的 fake driver 可能沒有它）的情況，改用字元 n-gram。

### 9.2 Extract 之後對沒有輸出的來源記 warning `source_unclaimed`：不改核心

讀程式的結果：

- `plan()` 是公開的唯讀函式，回傳每個（plugin, 處理單位）的狀態（`pipeline.py` 的 `plan`）。
- `storage.records(key, "extract", unit)` 與 `storage.runs(key, "extract")` 讀得到 Extract 的輸出與執行狀態。
- 所以「沒有輸出也沒有失敗」可以在核心之外算出。

做法：新的唯讀模組 `packages/kmp-platform/src/kmp_platform/report.py`（不在核心清單內，和 `show.py` 同一層）。

| 項目 | 內容 |
|---|---|
| 規則 | 一個 active 的來源，同時符合：(1) Extract 沒有現行輸出。(2) Extract 沒有 status 不是 ok 的執行。(3) `plan()` 中這個來源的 Extract 沒有 `pending` 或 `wait`。符合時記 warning `source_unclaimed`，帶副檔名 |
| 誰看得到 | `run.py build` 的輸出、`show.py`、處理報告的 artifact part（9.4）。任何呼叫 `upload` 的 pipeline 只要讀處理報告或 `show.py` 就看得到 |
| 改動大小 | 核心 0 行。`report.py` 約 20 行 |
| 和改 `pipeline.py` 比 | 改 `plan()` 會讓唯讀函式寫資料庫，或在回傳值加入不是 plugin 的鍵（現有測試以相等比對 `plan()` 的結果，`tests/test_platform.py` 第 257 行）。所以不改 |
| 已知的上限 | warning 不寫進 `runs` 表，是讀取時算出的。Dagster 的畫面不會顯示它，除非 `kmp_dagster` 也讀 `report.py`。這次不改 `kmp_dagster` |

### 9.3 `gateway.py`：OCR 斷線時之後重試

| 項目 | 內容 |
|---|---|
| 要改的檔 | `packages/kmp-platform/src/kmp_platform/gateway.py` 的 `_recognize`（`ocr`、`table`、`document` 共用） |
| 改什麼 | `_post` 重試後仍是逾時、連不上、429 或 5xx 時，改丟出 `services.ServiceUnavailable`（名稱是「ocr 引擎」，原因是例外的類別名稱）。4xx 照原樣丟出。`services` 在函式內 import，避免 `pipeline`、`services`、`gateway` 的循環 import |
| 改動大小 | 約 6 行 |
| 結果 | `_execute` 已把 `ServiceUnavailable` 記為 `unavailable`，不提交，保留待處理。同一個輸入連續 `MAX_UNAVAILABLE`（3）次才記為 failed（`pipeline.py` 的 `_execute`、`services.py` 第 29 行）。Dagster 的 sensor 下一輪重試 |
| 為什麼一定要改核心 | plugin 不能 import `kmp_platform.services`（2.7 節），所以 OCR plugin 不能自己丟出這個例外。框架只認得這個類別 |
| 不改時的代價 | OCR 服務斷線時，整批文件記為 failed，服務恢復後不會自動補跑（研究 2.20） |
| 範圍 | 只改 OCR。model 與 embedding 呼叫有同樣的缺口，這次不改 |

`run.py build` 遇到 `ServiceUnavailable` 時，印出「OCR 服務不在線，稍後再執行 build」並結束（`run_units` 在其他單位提交後丟出例外）。這是 `run.py` 的改動，不是核心。

**2026-12-27 更新（D246、D247）**：

- model 與 embedding 呼叫現在和 OCR 相同，中斷時丟出 `ServiceUnavailable`。
- 上表寫「Dagster 的 sensor 下一輪重試」，這不正確。run key 是輸入指紋，單位沒有提交時指紋不變，所以 sensor 不會再觸發。`run.py build` 也不會自己重跑。
- 現在由 gateway 在同一次呼叫裡等服務恢復，最多約 5 分鐘。超過時照上表的方式結束。
- embedding 每批最多送 32 段文字。

**2026-12-27 更新（D253）**：

- 上表寫「連續 `MAX_UNAVAILABLE`（3）次才記為 failed」，這條規則已取消。單位一直待處理。
- 補完之前，平台不發佈受影響的成品。`run.py build` 印出哪個服務、幾個單位、哪些檔案。

**2026-12-27 更新（D254、D256）**：

- 超過約 5 分鐘時，Dagster 的 sensor 隔 10 分鐘與 60 分鐘自動再觸發，同一個輸入最多 3 次。
- 資料提供者可以用 `run.py remove` 移除每次都讓服務當掉的檔案。

### 9.4 處理報告放進 artifact

選項：

| 選項 | 位置 | 改動 | 問題 |
|---|---|---|---|
| (a) Compose plugin 讀得到 check | `pipeline.py` 的 `_inputs` 與輸入指紋 | 要定義新的輸入、改指紋規則 | 失敗的來源沒有下游紀錄，Compose 的輸入不變就不重跑，報告會過期。Compose 的紀錄要有 support，報告沒有可引用的輸入 |
| (b) 發佈時附上報告 | `artifact.py` 的 `publish_parts` | 保留一個 composer 名稱 `core.platform.report`。部件的 composer 是它時，items 由 `report.items()` 產生，不讀 Compose 紀錄 | 無 |
| (c) `run.py` 把報告寫進 profile，交給 Compose plugin | 不改核心 | profile 的每個版本都夾帶報告。只有 `run.py` 的使用者有 | 把資料放進設定，不是最佳解 |

選擇 (b)。理由：改動最小，發佈當下產生，所以和發佈的內容一致，不會過期。

| 項目 | 內容 |
|---|---|
| 要改的檔 | `packages/kmp-platform/src/kmp_platform/artifact.py` 的 `publish_parts` |
| 改什麼 | 部件的 composer 是 `core.platform.report` 時，items 用 `report.items(project, key)`（兩個 `core/file@0`：`processing-report.md` 與 `processing-report.json`）。其他部件不變 |
| 改動大小 | 約 4 行。報告的內容在 `report.py`（不是核心） |
| 報告 item 的欄位 | classification 是全部 active 來源中最高的一級（報告列出全部的檔名）。locators 列出全部來源。review 是 `auto-passed` |
| 不改時的代價 | Agent 讀不到「哪些來源、哪些頁沒有進知識」。缺少的內容等於無聲遺失（原則 2） |
| 使用方式 | `run.py` 的 `<project>/okf-knowledge` 加部件 `{"name": "report", "type": "files", "composer": "core.platform.report"}` |

主題頁與 `index.md` 不加「未納入的內容」一節。理由：Compose 讀不到 check，要做就要選項 (a)。Agent 從 `report` 部件讀得到同樣的資訊。

### 9.4b `pipeline.py`：`_locators` 合併時保留 `label`

| 項目 | 內容 |
|---|---|
| 要改的檔 | `packages/kmp-platform/src/kmp_platform/pipeline.py` 的 `_locators` |
| 改什麼 | 同一頁有多個不同的 locator 時，框架只留 `source`、`page`、`kind`。改動後也留 `label`（取第一個有值的） |
| 改動大小 | 1 行 |
| 為什麼一定要改核心 | 頁單元與引用多個 node 的事實由框架合併 locator。合併時 `anchor` 與其他欄位都被丟掉。plugin 改不到這一步 |
| 不改時的代價 | 合併後只剩字元位移，出處只能寫「第 N 頁」或位移，使用者看不懂 |
| 不影響既有輸出 | 沒有 `label` 的 locator 合併結果逐位元組相同。測試 `test_locators_of_pptx_and_pdf_are_unchanged_by_label` 以 pptx 與 pdf 的輸出比對 |
| MCP | `formats.py` 把 locators 原樣存進 jsonb，`mcp_server.py` 原樣回傳。`label` 不必改這兩個檔就會帶出 |

### 9.5 其他核心檔

| 檔案 | 不改的理由 |
|---|---|
| `storage.py` | record、blob、runs 的形狀不變。`runs` 只留最後一次執行，處理報告只反映目前的狀態。要歷史時再改 |
| `formats.py` | 四種 part 的格式不變。rdb 的型別要求由 `core.compose.sheets` 正規化（5.3） |
| `mcp_server.py` | `select`、`read`、`search` 已足夠 |
| `profile.py` | 新設定在各 plugin 的 `config_schema` 內宣告 |
| `control.py`、`access.py` | 與格式無關 |

研究建議但這次不做的核心改動：

- 框架的例外訊息只記類別（研究 2.29）。替代：plugin 接住函式庫的例外，改丟出只含代碼的例外（第 4 節開頭）。
- project 層 plugin 讀得到來源紀錄（`supersedes`，研究 2.27）。研究沒有確認做法。

## 10. 依賴、外部工具與上限

### 10.1 依賴

| 項目 | 用途 | 狀態 |
|---|---|---|
| 標準函式庫 `zipfile`、`xml.parsers.expat`、`xml.etree`、`csv`、`html.parser`、`codecs`、`decimal`、`base64`、`subprocess` | 安全檢查、XML、csv、HTML、編碼、數字格式化、呼叫 LibreOffice | 不加 dependency |
| Pillow 13.0.0 | 影像 | 已安裝 |
| pypdfium2 | PDF 轉圖、resvg 的退路 | 已安裝 |
| openpyxl 3.1.5 | xlsx、xlsm | 已安裝 |
| python-pptx | ppt 轉出後的讀取、Excel chart | 已安裝 |
| markdown-it-py | md 解析 | 已在 repo 的環境（dagster 經 rich 帶入）。`plugins/extract_text/pyproject.toml` 宣告 `markdown-it-py>=3` |
| `resvg_py` | SVG 轉圖 | 新的 dependency。`plugins/extract_image/pyproject.toml` 宣告 |
| LibreOffice（`soffice`） | ppt、xls、EMF、WMF，以及 SVG 的退路 | 外部工具。伺服器目前沒有 |

不加的 dependency 與理由：

- defusedxml：pyexpat 加 handler 取代（A6）。
- xlrd：不讀圖表與圖片（研究 2.23）。
- cairosvg：要系統的 cairo，有 CVE（A5）。
- charset-normalizer：短文會變成無聲亂碼（A14）。研究也提到可以用它在拒收訊息附上猜測，這次不做（多一個宣告的 dependency，只為了提示）。
- ssf、q2numfmt：相符數較低，ssf 與新版 babel 不相容（A16）。
- mdit-py-plugins：三個前處理取代（A15）。

### 10.2 resvg 的安裝與退路

已知的環境事實：三台伺服器都是 x86_64 的 Ubuntu（22.04 與 24.04，glibc 2.35 與 2.39，Python 3.10 與 3.12），沒有對外網路，要用離線的 wheel。

- tasks 有一項：從 PyPI 取得符合這些平台的 `resvg_py` wheel，離線安裝，執行一張合成 SVG 的轉圖，並確認能不能設定自訂的影像解析器。
- 退路：`resvg_py` 不能安裝或不能 import 時，`core.extract.image` 改用 LibreOffice 轉 PDF，再以 pypdfium2 轉圖，info `svg_rendered_by_libreoffice`。兩者都不可用時，略過＋`svg_render_failed`，文字仍輸出。
- 退路的程式只有一個分支：`try: import resvg_py` 失敗時走 `kmp.office`。

### 10.3 LibreOffice 的執行條件

伺服器目前沒有 LibreOffice，也沒有中文字型。使用者已同意安裝。安裝要 sudo，由協調者與使用者執行（tasks 第 9 階段）。

`kmp.office` 的規則（研究 2.23）：

1. 每次一個新的 profile 目錄，從準備好的 profile 複製（D290）。啟動前寫入 `registrymodifications.xcu` 的加固設定：關閉 macro 執行（`MacroSecurityLevel=3`、`DisableMacrosExecution=true`）、阻擋不受信任的外部連結（`BlockUntrustedRefererLinks=true`）、Calc 不更新連結。用完刪除。
2. `subprocess` 加 `start_new_session=True`。逾時時以 `os.killpg` 終止整個程序群組。理由：`soffice` 是啟動腳本，實際工作的是 `soffice.bin`（〔推論〕）。
3. 啟動時檢查版本。低於 24.8.4（CVE-2024-12425、CVE-2024-12426 修正的版本）時留 warning `office_outdated`。
4. 在不能連外網的環境執行。
5. 找不到 `soffice` 時拒收 `converter_missing`。
6. 伺服器裝 CJK 字型。

測試：需要 LibreOffice 或 resvg 的測試在找不到工具時以 `pytest.skip` 略過，不能失敗。

### 10.4 上限

上限分三類（研究 2.15）。安全上限的最大值寫在 manifest，使用者只能調低。

| 類別 | 上限 | 設定 | 預設 | 超過時 | 依據 |
|---|---|---|---|---|---|
| 安全 | 單檔大小 | `max_bytes` | 100 MB | 拒收 `too_large` | Google Sheets 100 MB〔讀了原文〕 |
| 安全 | zip 的 part 數 | | 1,000 | 拒收 `zip_limits` | Apache POI（Excel 報告 C） |
| 安全 | 單一 part 解壓縮大小 | | 200 MB | 拒收 `zip_limits` | 〔推論〕 |
| 安全 | 總解壓縮大小 | | 500 MB | 拒收 `zip_limits` | 〔推論〕。OWASP 要求以解壓縮後的大小判斷 |
| 安全 | 壓縮比（大於 100 KB 的 part） | | 100 倍 | 拒收 `zip_limits` | Apache POI |
| 安全 | Excel 的 cell 數 | `max_cells` | 1,000,000 | 拒收 `too_many_cells` | 實測 100 萬個 cell 約 1.7 GB。Unstructured 用 5,000,000〔讀了原文〕，推算約 8 GB |
| 安全 | 影像像素數 | `max_pixels` | 89,478,485 | 拒收 `image_too_large` | Pillow 的預設 |
| 安全 | SVG 大小 | `max_svg_bytes` | 10 MB | 拒收 `too_large` | 沒有依據 |
| 安全 | md 的 `data:` 圖片 | | 10 MB | 略過＋`image_reference_not_loaded` | 沒有依據 |
| 安全 | SVG 展開後的元素數 | `svg_max_elements` | 100,000 | 不轉圖＋`svg_render_failed` | librsvg 用 50 萬參照〔只讀摘要〕 |
| 成本 | txt、md 的頁數 | `max_pages` | 500 | 預設拒收 `too_many_pages` | 一頁一次 LLM 呼叫〔推論〕 |
| 成本 | TIFF 的頁數 | `max_pages` | 200 | 預設拒收 `too_many_pages` | 沒有依據 |
| 成本 | 清單的列數 | `list_max_rows` | 200,000 | 預設拒收 `too_many_rows` | 沒有依據 |
| 成本 | 表的欄數 | `max_cols` | 256 | 預設拒收 `too_many_cols` | 沒有依據 |
| 提醒 | 報表的列數 | `report_max_rows` | 500 | warning `large_report` | 沒有依據 |
| 品質 | 每頁大小 | `page_target`、`page_max` | 1,000、1,500 估計 token | 合併、切開 | 研究 2.11 |
| 品質 | 段落大小 | `node_max` | 500 估計 token | 切成數個 node | 研究 2.11 |
| 品質 | 影像長邊 | `max_side` | 8,000 px | 縮小＋`image_downscaled` | Claude API 的 8000×8000〔讀了原文〕 |
| 品質 | 長擷圖 | `tile_aspect`、`tile_height`、`tile_overlap` | 3、1.8、10% | 切片＋`image_tiled` | 沒有依據 |
| 品質 | 影像短邊 | `min_side` | 16 px | 略過＋`image_too_small` | 沒有依據 |
| 執行 | LibreOffice 逾時 | `timeout` | 300 秒 | 拒收 `conversion_timeout` | 沿用 `core.extract.render` |

成本上限預設拒收的理由：截斷的 artifact 看起來完整，Agent 看不到 Extract 的 warning。外部服務都拒收超過上限的輸入（研究 2.15）。設定 `on_limit: truncate` 時改成截斷：只處理前面的部分，留 warning（`text_truncated`、`pages_truncated`、`sheet_truncated`），並照 4.6 節在三處告知。

這和報告 A 的建議（sheet 截斷並告知）不同。協調者照報告 B 的三類規則統一處理，截斷保留為設定（研究第 3 節）。

## 11. 驗收的指標與合成資料

使用者不能提供真實資料。測試資料一律由程式產生，內容是虛構的。使用者描述真實文件的特性後再調整。產生資料不需要 model。需要 model 的量測在伺服器上執行。

### 11.1 每個 stage 的指標（研究 2.30）

門檻沒有外部依據。第一次量測後再定。

| Stage | 指標 | 怎麼量 | 需要 model |
|---|---|---|---|
| Acquire | 不支援的副檔名全部被擋下並回報。sha256 相同的檔被略過 | 程式比對 | 否 |
| Extract | 頁數相符。node 種類與數量相符。check 代碼集合相符。cell 的顯示字串完全相符 | `*.expected.json` | 否（影像的 OCR 與描述要） |
| Densify | 種下的數值事實的召回率（同一個值與同一個代號）。不受支持的數字為 0。每頁至少一筆事實或一筆 check | 以 7.1 節的核對比對 | 是 |
| Cluster | BCubed P、R。單一來源主題的比例。各來源佔擬主題批次的比例。主題數對種下的主題數。同一輸入跑兩次的 ARI。加入文件後舊事實留在原群的比例 | `samples/pipeline/score.py` 加指標 | 是 |
| Synthesize | 種下的 conflict 的召回率（同一批、跨批分開算）。同內容不同格式被誤判成 conflict 的次數。核對被擋的比例與原因。陳述中的數字全部出自引用事實 | 程式比對加人工抽查 | 是 |
| Compose | 每段知識有來源與頁的註腳。`select` 查得到種下的資料列。處理報告列出全部種下的失敗，狀態正確 | MCP 查詢 | 否 |

### 11.2 八組合成資料（研究 2.30）

由 `samples/gen_formats.py` 產生，固定的亂數種子。

1. 已知答案的 sheet：同一個值用不同的 number format 呈現（千分位、百分比、日期、科學記號、補零）。含 E1 的 41 個格式。expected 記下每個 cell 的顯示字串。
2. 已知數值的 chart：Pillow 畫的長條圖，一組有資料標籤、一組沒有。同一組值另存成 xlsx 的 chart（有快取值）。
3. 已知主題的混合格式文件集：8 個虛構主題，每個主題分散在至少 3 種格式，每個主題種下 M 筆事實。加一份 3,000 列的大表（清單與報表各一）。
4. 種下的 conflict：同一個機台的同一個量在兩種格式寫不同的值。一部分在同一批，一部分故意在不同批。conflict 放在「簡報與報表」之間，不放在「簡報與清單的資料列」之間（5.2 節）。另加「同內容不同格式」的配對（pptx 與匯出的 PDF、xlsx 與 csv、png 與 jpg），這些不應被判成 conflict。
5. 種下的版本：舊版與新版只差一個數字。
6. 種下的失敗：損壞的檔、加密的檔（PDF 用標準函式庫產生 RC4，研究 2.24 的做法）、不支援的副檔名、零位元組、超過上限、沒有 plugin 認領的副檔名。
7. 規模組：800 個主題、每個主題 5 筆事實。先用假的 model 量提示長度與兩層歸類的觸發，再在伺服器上用真的 model 量品質。
8. 數字核對的對抗組：研究 `d/numcheck.py` 的 31 個案例擴充成單元測試。

各格式的陷阱樣本另列在 tasks。來源：研究 2.2（E3 的 12 張表與 6 個 csv）、2.12（md 的 29 個情況與數學式）、2.14（英文 UTF-16 無 BOM、短的 GBK 與 EUC-KR、含少數中文字的英文 log）、2.21（白字透明 PNG、12-bit TIFF、APNG、1080×20000 長擷圖、XMP 帶 GPS 的 WebP）、2.22（billion laughs 的 UTF-16 版、Illustrator 式的內部 entity）、2.23（快取值與重算結果不同的 xls、含 VBA 的 xls、含外部連結圖片的 ppt）、2.9（內文帶作者前綴的註解）。

## 12. 實作階段

tasks 分十個階段，每個階段可以各自驗收。每個階段結束時，全部測試要通過：

`KMP_HIT_RATE=0.2 KMP_DRIVER=tests.acceptance.fake:make uv run pytest -q`

| 階段 | 範圍 | 為什麼在這個位置 |
|---|---|---|
| 0 | 數字核對與格式化（`kmp.reading`、`kmp.tables.show`） | 純函式，沒有外部依賴。後面的 Densify、Synthesize、sheet、pptx 都用它 |
| 1 | 安全檢查、拒收回報、處理報告（`kmp.safety`、`report.py`、`run.py`、pdf 加密） | 每個 Extract plugin 都用它。處理報告讓之後每個階段的失敗看得見 |
| 2 | 平台核心三項（`pipeline.py`、`gateway.py`、`artifact.py`） | 改動小、彼此獨立。提前做讓影像階段有 OCR 重試、Cluster 階段有 `ctx.embed`、處理報告能進 artifact |
| 3 | txt 與 md | 不需要外部服務。先確立頁與行號的規則 |
| 4 | 點陣影像與圖片 plugin 的改動 | 重用四個現有 plugin。需要服務但不需要 LibreOffice |
| 5 | csv 與清單到 rdb（含表卡） | csv 最簡單，先打通清單到 rdb 的路徑 |
| 6 | xlsx、xlsm | 依賴階段 5 的路徑 |
| 7 | Cluster 與 Synthesize | 依賴階段 2 的 `ctx.embed`。放在格式之後，讓合成的混合格式資料可以用來測試 |
| 8 | 需要外部工具的格式（SVG、ppt、xls、EMF、WMF） | 需要 resvg 或 LibreOffice。測試在找不到工具時略過 |
| 9 | 伺服器上的安裝、量測與驗收 | 需要真實 model、sudo 或伺服器的環境 |

與建議順序的差異：

- 建議的階段 0 拆成兩個（0 與 1）。理由：數字格式化函式估計數百行，和安全檢查放在一起，一位開發者一次做不完。
- 平台核心從建議的第 6 個位置移到第 2 個。理由：三項都小而獨立。影像階段需要 OCR 重試，Cluster 需要 `ctx.embed`。
- `source_unclaimed` 不改核心（9.2 節），所以放在階段 1 的處理報告。

## 13. 風險與取捨

- [報表誤判成清單，知識從 Synthesize 消失] → 總計列規則、`table_layout` 的 info、`layout_overrides`。
- [清單誤判成報表，產生大量事實] → 空值字樣、`large_report` 的 warning、Cluster 的每來源上限。
- [資料列與其他文件的 conflict 偵測不到] → 已知的限制。升級路徑見 5.2 節。
- [長文字清單的知識只靠長文字欄的規則進入主題頁] → 門檻要量測。
- [數值對但關係錯的陳述] → 已知的限制。新的核對仍放過方向相反（「由 95% 降到 93%」）、中文數字（「三倍」對「兩倍」）、比較與加總錯誤的陳述。這次不實作第二層核對。tasks 有在伺服器量測的工作項：對合成的陳述跑小型核對 model 與 LLM 判斷，量準確度與成本。量測之後再決定。理由：NLI 與 LLM 對數字也弱（EQUATE、Yue 等人 30.6%），第二層不能取代第一層（研究 2.26）。
- [百分比等於小數、日期拆分的規則放寬核對] → 可以關掉，要量測殘餘的誤放。
- [估讀值的規則讓圖片來的事實被拒收] → 要在伺服器量拒收的比例。
- [Cluster 的參數沒有依據] → 全部是設定，tasks 有量測項。
- [重整讓舊主題合併] → 只在門檻成立時發生，有 info。
- [影像加入預設清單後，pptx 與 pdf 的圖片也多出 OCR 與描述的成本] → README 寫出估算方法（每張圖最多三次 VLM 呼叫，1920×1080 約 2,691 token，研究 2.20）。在伺服器用 gateway 的 log 量測。
- [提示詞改變讓既有的描述快取失效] → 一次性的成本。README 寫明。
- [cp950 誤判其他編碼] → `looks_gb`。少於 8 個雙位元組字的檔案仍可能誤收。
- [LibreOffice 的 macro 與 SSRF] → 加固設定、程序群組、版本下限、不能連外網。macro 不執行沒有驗證，要在伺服器用合成檔測試。
- [resvg 讀本機檔] → 清除規則移除外部參照。自訂解析器沒有驗證。
- [expat 低於 2.7.2] → pyexpat 的 handler 擋 DTD 與 entity。在伺服器確認 Python 的 expat 版本。
- [處理報告列出全部檔名] → 報告的 classification 是全部來源中最高的一級。
- [`source_unclaimed` 不在 Dagster 的畫面] → 讀處理報告或 `show.py`。
- [合成資料與真實文件的差距] → 使用者描述真實文件的特性後調整樣本。
- [CSV 注入] → artifact 內不跳脫，給人下載 CSV 的出口才跳脫（不在本次範圍）。表卡取代全表轉換，這次不增加新的暴露面。

## Open Questions

沒有。

要量測後才能定的參數（`page_target`、`page_max`、`propose_per_source`、`merge_similarity`、`assign_candidates`、`reorg_single_source_ratio`、`conflict_similarity`、`near_duplicate`、`long_text_chars`、`tile_aspect` 等）寫在 tasks 第 9 階段的量測項。
