每個階段可以各自驗收。每個階段的最後一項都是執行全部測試：

`KMP_HIT_RATE=0.2 KMP_DRIVER=tests.acceptance.fake:make uv run pytest -q`

這個命令全部通過時，這個階段才算完成。每一項寫出要改的檔、要加的測試、完成的條件。「design X」指 `design.md` 的第 X 節，「研究 X」指 `docs/experiments/general-pipeline-research.md` 的第 X 節。測試資料一律由程式產生。

## 0. 數字核對與格式化

- [x] 0.1 數字核對改成 token 邊界加數值正規化（design 7.1）
  - 檔：`packages/kmp-sdk/src/kmp/reading.py`（`unsupported`）
  - 測試：新增 `tests/test_numcheck.py`。把研究 `general-pipeline-lab/d/numcheck.py` 的 31 個案例改寫成參數化的測試。另加正負號、`10^-6`、中文量級字、代號 `EX-1` 對 `EX-12` 的案例
  - 完成：應擋的 17 例最多放過 2 例（「三倍」對「兩倍」、方向相反），應放的 14 例全部通過。這兩個已知的誤放寫成 `xfail`，理由寫 design 第 13 節
- [x] 0.2 百分比等於小數、日期的不同寫法做成可以關掉的規則
  - 檔：`kmp/reading.py`（`unsupported` 加關鍵字參數，預設開啟）
  - 測試：`tests/test_numcheck.py` 加開與關兩組
  - 完成：關掉時「15.3%」對「0.153」不通過，開啟時通過
- [x] 0.3 估讀值的規則（design 7.4 第 1 點）
  - 檔：`kmp/reading.py`
  - 測試：`tests/test_numcheck.py` 加研究 2.18 的 5 個句子（「1月良率為45%」對「≈45%」不通過，「1月良率約45%」通過）
  - 完成：測試通過
- [x] 0.4 圖片描述中沒有核對過的數值加「〔未核對〕」（design 7.4 第 2 點）
  - 檔：`kmp/reading.py`（寫出 figure 文字的函式）
  - 測試：`tests/test_figure_numbers.py` 加一個 `unsupported` 欄位有值的 figure
  - 完成：輸出的文字在該數值前有「〔未核對〕」，其他數值不變
- [x] 0.5 `kmp.tables.show`：依 ECMA-376 的 number format 產生顯示字串（design 7.2）
  - 檔：`packages/kmp-sdk/src/kmp/tables.py`
  - 測試：新增 `tests/test_numfmt.py`。案例來自研究 `general-pipeline-lab/a/lo/fmt1900.csv` 與 `fmt1904.csv`（38 個計分的格式），另加：`#,##0` 的 1234.5 寫成 `1,235`、大寫 `E`、條件區段、日期格式依地區而變時寫 ISO 8601、序號 60、讀不懂的格式退回 General
  - 完成：38 個案例全部和參照相同。這個函式只 import 標準函式庫
- [x] 0.6 共用的 rdb 欄型別正規化函式（design 5.3）
  - 檔：`kmp/tables.py`（一個函式，輸入一欄的值，回傳正規化後的值與型別）
  - 測試：`tests/test_numfmt.py` 加 int 與 float 混合、空值字樣、日期、兩種型別仍混合時寫成文字
  - 完成：輸出餵給 `formats._check_rows` 不被拒絕
- [x] 0.7 執行全部測試
  - 完成：全部通過。Densify 與 Synthesize 的既有測試若因 0.1 改變，更新期望值，並在 commit 訊息寫明原因（design 8.4）

## 1. 安全檢查、拒收回報、處理報告

- [x] 1.1 `kmp.safety`：大小、zip（part 數、解壓縮大小、壓縮比、加密旗標、AES）、檔頭判斷
  - 檔：新增 `packages/kmp-sdk/src/kmp/safety.py`
  - 測試：新增 `tests/test_safety.py`。程式產生 zip bomb、加密旗標的 zip、副檔名與內容不符的檔
  - 完成：每種情況丟出帶固定代碼的例外，訊息帶實際值、上限值、建議（design 4 開頭）。不含檔案內容
- [x] 1.2 `kmp.safety`：pyexpat 的 XML 防護（design 4.5、A6）
  - 檔：`kmp/safety.py`
  - 測試：`tests/test_safety.py` 加研究 `general-pipeline-lab/c/xml_lab.py` 的 6 個攻擊樣本與 UTF-16 版本、Illustrator 式的內部 entity、OOXML 帶 DOCTYPE
  - 完成：6 個攻擊樣本全部拒收 `xml_dtd`。Illustrator 式的 SVG 可以解析。OOXML 帶 DOCTYPE 時拒收
- [x] 1.3 `kmp.safety`：加密偵測（design 4.1）
  - 檔：`kmp/safety.py`
  - 測試：程式產生 CFB 檔頭加 `EncryptionInfo` 名稱的檔、帶 FILEPASS 的最小 BIFF 檔、加密旗標的 zip
  - 完成：各自拒收 `encrypted`，detail 正確
- [x] 1.4 `kmp.safety`：文字的編碼偵測（design 4.2）
  - 檔：`kmp/safety.py`
  - 測試：新增 `tests/test_encoding.py`。用研究 `general-pipeline-lab/b/final_cascade.py` 的產生方式做 213 個合成例
  - 完成：至少 124 例正確，無聲亂碼最多 1 例（euc-jp 的已知例寫成 `xfail`）。英文 UTF-16 無 BOM 正確。10 字以上的 GBK 被拒收
- [x] 1.5 `kmp.safety`：上限的共用函式與三類的處理（design 10.4）
  - 檔：`kmp/safety.py`
  - 測試：`tests/test_safety.py` 加 `on_limit: reject` 與 `truncate` 兩種
  - 完成：預設拒收，訊息帶實際值與上限值。`truncate` 回傳截斷的提示
- [x] 1.6 `core.extract.pdf` 與 `core.extract.pptx` 的加密與 zip 檢查（design 4.9）
  - 檔：`plugins/extract_pdf/__init__.py`、`plugins/extract_pptx/__init__.py`，版本號加一
  - 測試：`tests/test_extract_pdf.py` 加合成的 RC4 加密 PDF（user 密碼與只有 owner 密碼各一，研究 2.24 的做法）。`tests/test_plugins.py` 加 zip bomb 的 pptx
  - 完成：user 密碼拒收 `encrypted`、detail `pdf_password`。只有 owner 密碼照常處理，有 info `pdf_permissions_only`。函式庫的例外訊息不出現在 check
- [x] 1.7 `kmp_platform/report.py`：每來源的處理報告與 `source_unclaimed`（design 9.2）
  - 檔：新增 `packages/kmp-platform/src/kmp_platform/report.py`
  - 測試：`tests/test_platform.py` 加：上傳一個沒有 plugin 認領的副檔名、一個 Extract 失敗的來源、一個正常的來源
  - 完成：三個來源的狀態依序是 `unclaimed`（帶 warning `source_unclaimed`）、`failed`、`complete`。`plan()` 的回傳值不變（第 257 行等既有測試通過）。報告有頁、事實、check 的數量，`dead` 的單位列在報告
- [x] 1.8 `report.py`：近似重複的 info `near_duplicate_of`（design 8.3）
  - 檔：`report.py`
  - 測試：上傳兩份只差一個數字的 txt（Extract 用測試內的假 plugin）
  - 完成：兩份都處理，報告有 `near_duplicate_of` 與相似度
- [x] 1.9 `run.py`：上傳前擋下不支援的副檔名與 sha256 相同的檔，`build` 結束時印出處理報告
  - 檔：`samples/pipeline/run.py`
  - 測試：`tests/test_platform.py` 或新增 `tests/test_run_pipeline.py`，用暫存目錄的合成檔
  - 完成：`.docx` 被擋下，報告狀態 `rejected_format`。重複的檔狀態 `skipped_duplicate`。同名不同內容的檔印出提醒
- [x] 1.10 `show.py` 顯示處理報告
  - 檔：`packages/kmp-platform/src/kmp_platform/show.py`
  - 測試：`tests/test_platform.py` 呼叫 `show` 的函式，檢查輸出有 `source_unclaimed`
  - 完成：測試通過
- [x] 1.11 執行全部測試

## 2. 平台核心三項

- [x] 2.1 `pipeline.py`：`ctx.embed`（design 9.1）
  - 檔：`packages/kmp-platform/src/kmp_platform/pipeline.py`（`_execute`）、`packages/kmp-sdk/src/kmp/plugin.py`（`StageContext` 加 `embed` 的說明）
  - 測試：`tests/test_services.py` 加：設定 embedding 服務（用既有測試的假 HTTP 服務）時，測試 plugin 經 `ctx.embed` 拿到向量。沒有設定時 `ctx.embed` 是 None
  - 完成：測試通過。核心改動約 5 行。`ponytail:` 註解寫明輸入指紋不含 embedding model
- [x] 2.2 `gateway.py`：OCR 斷線時丟出 `ServiceUnavailable`（design 9.3）
  - 檔：`packages/kmp-platform/src/kmp_platform/gateway.py`（`_recognize`）
  - 測試：`tests/test_services.py` 加：OCR 服務連不上時處理單位是 `unavailable`，服務恢復後同一個單位執行成功。OCR 回 400 時仍是 failed
  - 完成：測試通過。核心改動約 6 行
- [x] 2.3 `run.py` 接住 `ServiceUnavailable`
  - 檔：`samples/pipeline/run.py`
  - 測試：`tests/test_run_pipeline.py` 用斷線的 OCR 設定執行 build
  - 完成：印出「OCR 服務不在線，稍後再執行 build」，結束碼不是 0，已完成的單位已提交
- [x] 2.4 `artifact.py`：保留 composer `core.platform.report`（design 9.4）
  - 檔：`packages/kmp-platform/src/kmp_platform/artifact.py`（`publish_parts`）、`report.py`（`items()`）
  - 測試：`tests/test_platform.py` 加：發佈含 `report` 部件的 artifact，MCP 的 `read` 讀得到 `processing-report.md`
  - 完成：報告列出全部來源。classification 是來源中最高的一級。核心改動約 4 行
- [x] 2.5 `run.py` 的 `<project>/okf-knowledge` 加 `report` 部件
  - 檔：`samples/pipeline/run.py`
  - 測試：`tests/test_run_pipeline.py` 或既有的 pipeline 測試
  - 完成：artifact 有 `report` 部件
- [x] 2.6 執行全部測試

## 3. txt 與 md

- [x] 3.1 新增 `plugins/extract_text/`（manifest、`pyproject.toml` 宣告 `markdown-it-py>=3`、`defaults.yaml`）
  - 完成：`formats: [txt, md]`，`config_schema` 有 `page_target`、`page_max`、`node_max`、`split_level`、`max_pages`、`on_limit`、`encodings`
- [x] 3.2 txt 的讀取（design 4.2）
  - 測試：新增 `tests/test_extract_text.py`。合成檔：CRLF 與 CR、`\f`、C0 控制字元、行首空白、log、沒有標點的長文、`\x85` 與 `\u2028`
  - 完成：行號和以 `\n` 切行的結果相同。`\f` 是頁界。info 代碼正確
- [x] 3.3 md 的解析與三個前處理（design 4.3）
  - 測試：`tests/test_extract_text.py` 加研究 `general-pipeline-lab/b/md_exp.py` 的 29 個情況與 `md_math.py` 的數學式、front matter、註腳、刪除線、HTML 註解、`data:` URI 的 PNG、網址圖片
  - 完成：29 個情況的標題判斷和 markdown-it-py 一致。`$a*b*c$` 原文保留。註腳文字存在。網址圖片沒有連線
- [x] 3.4 切頁（design 4.3、6）
  - 測試：用研究 `general-pipeline-lab/b/page_exp.py` 的三種合成 md
  - 完成：每頁不超過 `page_max`（單一程式碼區塊或表格超過時例外，有 info）。頁不重疊。續頁的第一筆是標題路徑。`page` 是頁首的字元位移（從 1 起算），`label` 是「第 N 行起」或同一行內續頁的說明，`anchor` 是 `line:起-迄` 加標題路徑。改 `page_target` 後，起點不變的頁保留同一個 `page`。很長的一行切成數頁，每頁不超過 `page_max`（只有單一表列例外）
- [x] 3.5 `tests/conformance/` 的 Extract 合格檢查涵蓋 `core.extract.text`
  - 完成：合格檢查通過
- [x] 3.6 出處的顯示依 locator 的 `kind`（design 6）
  - 檔：`plugins/synthesize_topics/__init__.py`（`where`，第 86 行）、`plugins/compose_knowledge/`
  - 測試：`tests/test_knowledge.py` 加 `kind: document` 的事實
  - 完成：locator 有 `label` 時顯示 `label`（「第 N 行起」）。pptx 與 pdf 的顯示不變。`_locators` 合併時保留 `label`（design 9.4b）
- [x] 3.7 `run.py` 裝 `core.extract.text`
  - 完成：上傳合成的 md 後 artifact 有它的知識（fake driver）
- [x] 3.8 執行全部測試

## 4. 點陣影像

- [x] 4.1 新增 `plugins/extract_image/`（manifest、`defaults.yaml`）
  - 完成：`formats: [png, jpg, jpeg, webp, tif, tiff]`（svg 在第 8 階段加）
- [x] 4.2 開檔與像素檢查、EXIF 與 metadata 清除、ICC、CMYK、16-bit、透明、動畫、APNG、多頁 TIFF（design 4.4）
  - 測試：新增 `tests/test_extract_image.py`。用研究 `general-pipeline-lab/c/pillow_lab.py`、`pillow_lab2.py` 的合成影像
  - 完成：輸出的 PNG 沒有 `eXIf`、`tEXt`、`iTXt`、`zTXt`。16-bit 灰階不是全白。白字透明 PNG 的字看得見。2 億像素拒收 `image_too_large`。APNG 有 info `animation_first_frame`
- [x] 4.3 長擷圖切片與縮小
  - 測試：1080×20000 的合成擷圖
  - 完成：輸出數筆重疊的 `picture` 與一筆整張的 `page_image`，有 info `image_tiled`。每片寬度不被縮小
- [x] 4.4 輸出 container、`page_image`、`picture`（`standalone: true`）
  - 檔：`kmp/types.py` 的 `core/node.picture@0` 加選填欄位 `standalone`
  - 測試：`tests/conformance/` 的合格檢查
  - 完成：合格檢查通過
- [x] 4.5 圖片分類與描述加 `screen`、`code`、`{origin}`（design 4.4）
  - 檔：`plugins/extract_figure_type/`、`plugins/extract_figure/`（`__init__.py` 與 `defaults.yaml`），版本號加一
  - 測試：`tests/test_plugins.py` 檢查三種來源的提示詞內有對應的 `{origin}` 文字（project 的提示詞用到 `{origin}` 時）。簡報與文件的預設提示詞和改動前逐字相同（`test_prompts_of_slides_and_documents_are_unchanged`，design 4.4）
  - 完成：測試通過
- [x] 4.6 OCR 的 `min_side` 與單張圖的 4xx（design 4.4）
  - 檔：`plugins/extract_ocr/`、`plugins/extract_figure/`，版本號加一
  - 測試：`tests/test_plugins.py` 用回 400 的假 OCR 服務
  - 完成：該圖有 warning `ocr_failed`，描述有 warning `figure_without_ocr`，其他圖照常。小於 16 px 的圖沒有送出
- [x] 4.7 `run.py` 裝 `core.extract.image`
- [x] 4.8 執行全部測試
- [x] 4.9 `run.py` 預設裝上 OCR、圖片分類、圖片描述、貼圖表格，build 前檢查 OCR 與模型閘道的設定（design 4.4）
  - 測試：`tests/test_run_pipeline.py` 的 `test_default_pipeline_turns_images_into_knowledge`、`test_build_says_which_service_is_missing`、`test_image_plugins_can_be_turned_off_except_ocr`
  - 完成：擷圖與圖表進入 `okf-knowledge`，label 是「影像」。裝飾圖只分類，極小的圖不送出。pptx 與 pdf 樣本跑完。成本寫進 `samples/pipeline/README.md` 與 `docs/interfaces/default-pipeline.md`
- [x] 4.10 單獨上傳的影像不重複讀：`page_image` 帶 `standalone`，OCR 不送它，`core.extract.page` 跳過它
  - 測試：`tests/test_plugins.py` 的 `test_ocr_skips_the_page_image_of_a_standalone_image`、`test_page_skips_a_standalone_image`
- [x] 4.11 長擷圖的 OCR 在 Densify 只讀一次（`kmp.reading.tile_lines`），片被縮小時留 `image_tiles_downscaled`
  - 測試：`tests/test_extract_image.py` 的 `test_long_screenshot_ocr_is_read_once_in_order`（有位置、沒有位置）、`test_tiles_shrunk_by_max_side_are_reported`
- [x] 4.12 執行全部測試

## 5. csv 與清單到 rdb

- [x] 5.1 新增 `plugins/extract_sheet/`，先只收 csv（design 4.7）
  - 測試：新增 `tests/test_extract_sheet.py`。合成檔：各種分隔符號、欄內換行、欄數不一、中文表頭、年份表頭、沒有表頭、以 `=` 開頭的值、cp950 編碼
  - 完成：研究 E3 的 4 個有表頭的 csv 全部判成有表頭。`=` 開頭的值照原文
- [x] 5.2 table 的 `layout` 欄位與判斷規則（design 5.4）
  - 檔：`kmp/types.py`、`plugins/extract_sheet/`
  - 測試：用研究 `general-pipeline-lab/a/e3_layout_rule.py` 的 12 張合成表（先以 csv 與二維陣列測判斷函式）
  - 完成：夾小計列的報表判成報表。良率欄有 12% N/A 的清單判成清單。每張表有 info `table_layout`
- [x] 5.3 `core.densify.basic` 的頁單元帶 `layout` 與 sheet 名稱
  - 檔：`plugins/densify_basic/`，版本號加一
  - 完成：`tests/test_plugins.py` 的對應測試通過
- [x] 5.4 `core.densify.facts`：清單產生一筆表說明，長文字欄逐列產生事實（design 5.1、5.2）
  - 檔：`plugins/densify_facts/__init__.py`，版本號加一
  - 測試：`tests/test_plugins.py` 加 3,000 列的清單與術語表
  - 完成：3,000 列的清單只產生一筆表說明（`origin: program`），內容有 min、max、前 3 個值、3 列樣本。術語表的說明欄逐列產生事實
- [x] 5.5 新增 `plugins/compose_sheets/`：rdb 資料列與表卡（design 5.3）
  - 測試：新增 `tests/test_compose_sheets.py`
  - 完成：int 與 float 混合的欄發佈成功。MCP `select` 查得到種下的資料列。表卡有 `select` 範例，沒有全部的列
- [x] 5.6 `run.py`：`<project>/okf-knowledge` 加 `sheets` 與 `sheet_cards`，`conversions` 加 `sheet_cards`
  - 完成：artifact 有兩個新部件
- [x] 5.7 執行全部測試

## 6. xlsx 與 xlsm

- [x] 6.1 `core.extract.sheet` 加 xlsx、xlsm（design 4.6）
  - 測試：`tests/test_extract_sheet.py` 加 openpyxl 產生的合成 workbook：合併的 cell、多層表頭、凍結窗格、一個 sheet 多個表、formula 沒有快取值、錯誤值、序號 60、chart、圖片、註解、隱藏的 sheet 與列與欄
  - 完成：每種情況的輸出與 check 代碼符合 design 4.6
- [x] 6.2 開檔前的 cell 數檢查（design 4.6）
  - 測試：只寫 `<dimension ref>` 的合成 xlsx，宣告 600 萬個 cell
  - 完成：拒收 `too_many_cells`，沒有以一般模式開檔
- [x] 6.3 隱藏的內容預設不輸出（design 4.6，決定 5）
  - 測試：含隱藏 sheet、隱藏列、篩選隱藏列的 workbook，`hidden` 預設與 `include` 各一次
  - 完成：預設時 check 帶數量與位置，沒有 sheet 名稱，rdb 沒有隱藏列。`include` 時有 `retained_as: hidden_container` 與 `row_hidden`
- [x] 6.4 註解去掉作者前綴，`comments` 設定
  - 測試：內文開頭是「作者名稱:」的合成註解
  - 完成：輸出沒有作者名稱
- [x] 6.5 cell 的顯示字串用 `kmp.tables.show`
  - 測試：研究 `general-pipeline-lab/a/e1_make_formats.py` 產生的 workbook
  - 完成：每個 cell 的 `text` 和 `fmt1900.csv` 相同
- [x] 6.6 pptx 內嵌 workbook 改用 `kmp.tables.show`（design 7.3）
  - 檔：`plugins/extract_pptx/__init__.py`（`_show`、`_num`），版本號加一
  - 測試：`tests/test_extract_score.py`。若 `samples/sample-03.extract.json` 的輸出改變，用 `samples/gen_sample03.py` 的流程更新，並更新 `samples/sample-03.expected.json`
  - 完成：測試通過。commit 訊息寫明哪些輸出改變
- [x] 6.7 `run.py` 的 `core.extract.sheet` 收 xlsx、xlsm
- [x] 6.8 執行全部測試

## 7. Cluster 與 Synthesize

- [x] 7.1 擬主題時每來源取樣上限 `propose_per_source`（design 8.1）
  - 檔：`plugins/cluster_topics/`，版本號加一
  - 測試：`tests/test_plugins.py` 用研究 `general-pipeline-lab/d/batches.py` 的組成（大表 3,000 筆、20 份簡報、5 張影像）與假 model
  - 完成：大表佔擬主題批次的比例不超過 25%。歸類仍處理全部事實
- [x] 7.2 重複合併到沒有相似的配對，`ctx.embed` 與字元 2-gram 兩條路
  - 測試：假 model。`ctx.embed` 有與沒有各一次。只有一批的情況
  - 完成：兩條路都收斂。只有一批時也合併
- [x] 7.3 主題太多時兩層歸類 `assign_candidates`
  - 測試：800 個主題的規模組（假 model）
  - 完成：每次歸類的提示不超過 `prompt_chars`，沒有被略過的批
- [x] 7.4 重整與三個分布指標
  - 測試：單一來源主題比例超過門檻的情況
  - 完成：有 info `topics_reorganized`。三個指標都有 info
- [x] 7.5 Synthesize 的核對依據只有引用的事實（design 8.2）
  - 檔：`plugins/synthesize_topics/__init__.py`（第 105 到 106、162 行），版本號加一
  - 測試：`tests/test_knowledge.py` 加研究 2.26 實驗二的例子（第 7 頁、主題名稱 2025 年第 4 季）
  - 完成：兩個例子不通過
- [x] 7.6 依代號排序切批、跨批 conflict 候選配對
  - 測試：種下一個跨批的 conflict
  - 完成：conflict 被送去判斷並出現在知識。配對數超過上限時有 info `conflict_pairs_truncated`
- [x] 7.7 相同的事實併成一個代號
  - 測試：兩個來源有正規化後相同的事實
  - 完成：知識只有一個代號，出處列出兩個來源
- [x] 7.8 `derived` 標記（design 7.4 第 3、4 點）
  - 檔：`kmp/types.py`（`core/unit.fact@0` 與知識的 schema 加選填 `derived`）、`plugins/densify_facts/`、`plugins/synthesize_topics/`、`plugins/compose_knowledge/`
  - 測試：`tests/test_knowledge.py` 加引用 OCR 與 figure 的事實
  - 完成：知識的 `derived` 是聯集。標題有「（含圖片判讀的數字）」。原生 chart 的事實沒有 `derived`
- [x] 7.9 `samples/pipeline/score.py` 加 design 11.1 的 Cluster 指標
  - 完成：輸出有單一來源主題比例、各來源佔擬主題批次的比例
- [x] 7.10 執行全部測試。pptx 與 pdf 的既有測試若改變，依 design 8.4 更新並寫明原因

## 8. 需要外部工具的格式

- [x] 8.1 `kmp.office`：在加固設定下呼叫 LibreOffice（design 10.3）
  - 檔：新增 `packages/kmp-sdk/src/kmp/office.py`
  - 測試：新增 `tests/test_office.py`。找不到 `soffice` 時以 `pytest.skip` 略過。另一個測試不需要 `soffice`：檢查寫出的 `registrymodifications.xcu` 有四個加固值，以及找不到工具時拒收 `converter_missing`
  - 完成：測試通過或略過，不失敗
- [x] 8.2 SVG：清除規則、resvg 轉圖、LibreOffice 退路（design 4.5、10.2）
  - 檔：`plugins/extract_image/`（`formats` 加 svg，`pyproject.toml` 宣告 `resvg_py`）
  - 測試：`tests/test_extract_image.py` 加含 script、外部 href、`data:image/svg+xml`、`@import`、`<use>` 放大、Illustrator 式 DOCTYPE 的合成 SVG。需要 resvg 的測試在不能 import 時略過
  - 完成：清除後的 SVG 沒有危險內容。文字在轉圖失敗時仍輸出
- [x] 8.3 ppt：`core.extract.pptx` 與 `core.extract.render` 先轉檔（design 4.8）
  - 測試：需要 `soffice` 的測試在找不到時略過。不需要 `soffice` 的測試：檔頭是 zip 的 ppt 直接讀，檔頭是 HTML 的 ppt 拒收 `format_mismatch`
  - 完成：測試通過或略過
- [x] 8.4 xls：`core.extract.sheet` 先轉檔，FILEPASS 拒收
  - 測試：同 8.3 的寫法
  - 完成：測試通過或略過
- [x] 8.5 EMF、WMF 圖片轉 PNG
  - 測試：同 8.3 的寫法
  - 完成：LibreOffice 不可用時略過＋`unsupported_image`
- [x] 8.6 `run.py` 的 `formats` 加 ppt、xls、svg
- [x] 8.7 `samples/gen_formats.py` 產生 design 11.2 的八組合成資料，`samples/README.md` 與 `docs/interfaces/default-pipeline.md` 更新
  - 完成：產生程式不需要 model，固定亂數種子
- [x] 8.8 執行全部測試（未安裝 LibreOffice 與 resvg 的環境也要通過）

## 9. 伺服器上的安裝、量測與驗收

這個階段需要伺服器、真實 model 或 sudo。由協調者與使用者執行。量測結果寫進 `docs/experiments/`，參數的預設值依結果更新。

- [x] 9.1 安裝 LibreOffice 與 CJK 字型（協調者與使用者，需要 sudo）
  - 完成：三台伺服器的 `soffice --version` 不低於 24.8.4。`fc-list :lang=zh` 有輸出。`tests/test_office.py` 在伺服器上執行而不是略過
  - 結果：三台都是 LibreOffice 26.2.7.3 與 Noto Sans CJK，裝在使用者的目錄，沒有用 sudo。伺服器 B 執行測試：219 passed、2 failed（一個缺 pymilvus，一個是對照組）
- [x] 9.2 確認 `resvg_py` 的安裝
  - 做法：取得符合 x86_64、glibc 2.35 與 2.39、Python 3.10 與 3.12 的 wheel，離線安裝
  - 完成：import 成功並轉出一張合成 SVG。記錄能不能設定自訂的影像解析器。裝不了時記錄原因，確認 LibreOffice 的退路可用
  - 結果：三台都用 wheel 離線安裝。SVG 指定的字型沒有安裝時，程式改用已安裝的 CJK 字型（`core.extract.image` 0.2.0）
- [x] 9.3 確認伺服器 Python 的 expat 版本（design 13）
  - 結果：expat 是 2.4.7、2.6.1、2.6.1，都低於 2.7.2。所以程式自己拒絕 DTD 有必要
- [ ] 9.4 LibreOffice 的行為：用合成的含 VBA 的 xls、含外部連結圖片的 ppt、快取值與重算結果不同的 xls、加密的 ppt，確認 macro 不執行、不連線、是否重算、逾時後沒有殘留程序
  - 部分完成：快取值會重算（3 次相同）。macro、逾時、外部連結由 `tests/test_office.py` 用 ods 與 ppt 檢查。沒有做：真的 VBA macro 的 xls、真的加密的 ppt。原因：這次沒有製作這兩種合成檔
- [x] 9.5 量測頁大小：同一份合成文字切成 400、800、1,600、3,200 估計 token，跑 Densify，量每 1,000 token 的事實數、`no_fact` 數、回覆 token 的 p95。用 gateway 的 token 數校正估計 token。依結果定 `page_target`、`page_max`
  - 結果：`docs/experiments/general-pipeline-stage9.md` 第 5.1 節。3 份文件，預設值不變。實際 token 約是估計的 1.09 倍，每次呼叫另有約 858 token 的固定提示
- [x] 9.6 量測 Cluster 的參數 `propose_per_source`、`merge_similarity`、`merge_similarity_ngram`、`assign_candidates`、`reorg_single_source_ratio`：用第 3 組與第 7 組合成資料，量 BCubed、單一來源主題比例、兩次執行的 ARI
  - 結果：`docs/experiments/general-pipeline-stage9.md` 第 5 節。`merge_similarity` 改 0.7，`merge_similarity_ngram` 改 0.1，其他不變。ARI 見第 10 節：第 3 組是 1.0，第 1 組與第 2 組不穩定。逐份加入時會變差，見第 7.1 節與 D245。`reorg_single_source_ratio` 沒有觸發，仍沒有依據
- [x] 9.7 量測 Synthesize 的 `conflict_similarity`、`conflict_pairs_max`：用第 4 組，量同批與跨批的 conflict 召回率、誤判次數
  - 結果：`docs/experiments/general-pipeline-stage9.md` 第 3.1、5.1 節。`conflict_similarity` 改 0.1，`conflict_pairs_max` 不變。單項測試跑 3 次，誤判都是 0
- [ ] 9.8 量測第二層核對（design 13）：對第 8 組的陳述（含方向相反、中文數字、比較錯誤）跑小型核對 model 與 LLM 判斷，量準確度與成本。結果決定下一個 change 是否加第二層
  - 結果：`docs/experiments/general-pipeline-stage9.md` 第 6 節。部分完成：LLM 判斷做完了，專用的小型核對 model 沒有跑。建議下一個 change 加第二層
- [x] 9.9 量測估讀值規則與〔未核對〕被拒收的事實比例（第 2 組）
  - 結果：`docs/experiments/general-pipeline-stage9.md` 第 6 節
- [x] 9.10 記錄 vLLM 的 `max_pixels`。量測長擷圖的 `tile_aspect`、`tile_height`、`tile_overlap` 與 OCR 的讀字率
  - 結果：`docs/experiments/general-pipeline-stage9.md` 第 5.1、9 節。上限 16,777,216 像素。切片的三個值不變
- [x] 9.11 量測 `long_text_chars`、`near_duplicate`、百分比等於小數與日期規則的殘餘誤放
  - 結果：`docs/experiments/general-pipeline-stage9.md` 第 5.1、6 節。`near_duplicate` 0.7 分得開。`long_text_chars` 沒有一個值分得開，不變
- [x] 9.12 用 sample-01、02、03 重跑，和 `docs/experiments/default-pipeline.md` 的 E5、E6 比較事實數、主題數、被拒收的句子數。比對 sample-02、03 圖片的新分類（`screen`、`code`）
  - 結果：`docs/experiments/general-pipeline-stage9.md` 第 8 節。`screen`、`code` 只用於單獨上傳的影像檔（design 4.4），所以樣本簡報的分類清單沒有改變，沒有比對
- [ ] 9.13 驗收：八組合成資料跑完整 pipeline，產生 design 11.1 的全部指標，寫進 `docs/experiments/`
  - 部分完成：八組都用最後版本（`core.cluster.topics` 0.5.0）跑了，第 8 組用單項測試。大型 g7 與 3,000 列的表，最後版本只跑 1 次，前一版各 3 次。結果在 `docs/experiments/general-pipeline-stage9.md`。design 11.1 的指標中，沒有做的寫在該文件第 10 節
