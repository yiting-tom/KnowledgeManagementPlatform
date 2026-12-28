# 測試策略

| | |
|---|---|
| 狀態 | 初稿（2026-12-09），整理既有的測試與紀錄，不新增規則 |
| 依據 | `tests/`、`samples/`、`out/`、`README.md`、`design-notes.html`（決策編號 Dn）、`spec/A1-contract-and-interfaces.md` 0.13-draft |
| 範圍 | 這個專案怎麼知道一個部件是對的：測試的分層、合成樣本、基準、目前的數字、新增或修改 plugin 時的檢查 |

文中的「實際系統」指以 `kmp_platform.driver:make` 連到真的 gateway、OCR 服務與 `deploy/compose.yaml` 的儲存；「假系統」指 `tests/acceptance/fake.py`。

## 1. 需求方的規定

以下是目前的範圍，照實陳述，排在最前面。

| 規定 | 出處 |
|---|---|
| 逐階段、逐部件驗證：直接檢查該階段或該 plugin 的輸出，不靠端到端問答判斷好壞 | D148 的理由欄（「依需求方 2026-12-07 的要求，逐階段檢驗而不跑端到端問答」）；`design-notes.html` 狀態段「七項 Extract 改進（2026-12-08）」（「驗證一律只跑 Extract、逐部件比對，不跑端到端問答」） |
| 目前只關注 Extract | 需求方的口頭交代。repo 內的書面依據只有上一列的「驗證一律只跑 Extract」，以及 `tests/conformance/` 的腳本全部「不經 Densify、Compose、檢索與問答」 |
| 不跑端到端問答 | 同第一列 |
| 檢索暫不做 | 需求方的口頭交代，repo 內找不到書面出處 |
| 測試資料只用 `samples/` 下的合成樣本，不使用真實資料 | D92（skeleton 只用公開或合成資料，真實資料自 pilot 起）；`samples/README.md`（「內容全為虛構，不含任何真實資料」）；各產生腳本開頭的「內容全為虛構」 |

**驗收測試第 1 題目前在假系統下不通過。** 測試 1（回答可引用到頁）在 `KMP_DRIVER=tests.acceptance.fake:make` 之下命中 5/20，低於預設門檻 0.8（`tests/acceptance/helpers.py` 的 `hit_rate()`）。假系統只做字面比對，題目是改寫過的中文提問，這是已知的結果（`README.md`「執行」一節、`tests/acceptance/test_selftest.py` 的 `FAKE_HIT_RATE`）。端到端問答不在目前的範圍內，所以這個失敗不處理。2026-12-09 在本機執行 `KMP_DRIVER=tests.acceptance.fake:make uv run pytest -q` 的結果：149 項通過、1 項失敗（就是測試 1），耗時約 50 秒。

## 2. 測試的分層

| 層 | 位置 | 檢查什麼 | 怎麼執行 | 連到真的 model 或 OCR |
|---|---|---|---|---|
| 單元測試 | `tests/test_*.py` | SDK 的宣告、框架的規則、各 plugin 的邏輯、依賴規則 | `uv run pytest tests/test_*.py`（或連同驗收測試一起跑，見 2.3） | 否。model 與 OCR 一律以假的回覆代替 |
| 契約符合性與逐部件評分 | `tests/conformance/` | Extract 的輸出是否符合共用契約；各部件對答案的正確數 | `uv run python -m tests.conformance.<腳本>` | 是（`extract.py` 本身只是函式庫，`test_conformance.py` 以假的 model 呼叫它） |
| 驗收測試 | `tests/acceptance/` | 平台的九個端到端性質（design-notes 10.2） | `KMP_DRIVER=<module>:<factory> uv run pytest tests/acceptance [-m m1]` | 對實際系統是；對假系統否 |

### 2.1 單元測試

不設定任何環境變數即可執行。需要儲存的測試在 `deploy/compose.yaml` 沒有啟動時略過（`tests/test_platform.py` 第 42 行、`tests/test_parallel.py` 第 29 行）；需要 LibreOffice 的測試在找不到 `soffice` 時略過（`tests/test_conformance.py` 第 20 行、`tests/test_plugins.py` 第 542 行）。

| 檔案 | 檢查什麼 | 需要 |
|---|---|---|
| `test_sdk.py` | SDK 的欄位與列舉和 A1 一致；`Draft` 不含框架填寫的欄位；共用 type 的 schema 接受範例、拒絕 payload 裡的位置；`kmp.tables` 的底色與表頭規則 | — |
| `test_dependency_rules.py` | `README.md`「依賴規則」的 import 限制（plugin、agent、驗收測試不得 import `kmp_platform` 等） | — |
| `test_platform.py` | id 與指紋、gateway 的核准清單與快取、`pending` 隨上游變化、project 之間不共用儲存、grant 與 agent 邊界、同階段串接與 `before`、選用 plugin 失敗不擋下游、profile、試跑、混合檢索、框架驗證共用 type 與計算 locators、`retained` 帶到 envelope、gateway 重試 | 儲存（未啟動時略過） |
| `test_parallel.py` | `run_units` 與逐一執行的輸出逐筆相同、失敗隔離、`ctx.map` 保序、對外呼叫數上限（D151） | 儲存 |
| `test_plugins.py` | 各 Extract plugin 與 Densify 的邏輯：以假的 `ctx` 執行，不需要儲存 | `test_render_one_image_per_page` 需要 LibreOffice |
| `test_conformance.py` | 以內建 plugin 處理陷阱樣本 `sample-03`（model 與 OCR 以假的代替），通過 `tests/conformance/extract.py` 的合格檢查；合格檢查本身抓得到植入的缺陷；插入一頁不改變其他內容的指紋（D135） | 部分需要 LibreOffice |
| `test_extract_pdf.py` | `core.extract.pdf` 以假的 `/document` 回覆；依 `formats` 分派；`ctx.ocr.document` 經 gateway（D153） | 部分需要儲存 |
| `test_extract_score.py` | 答案檔與樣本、產生器沒有脫節；評分規則算得出正確、不符、多出（D148） | — |
| `test_figure_numbers.py` | 圖片描述的數值核對（D150） | — |
| `test_page_on_demand.py` | 整頁解讀何時該呼叫 model（D152） | — |
| `test_table_region.py` | OCR 服務 `/table` 的範圍裁切，只測 `deploy/ocr/server.py` 的 `trim`（D149） | — |
| `test_template_content.py` | 範本內容只記一次、範本圖片不塗各頁的遮蓋（D154） | — |
| `test_formats.py` | 四種部件型別在一個位置上的寫入、固定查法、刪除 | 儲存 |
| `test_rag.py` | MCP `search` 的三種 mode（`keyword`、`vector`、`hybrid`）、不給 mode 時的選擇、embedding 不能用時改用關鍵字（D264），用假向量 | 儲存 |
| `test_graphrag.py` | `core.compose.graphrag`，以及樣本經 pipeline 發佈 GraphRAG、OKF、AAS 三份成品後經 MCP 查 | 後半需要儲存 |
| `test_okf_aas.py` | `core.compose.okf` 與 `core.compose.aas` | — |
| `test_okf_any.py`、`test_okf_any_gen.py` | 通用 OKF Compose 與 `kmp.okf`。`_gen` 隨機產生合法的成品，檢查四個保證（D187） | — |
| `test_rag_any.py`、`test_rag_any_gen.py` | 統一 Hybrid Search RAG Compose 與 `kmp.chunking`。`_gen` 檢查四個保證（D209） | — |
| `test_rag_any_search.py` | 段落寫進檢索索引後，已知答案在三種 mode 的名次（D209） | 儲存 |
| `test_services.py` | 服務範本、註冊與呼叫，以及服務加 Dagster、三個儲存、MCP 的端到端 | 部分需要儲存 |
| `test_knowledge.py` | 預設 pipeline 的後半段：Cluster、Synthesize、知識 Compose、通用 OKF Compose（D197–D204），用假的 model | — |
| `test_dictionary.py` | ontology 字典：`core.compose.dictionary` 的檢查與輸出、`kmp.dictionary` 的展開 | — |
| `test_extract_text.py` | `core.extract.text`：txt 與 md 的切頁、locator、表格與圖片（D221、D222） | 部分需要儲存 |
| `test_extract_image.py` | `core.extract.image`：影像與 SVG（D226、D229） | 部分需要 `resvg_py` 或 LibreOffice |
| `test_extract_sheet.py` | `core.extract.sheet` 與清單或報表的判斷 `kmp.sheets.judge`（D224、D225、D230） | 部分需要 LibreOffice |
| `test_compose_sheets.py` | `core.compose.sheets`：資料清單的列寫進 rdb 部件，每張清單一張表卡（D224） | 後半需要儲存 |
| `test_office.py` | `kmp.office`：加固設定下呼叫 LibreOffice（D230） | 部分需要 LibreOffice |
| `test_safety.py` | `kmp.safety`：開檔前檢查不可信的輸入（D223） | — |
| `test_encoding.py` | `kmp.safety.decode_text` 的編碼偵測 | — |
| `test_numcheck.py` | 數字核對 `kmp.reading.unsupported`（D227） | — |
| `test_numfmt.py` | Excel 的顯示寫法 `kmp.tables.show` 與 rdb 欄型別的正規化 | — |
| `test_run_pipeline.py` | `samples/pipeline/run.py` 的 build：擋下不支援的副檔名與重複的檔、處理報告（D220、D231） | 部分需要儲存 |
| `test_gen_formats.py` | `samples/gen_formats.py` 重跑得到相同的檔，已知答案經 plugin 核對 | — |

2026-12-09 的本機執行沒有任何略過（本機有儲存與 LibreOffice）。表中 `test_formats.py` 以下各列是之後加的，「需要」一欄依各檔的略過條件與開頭說明。

### 2.2 契約符合性與逐部件評分（`tests/conformance/`）

`extract.py` 是與格式無關的合格檢查，提供兩個函式（`tests/conformance/extract.py` 開頭）：

- `violations(records, read_blob)`：每筆有 `lineage.locators`，每個容器有 `container` record；共用 type 的 payload 符合 `kmp.types` 的 schema（含 payload 不得有位置）；`origin: native` 的 support 指向來源版本，`ocr`、`model` 有 gateway 回報的 model；同一位置沒有內容完全相同的兩筆；表格的儲存格不超出列欄、不重疊；影像可解碼且長寬比與頁面上的範圍框相符（差 10% 以內）；`structure` 的成員存在、`mark` 的 `target_text` 是成員原文的一段；`ocr`、`figure`、`figure_type` 的 `target` 存在；下游沒有收到階段內部 type。
- `unmet(expected, records)`：陷阱樣本 `expected.json` 裡的 `marks` 與 `tables` 哪些沒有達成。

其餘腳本以實際系統執行，大多只跑 Extract，直接讀資料管理端的儲存，「僅供開發時驗證」（各腳本開頭）。需要 `KMP_GATEWAY_URL`、`KMP_GATEWAY_KEY`（`driver.make()` 啟動時檢查）、`KMP_OCR_URL` 與 `deploy/compose.yaml` 的儲存。

| 腳本 | 檢查什麼 | 結果寫到 | 結束碼 |
|---|---|---|---|
| `extract_score` | 三份 pptx 樣本只跑 Extract，逐類別比對答案集：正確數／應有數、多出數與逐筆不符（D148） | `out/extract-score-<label>.json`、`out/extract-records-<label>.json` | 一律 0 |
| `run_sample03` | 處理陷阱樣本（`run_pipeline`，含 Densify），執行 `violations`、`unmet`、陷阱清單與預期的檢查結果 | 只印出 | 有問題為 1 |
| `table_images` | `sample-02`、`sample-03` 的貼圖表格逐格比對；`old` 模式改用改動前的 VLM 轉表格（D143） | `out/table-images-<mode>.json` | 有問題為 1 |
| `table_shots` | `samples/table-shots/` 直接送 OCR 服務 `/table`，不經平台（D149） | `out/table-shots.json` | 有不符為 1 |
| `figure_numbers` | 圖片描述裡的數值與代碼有沒有圖上的依據；被標示的清單由人判斷真錯或誤擋（D150） | `out/figure-numbers-<標籤>.json` | 一律 0 |
| `highlights` | 標示裁決逐筆對產生器裡的已知答案（D145） | `out/highlights.json` | 有漏、多出或意義錯為 1 |
| `page_on_demand` | 同一 project 先「每頁解讀」再「需要時解讀」，有新資訊的頁不得被跳過、沒跳過的頁輸出相同（D152） | `out/page-on-demand.json` | 有問題為 1 |
| `extract_timing` | 依序與平行執行的耗時，以及同一 project 以快取重跑時輸出逐筆相同（D151） | `out/extract-timing.json` | 有問題為 1 |
| `template_content` | 只跑頁面轉圖與 `core.extract.pptx`：`sample-04` 的範本內容逐筆對答案；給了改動前的 plugin 目錄時，展開後應與改動前相同（D154） | 只印出 | 有問題為 1 |
| `pdf` | `sample-pdf-01` 文字版與掃描版：文字、角色、閱讀順序、頁首頁尾、圖片、表格逐格、底色、陷阱與合格檢查（D153） | `out/pdf-conformance.json` | 有問題為 1 |

### 2.3 驗收測試（`tests/acceptance/`）

九個測試只經由 `tests/acceptance/driver.py` 的 `Driver` 操作受測系統，以 `KMP_DRIVER=<module>:<factory>` 指定（`tests/acceptance/conftest.py`）。未設定時九個測試以「未設定 KMP_DRIVER」失敗。

| 標記 | 測試 | 目前的狀態（實際系統） |
|---|---|---|
| `m1` | 1 回答可引用到頁 | 已實作；端到端問答不在目前範圍 |
| `m2` | 2 無 grant 取不到、3 儲存不混放、7 model 呼叫全經 gateway、8 agent 邊界 | `kmp_platform/driver.py` 的對應方法丟出 `NotImplementedError("屬於 M2…")` |
| `m3` | 4 撤回立即生效、5 審核不被重跑覆蓋、6 版本鎖定、9 換 plugin 不改框架 | 同上，屬於 M3 |

- 結構條件一律要求 100%，只有測試 1 的命中率是門檻（`KMP_HIT_RATE`，預設 0.8）。引用超過三頁不算命中（`test_acceptance.py` 第 42 行）。`sample-03` 的 14 題與題目的 `accept` 只記錄，不影響通過與否（第 54、43 行）。
- 假系統 `tests/acceptance/fake.py` **只用來驗證測試框架本身**，不是參考實作。`test_selftest.py` 確認它在門檻 0.2 下通過全部九個測試、植入第 n 種缺陷時第 n 個測試失敗，並確認計分題是改寫過的（字面比對不得全數命中）。
- 逐題結果寫成 JSON（`KMP_RESULTS` 或暫存目錄）。`python -m tests.acceptance.repeat N <標籤>` 重複執行並彙整到 `out/test1-<標籤>-<n>.json`，用來判斷差異是否超過約 ±1 題的波動（見下方「命中率、逐題結果與重複執行」）。

#### 命中率、逐題結果與重複執行

以下兩段在 2026-12-10 從根目錄 `README.md`「執行」逐字搬來。

測試 1 的命中率門檻預設 0.8，可用 `KMP_HIT_RATE` 調整；其餘條件一律要求 100%。計分的 20 題是改寫過的（中文提問，文件多為英文術語），只做字面比對的假系統實測命中 5/20，所以對它要把門檻調低。

測試 1 另外輸出逐題結果（變更 `densify-atomic-facts`）：每題檢索取回的頁、引用的頁、是否命中，寫成 JSON（路徑印在輸出裡，或以 `KMP_RESULTS` 指定），可以分辨「檢索沒取回」與「取回了但引用別頁」。以陷阱樣本 `sample-03` 出的 14 題（`tests/acceptance/data/questions-sample-03.json`）與題目的 `accept`（其他也算正確的頁）只記錄，不影響通過與否。20 題的波動約 ±1 題，比較改動前後要重複執行：

```bash
KMP_DRIVER=kmp_platform.driver:make uv run python -m tests.acceptance.repeat 3 after   # 執行 3 次，列出每題命中次數與沒中的原因
uv run python -m tests.acceptance.repeat 0 before                                      # 只彙整既有的結果（out/test1-<標籤>-<n>.json）
```

#### 為真實系統寫 driver

以下在 2026-12-10 從根目錄 `README.md` 逐字搬來。

1. 在 `kmp_platform` 內寫一個類別，實作 `tests/acceptance/driver.py` 的 `Driver`（24 個方法）。回傳值的形狀寫在該檔開頭。
2. 提供一個不帶參數的 factory，以 `KMP_DRIVER=<module>:<factory>` 指定。
3. Driver 只能使用平台對外的介面與唯讀的觀測端點，不得直接寫入儲存；`deploy_agent` 與 `install_plugin` 對待測試框架自有的 agent 與 plugin（`tests/acceptance/agents`、`plugins`），須與對待其他團隊的相同。
4. 方法可隨里程碑補齊：尚未實作的方法只會讓用到它的測試失敗。

`tests/acceptance/fake.py` 是記憶體內的假系統，**只用來驗證測試框架，不是參考實作**。`test_selftest.py` 確認它通過全部九個測試，且植入第 n 種缺陷時第 n 個測試失敗。它無法真的阻擋網路連線，所以「直接連儲存、model、外部網路失敗」這一項沒有反例的檢驗。

## 3. 合成樣本

全部在 `samples/`，由同目錄的產生腳本產生，內容虛構。

| 樣本 | 涵蓋的情況 | 答案檔 | 產生腳本 |
|---|---|---|---|
| `sample-01.pptx` | 9 頁，一頁一種元素，簡單的對照組；與 `sample-02` 講同一件事、有相同的數字（測試 3 用） | `sample-01.expected.json`（20 筆事實）、`sample-01.extract.json`（逐項答案） | `gen_sample.py` |
| `sample-02.pptx` | 10 頁，貼近真實文件：一頁多種元素、15 種來源的貼圖、中英夾雜與縮寫、圖形群組、半透明區塊、上色表格、合成的 SEM／TEM／空拍影像 | `sample-02.expected.json`（56 筆事實，`kind`、`carrier`）、`sample-02.extract.json`；貼圖表格的答案在 `tests/conformance/table_images.py` 的 `TRUTH`；測試 1 的題目 `tests/acceptance/data/questions.json`（30 題，計分 20 題） | `gen_sample02.py` |
| `sample-02-v2.pptx` | `sample-02` 的取代版，只改第 1、10 頁的文字與表格，第 2–9 頁逐位元組不動 | `sample-02-v2.expected.json` | `gen_variants.py`（須先產生 `sample-02`） |
| `sample-03.pptx` | 12 頁的 pptx 陷阱樣本（31 個陷阱）：畫布外、隱藏、裁切、旋轉、遮蓋、母片、背景、圖片填滿、EMF、備忘稿、合併儲存格、散佈圖、SmartArt；疊上去的標記與方格勾選；嵌入的活頁簿、表格截圖、套用樣式的表格、大表格；標示與圖例 | `sample-03.expected.json`（陷阱、標記、表格、標示）、`sample-03.extract.json`；題目 `tests/acceptance/data/questions-sample-03.json`（14 題，只記錄） | `gen_sample03.py` |
| `sample-04.pptx` | 6 頁，母片與版面配置上每頁重複的內容：標誌、機密標示、文件編號、背景圖、裝飾色帶與圖片、頁尾／日期／頁碼版位、投影片自己的背景、白色矩形蓋住母片標誌、隱藏背景圖形（D154） | `sample-04.expected.json`（12 筆範本內容） | `gen_sample04.py` |
| `sample-pdf-01.pdf`、`sample-pdf-01-scan.pdf` | 5 頁 PDF：標題與內文、白色字與被圖片蓋住的字、兩層清單、註腳、雙欄、圖片與圖說、合併儲存格的表格、跨頁且無框線的表格、頁首頁尾、中英混排；掃描版沒有文字層（D153） | `sample-pdf-01.expected.json` | `gen_pdf01.py`（需要 LibreOffice） |
| `formats/g1-*` 到 `formats/g8-*` | general pipeline 的八組合成資料：number format、chart、跨四種格式的主題、conflict、版本、失敗的輸入、數字核對。第 7 組（800 個主題）與第 3 組的大表只在 `--large` 時產生，不放進 repo | 各組的 `expected.json` | `gen_formats.py` |
| `table-shots/*.png` | 13 張表格截圖，表格周圍有導覽列、工具列、篩選列、標題、註腳、側欄、第二張表、深色主題、KPI 卡片、兩層表頭（D149） | 同名 `.json`（範圍與逐格內容） | `gen_table_shots.py` |

答案檔的寫法（D148）：原生內容由 python-pptx 讀出初稿後對照產生腳本逐項校對，`tests/test_extract_score.py` 核對答案檔仍與 pptx、產生腳本相符；model 產生的內容（圖片描述、整頁關係）不寫全文答案，只核對必須出現的數字與代號、必須存在的關係。

### 樣本沒有涵蓋的情況

只列從 repo 看得出來的：

- 真實影像：SEM、TEM、空拍影像是程式合成的，測不到 VLM 對真實影像的理解（`samples/README.md`）。
- 格式：沒有 docx 樣本。docx 不在預設 pipeline 收的 16 種格式內（D220），`formats/g6-failures/` 只用它測拒收。design-notes 1.1 列出的知識載體包含 docx。xlsx、csv、txt、md 與影像的樣本在 `samples/formats/`。
- 改版：`sample-02-v2` 的頁首仍是 `W45`，「每頁都有一點小變動」的改版沒有涵蓋（`samples/README.md`）。
- PowerPoint 的轉圖：只以 LibreOffice 轉圖驗證；`sample-03` 沒有以 PowerPoint 開啟確認；標記位置依字寬算出，換字型或以 PowerPoint 開啟可能偏移（`samples/README.md`）。
- SmartArt 只有外殼沒有內容；EMF 是手寫的最小檔案；另外畫的方格只有「方格在左、選項在右」一種排法（`samples/README.md`）。
- PDF：跨頁表格合併、由編號推標題層級、PDF 註解不在這一版的範圍；PDF 給不出文字顏色、粗體、上下標、標題層級、替代文字與圖表原始資料（D153）。
- 純文字類的文件：合成樣本以圖片密集的頁為主，純文字類文件上整頁解讀被跳過的比例未量測（D152）。
- 下游階段：Densify、Compose 沒有逐項答案集；`extract_score` 只評 Extract。原子事實 plugin 在 D142 記為「尚未在實際系統上驗證」。
- 實際文件一頁的內容量：design-notes 狀態段把它列為待需求方決定的事項（densify-atomic-facts 一段）。

## 4. 基準

| 基準檔 | 記了什麼 | 產生方式 |
|---|---|---|
| `out/extract-score-baseline.json` | `label`、每份樣本的 project 名稱、耗時、失敗的 plugin、error、檢查結果的計數，以及各類別的 `correct`、`expected`、`extra`（`extra` 為 `null` 表示答案不完整、不計多出）、逐筆的 `misses` 與 `extras`；最後是三份樣本的 `totals` | `uv run python -m tests.conformance.extract_score baseline`（`openspec/changes/archive/2026-12-10-extract-answer-set/tasks.md` 3.1） |
| `out/extract-records-baseline.json` | 同一次執行的 Extract 原始輸出（每份樣本的 records、checks） | 同上，供 `--rescore` 不重跑而重新比對 |
| `out/test1-before-<n>.json` | 測試 1 在改動前的逐題結果（densify-atomic-facts 的基準） | `python -m tests.acceptance.repeat 3 before` |
| `out/*-before.json`、`*-old.json` | 各項改動前的量測：`figure-numbers-before`、`page-on-demand-before`、`table-images-old` | 各腳本以改動前的 plugin 或模式執行 |

**怎麼比對。** `extract_score <label> --rescore --against baseline` 不重跑，重新評分 `out/extract-records-<label>.json`，並在每個類別的合計後面附上基準的「正確／應有，多出」（`extract_score.py` 第 311–313 行）。比對只在合計的層次、只印出，不判定通過與否，結束碼一律為 0。逐筆的差異要自己對照兩份 `misses`、`extras`。

**何時可以更新基準。** 目前沒有明文規則。相關的只有：測試 1 的門檻「不調整，退步時先回報原因」（`openspec/changes/densify-atomic-facts/tasks.md` 5.2），以及 D139 第 3 點「改計分等同調整門檻，不由設計者決定」。

**基準不在版本控制內。** `.gitignore` 排除了 `out/`，所以 `out/extract-score-baseline.json` 等基準檔只存在產生它的機器上。檔案內沒有量測日期欄位（`highlights.json` 的 `started` 除外），下文的日期取自 design-notes 或檔案的修改時間。

## 5. 目前的已知數字

只摘錄已記錄的數字。端到端問答不在目前範圍，放在最後，只供參考。

### Extract 逐項（D148）

出處：D148（2026-12-08）、`out/extract-score-baseline.json`（檔案修改時間 2026-12-08 00:24）。三份 pptx 合成樣本，實際系統只跑 Extract。

| 類別 | 正確／應有 | 多出 |
|---|---|---|
| 文字 | 249/249 | 0 |
| 作者保留的內容 | 14/14 | — |
| 原生表格 | 573/573 | 0 |
| 表格底色 | 34/34 | 11 |
| 圖表 | 31/31 | 0 |
| 圖片位置 | 34/34 | 0 |
| 圖片類型 | 22/22 | — |
| OCR | 151/156 | — |
| 標記 | 33/37 | 21 |
| 版面關係 | 23/23 | 0 |
| 整頁關係 | 7/10 | — |
| 圖片描述的數字與代號 | 174/179 | — |
| 貼圖表格 | 121/122 | 0 |
| 陷阱 | 55/55 | — |

D148 記載標記的誤判（標題下的橫線、圖解裡的圖形）是量到最大的問題，尚無對應的變更。`out/extract-score-fignum.json`（2026-12-08 07:36）是另一次執行，合計與基準相同，除了作者保留的內容 11/11、標記多出 20。

### 其他部件

| 部件 | 數字 | 出處與日期 |
|---|---|---|
| 貼圖表格（`core.extract.table_image`） | 4 張表 120/122 格、底色 4/4 張相符；改動前的 VLM 為 122/122 格、底色 2/4 張 | D143（2026-12-07，當時 121/122）、D149（2026-12-08，裁切後 120/122）；`out/table-images-new.json`（2026-12-09 08:15）、`table-images-old.json`（2026-12-07 23:34） |
| 表格範圍裁切（OCR 服務 `/table`） | 13 張合成截圖正確格數 282/335 → 330/335；多出的列 7 → 0、欄 2 → 0、表 1 → 0 | D149（2026-12-08）；`out/table-shots.json`（2026-12-08 08:05） |
| 圖片描述的數值（`core.extract.figure`） | 29 張圖，有依據的比例 319/380（83.9%）→ 363/366（99.2%）；被標示 61 → 3（真錯誤 1、誤擋 2） | D150（2026-12-08）；`out/figure-numbers-before.json`、`-after.json`、`-final.json`（2026-12-08 07:31–07:43） |
| 標示裁決（`core.extract.highlight`） | 6 筆有答案的標示：正確 5、漏 1、多出 0；全部 44 組中 unknown 22／24（兩次） | D145（2026-12-08）；`out/highlights.json`（`started` 2026-12-08 00:09:12） |
| 整頁解讀只在需要時呼叫（`core.extract.page`） | 31 頁跳過 5 頁，有新資訊卻被跳過 0，沒跳過的 26 頁輸出逐筆相同；省 12.1／153.9 秒（8%） | D152（2026-12-08）；`out/page-on-demand.json`（2026-12-08 07:37） |
| 範本內容只記一次（`core.extract.pptx`） | `sample-03` 105 → 85 筆；`sample-04` 53 → 32 筆，與答案 12/12 相符；展開回每頁後四份樣本與改動前相同 | D154（2026-12-08）；沒有 `out/` 檔 |
| 平行處理 | `sample-02` 依序 231.6、240.9 秒，平行度 4 為 226.3、226.4 秒（約省 4%）；以快取重跑的輸出逐筆相同 | D151（2026-12-08）。`out/extract-timing.json`（2026-12-08 08:09）的內容與這組數字對不上，見第 7 節 |
| PDF（`core.extract.pdf`） | 文字版段落完全相同 23/25、角色 24/25、倒置 0、表 1 文字 20/20（合併格 18/20）、表 2 196/196；掃描版 20/25、23/25、倒置 1、表 1 20/20、表 2 194/196；陷阱沒有洩漏；Extract 耗時 141 秒 | D153（正式服務上的重跑為 2026-12-09）；`out/pdf-conformance.json`（2026-12-09 08:17） |

### 端到端問答（不在目前範圍，只供參考）

| 情況 | 測試 1 命中率 | 出處與日期 |
|---|---|---|
| 假系統 | 5/20 | 2026-12-09 本機執行；本文 2.3 |
| 實際系統，densify-atomic-facts 改動前 | 17/20、19/20、17/20 | design-notes 狀態段（densify-atomic-facts）；`out/test1-before-1..3.json`（2026-12-07 08:06–08:19） |
| 實際系統，之後的三次 | 16/20、16/20、16/20 | 只有 `out/test1-after-1..3.json`（2026-12-07 22:45–23:07），design-notes 沒有記錄，見第 7 節 |

以 `aird-35b-200k` 實測的數字（2026-12-10 從根目錄 `README.md`「執行平台」逐字搬來）：

- 以 `aird-35b-200k` 實測（Extract 拆成七個部件、檢索為 BM25 加向量）：測試 1 的命中率兩次都是 17/20（門檻 0.8），圖片承載的 10 題都是 10/10。只用 BM25 時三次為 14、16、15／20，未穩定通過。10 頁、19 張圖片的樣本約需 4 分鐘：視覺 model 59 次、OCR 29 次。分析見 `openspec/changes/archive/2026-12-06-extract-components/design.md` 的「實測結果」。

## 6. 新增或修改一個 plugin 時要加的檢查

以下歸納自現有的做法，每項附範例。

1. **單元測試，以假的 `ctx` 執行**，放在 `tests/test_plugins.py`。不呼叫 model、OCR，不需要儲存。核對不通過時的處理要有測試：現有的 plugin 都是重問一次，仍不通過就不產出並留下 warning，不靜默丟棄。範例：`test_marks_verifies_the_text_and_never_drops_silently`、`test_highlight_verifies_evidence_and_meaning`、`test_table_image_no_table_and_not_a_table`。
2. **輸出用共用 type 時**，payload 由框架以 `kmp.types` 的 schema 驗證，不符的不提交（error `payload_schema`）。新增欄位時在 `tests/test_sdk.py` 加 schema 的正反例（範例：`test_emphasis_schema_requires_basis_and_evidence` 在 `test_plugins.py`，`test_shared_type_schemas_accept_examples_and_reject_positions` 在 `test_sdk.py`）。
3. **新格式的解析 plugin**：輸出要通過 `tests/conformance/extract.py` 的 `violations`，並附自己的陷阱樣本與 `expected.json`（`README.md`「原子事實」一節末、`extract.py` 開頭）。範例：pptx 是 `sample-03` 加 `tests/test_conformance.py` 與 `run_sample03`；PDF 是 `sample-pdf-01` 加 `tests/test_extract_pdf.py`（假的 `/document`）與 `tests/conformance/pdf.py`。
4. **排序與相依**：同階段互讀對方輸出的 type 時要寫 `before`，否則安裝時以循環被拒絕。範例：`tests/test_platform.py` 的 `test_builtin_highlight_runs_between_marks_and_figure_page`、`test_before_orders_plugins_that_read_each_other`。
5. **設定**：`defaults.yaml` 在安裝時要通過 `config_schema` 與提示詞變數的檢查（`pipeline.install_plugin`）。可調整與不可調整的項目有測試：`test_profile_rejects_what_must_not_change`、`test_figure_type_classifier_settings`。
6. **依賴規則**：plugin 只依賴 `kmp-sdk`，`tests/test_dependency_rules.py` 會自動掃描 `plugins/` 下的新目錄。
7. **實際系統上改動前後的比對**：在 `tests/conformance/` 寫一個只跑 Extract 的腳本，結果寫到 `out/<名稱>.json`，先保留改動前的一份（`-before`、`old`）。範例：`table_images`（`old`／新）、`figure_numbers`（before／after／final）、`page_on_demand`（`-before`）、`template_content`（給改動前的 plugin 目錄）。另以 `extract_score <label> --rescore --against baseline` 對照整體的逐項分數。
8. **換 model、OCR 引擎或其版本**：引擎名稱帶版本，換版時 manifest 的 `models` 與 `defaults.yaml` 一起改，gateway 的快取因此自然失效（`README.md`「OCR 服務」；D149 的 `-trim1`）。
9. **新樣本或改樣本**：以產生腳本產生，答案檔與樣本由 `tests/test_extract_score.py` 的 `test_answers_match_sample` 核對。
10. **記錄結果**：量測的數字、日期與待決定的事項寫進 design-notes 對應的決策（D143–D154 都是這個寫法）。

## 7. 發現的不一致

以程式為準撰寫上文；下列是文件之間、文件與程式之間對不上的地方。

1. `README.md` 的目錄結構寫 `tests/conformance/` 為「尚未建立」；實際已有 11 個檔案。（2026-12-09 已照程式修正）
2. `samples/README.md` 寫 `sample-03` 是 11 頁；檔案實際 12 張投影片（`sample-03.expected.json` 的 `slides` 也是 12）。同一份 README 的檔案表沒有列出 `sample-04`、`sample-pdf-01`、`table-shots/`、`*.extract.json` 與 `gen_sample04.py`、`gen_pdf01.py`、`gen_table_shots.py`。（2026-12-09 已照程式修正）
3. `README.md` 寫以 `sample-03` 出的題目有 12 題；`tests/acceptance/data/questions-sample-03.json` 實際 14 題（假系統的輸出也是 13/14）。（2026-12-09 已照程式修正）
4. `samples/sample-03.extract.json` 的說明與欄位是「母片上的文字每頁一筆，`template: true`」；D154 之後 `core.extract.pptx` 的 `template` 是 `master`、`layout`、`placeholder` 之一，一份文件只有一筆、support 列出每一頁。評分以逐頁展開比對（`extract_score.py` 第 74–75 行），所以分數不受影響，但答案檔的描述已過時。
5. `out/test1-after-1..3.json`（2026-12-07 22:45–23:07，三次都是 16/20）存在；但 `openspec/changes/densify-atomic-facts/tasks.md` 5.2 仍標為未執行，design-notes 狀態段寫「尚未完成：改動後的 3 次實跑」。
6. `out/extract-timing.json` 與 D151 的數字對不上：檔案裡平行度 4 的那次耗時 70.3 秒、只有 7 個 plugin 的處理單位、`replay` 為「不同」；平行度 1 的那次 266.0 秒、`replay` 為「逐筆相同」。D151 記的是 231.6／240.9 秒與 226.3／226.4 秒、輸出逐筆相同。無法判斷這個檔案是哪一次量測。
7. `README.md`「OCR 服務」一節寫表格引擎為 `docling-tableformer-2.155.0`；manifest 與 `defaults.yaml` 是 `docling-tableformer-2.155.0-trim1`（D149）。（2026-12-09 已照程式修正）
