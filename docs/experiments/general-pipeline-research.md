# 研究紀錄：general pipeline 的格式、切頁、上限、分群與綜合

| | |
|---|---|
| 日期 | 研究 2026-12-23。整理成本頁 2026-12-23 |
| 性質 | 文獻、產品文件、原始碼的研究，加上不需要 model 的本機實驗。不是平台上的量測 |
| 狀態 | 協調者依本頁的建議做了決定。使用者授權協調者決定。決定與理由寫在提案的 design |
| 對照的提案 | `openspec/changes/general-pipeline-formats/`（proposal、design、tasks、specs） |
| 實驗腳本 | [`general-pipeline-lab/`](general-pipeline-lab/)，第 1 節 |

## 0. 名詞與標記

名詞：

- pipeline：把文件逐段處理成 artifact 的流程。artifact 是取用方讀的成品。
- plugin：pipeline 裡做一件事的程式。
- stage：pipeline 的階段。共六個：Acquire（收檔）、Extract（擷取）、Densify（整理成單元）、Cluster（分群）、Synthesize（綜合）、Compose（組成 part）。
- part：artifact 的組成部分。meta type 是 part 的型別，有 retrieval、rdb、graph、files 四種。
- 事實：`core/unit.fact@0`，一句只講一件事的陳述，帶來源與頁。
- 主題：Cluster 輸出的一群事實。
- check：plugin 回報的一筆 info、warning 或 error。
- 拒收：plugin 對整份文件丟出例外。處理單位記為 failed。
- 清單：一列一筆紀錄、有表頭的表。報表：其他的表。
- 表說明：程式為一張清單產生的一筆說明事實。表卡：表說明加樣本列與查詢範例的一頁 Markdown。
- LLM：大型語言模型。VLM：讀影像的語言模型。OCR：從影像讀出文字。
- embedding：把文字轉成向量。chunk：檢索時取回的一段文字。
- MCP：Agent 連接平台的標準介面。Agent 是向平台查資料的 AI 程式。
- sheet、cell、workbook、formula、chart：Excel 的工作表、儲存格、活頁簿、公式、圖表。

查證程度的標記。每個說法後面標一個：

- 〔讀了原文〕：研究者讀了該網頁、PDF 或原始碼。
- 〔子代理讀了原文〕：研究子代理讀了原文。報告的研究者沒有逐字核對。
- 〔只讀摘要〕：研究者只讀了摘要或二手資料。引用前要再查證。
- 〔做了實驗〕：研究者用合成資料做了實驗。條件寫在同一處。
- 〔讀了 repo 程式〕：研究者讀了本 repo 的程式。
- 〔推論〕：研究者自己的判斷，不是來源的說法。

四份研究報告的代號：報告 A（表格與資料清單）、報告 B（純文字、切頁、上限、編碼）、報告 C（影像、SVG、轉檔、加密）、報告 D（Cluster、Synthesize、去重、回報、驗收）。報告本身不在 repo 內。本頁保留報告的依據與標記。

## 1. 實驗腳本與重跑結果

腳本都在 `general-pipeline-lab/`。資料全部由腳本合成。腳本不呼叫 model。

2026-12-23 協調者在開發機上重跑了不需要 model 的腳本。環境是 repo 的 `.venv`（Python 3.12、Pillow 13.0.0、openpyxl 3.1.5、markdown-it-py 4.3.0、pypdfium2 5.15.2、lxml 6.2.1）。執行方式：把腳本複製到暫存目錄，從那裡執行，輸出寫在暫存目錄。

| 腳本 | 內容 | 條件 | 重跑結果 |
|---|---|---|---|
| `a/e1_make_formats.py` | 產生 41 個（值、number format）的 xlsx，1900 與 1904 兩個日期系統 | 合成。研究者 A 選的格式 | 執行成功。LibreOffice 轉 CSV 的步驟沒有重跑，參照用 `a/lo/*.csv` |
| `a/e2_compare_formatters.py` | 比較最小函式、ssf、q2numfmt 的格式化結果 | 要另外安裝 ssf、babel 2.12.1、q2numfmt | 沒有重跑。repo 的環境沒有這些套件，本次不安裝軟體 |
| `a/e3_layout_rule.py` | 提案的清單規則套在 12 張合成表，`csv.Sniffer.has_header` 套在 6 個合成 csv | 表是研究者 A 設計的陷阱 | 相同。誤判 6/12。有表頭的 4 個 csv 中 3 個判成沒有表頭 |
| `a/e4_pptx_show.py` | pptx plugin 的 `_show` 套在 E1 的格式 | 參照是 LibreOffice 依顯示存的 CSV | 相同。相符 9/38 |
| `a/e5_size.py` | openpyxl 一般模式讀大 sheet 的時間與記憶體 | 10 欄合成資料 | 只重跑 2 萬列。相同：1.2 MB、1.6 秒、144 MB |
| `b/enc_exp.py`、`b/pivot.py` | 213 個合成例的編碼判斷 | 6 種語言 × 12 種編碼 × 4 種長度，研究者 B 選的字 | 相同。提案的串接 116 正確、83 拒收、14 亂碼。charset-normalizer 3.5.3 209 正確、4 亂碼 |
| `b/final_cascade.py` | 建議的完整串接 | 同上 | 相同。124 正確、88 拒收、1 亂碼 |
| `b/cp950_fp.py` | cp950 誤收其他編碼的比例 | 每格 2,000 個隨機字串 | 相同。例：10 字的 GBK 74.9%，加 `looks_gb` 後 0.0% |
| `b/misc_enc.py` | cp1252、Big5 對 UTF-8、UTF-16 的 NUL 樣式 | 合成 | 相同 |
| `b/page_exp.py` | 三種合成 md 的切頁結果 | 研究者 B 設計的三種文件型態 | 相同。操作手冊 level 2：30 頁、中位數 204 字，合併後 5 頁、中位數 1,292 字 |
| `b/md_exp.py`、`b/md_math.py`、`b/local_checks.py` | 逐行最小解析對 markdown-it-py。數學式、刪除線、`splitlines` | 29 個情況，研究者 B 設計 | 相同。10/29 不同 |
| `b/tok_exp.py` | 字數與 token 的比例 | 要本機的 GLM-OCR tokenizer 檔與 `tokenizers` 套件 | 沒有重跑 |
| `c/pillow_lab.py`、`c/pillow_lab2.py` | EXIF、方向、多頁 TIFF、動畫、CMYK、16-bit、透明、像素上限、長擷圖 | 合成影像 | 相同。只多出 Pillow 的 `DecompressionBombWarning` 訊息 |
| `c/xml_lab.py`、`c/xml_guard.py` | XML 攻擊樣本對 ElementTree 與 lxml，pyexpat 的防護 | 合成。expat 2.6.3 | 相同。防護擋下 6 個攻擊樣本，一般的 SVG 正常解析 |
| `c/enc_lab.py` | 合成的加密 PDF（RC4 40-bit）與加密旗標的 zip | 合成 | 相同 |
| `d/numcheck.py` | 數字核對：現行對改良版 | 31 個案例，研究者 D 自己寫的句子 | 相同。現行誤放 15/17、誤擋 8/14。改良版 2/17、0/14 |
| `d/numcheck_rate.py` | 合成事實上的誤放率 | 每格 3,000 次 | 相同（第 2.26 節的表） |
| `d/neardup.py` | 去重方法的相似度 | 合成文字與影像 | 相同 |
| `d/batches.py` | Cluster 切批時各來源的比例 | 合成的事實長度，沒有文字 | 相同。80% 的批只含大表，每來源上限 200 筆後 20% |

`c/xml_guard.py` 會 import `c/xml_lab.py`，所以它的輸出前面多了 `xml_lab.py` 的結果。

## 2. 題目

每題寫問題、選項、依據、建議、沒有驗證的事。建議是報告的建議。協調者的最後選擇寫在 design，本頁在「決定」一行指向它。

### 2.1 資料清單怎麼進知識庫（報告 A 第 1 節）

**問題。** 提案讓清單的資料列進 rdb part，不變成事實，不進 Cluster 與 Synthesize。這是不是成熟的做法？它遺失什麼？

**選項。**

- (a) 提案：資料列進 rdb，表說明進 Cluster 與 Synthesize。
- (b) 逐列變成事實。
- (c) 整表放進 prompt。
- (d) (a) 加上：表說明帶統計與樣本列，長文字欄逐列變成事實。

**依據。**

- TableRAG（NeurIPS 2024）。ArcadeQA 平均每表 79,376 列。GPT-3.5 的 exact match：整表讀 4.6%，只讀 schema 43.1%，TableRAG 49.2%。https://arxiv.org/html/2410.04739 〔讀了原文〕
- WikiTQ 依表的 token 數分組（小於 2k、2k 到 4k、大於 4k）。Chain-of-Table：68.13、52.25、44.87。兩篇論文的這張表沒有寫 model。https://arxiv.org/html/2401.04398 、https://arxiv.org/html/2407.05952 〔讀了原文〕
- TQA-Bench。context 從 8K 到 64K token 時，GPT-4o 從 78.68 降到 63.41。查單一值的題目幾乎不降。https://arxiv.org/html/2411.19504 〔讀了原文〕
- 成熟系統只讓 LLM 看 schema 與說明，資料留在資料庫：LlamaIndex ObjectIndex、LangChain `SQLDatabase`（3 列樣本）、Amazon Bedrock 結構化知識庫、Snowflake Cortex Analyst、Databricks Genie。〔讀了原文〕。網址見報告 A 第 1.3 節，例如 https://docs.aws.amazon.com/bedrock/latest/userguide/knowledge-base-structured-create.html 、https://docs.databricks.com/aws/en/genie/best-practices
- Microsoft GraphRAG 相反：CSV 的每一列是一份文件。它要指定一個 `text_column`，給「存在 CSV 裡的文字」用。https://microsoft.github.io/graphrag/index/inputs/ 〔讀了原文〕〔推論：它不是給數字資料用的〕
- 沒有找到任何系統明寫「資料列不進分群與綜合」。上面的系統沒有分群與綜合這一層，所以它們只能間接支持提案。〔推論〕
- 表說明的內容：Rajkumar 等人 2022（Codex，Spider dev）。只有 CREATE TABLE 59.9，加 3 列樣本 67.0，加 10 列 63.3。https://ar5iv.labs.arxiv.org/html/2204.00498 〔讀了原文〕。TableRAG 的 schema 帶欄名、型別、min 與 max、前 3 個常見值。〔讀了原文〕
- 實驗 E3：提案的規則把全文字的術語表判成清單。術語表的每一列是一段知識。〔做了實驗，12 張合成表〕

**建議。** 採用 (d)。

1. 資料列進 rdb，不逐列變成事實。
2. 表說明全部由程式算：表名、sheet、範圍、列數、每欄的原表頭與 rdb 欄名與型別與非空值數與不同值數、數字與日期欄的 min 與 max、類別欄的前 3 個值與次數、3 列樣本、number format、截斷的說明。
3. 一欄的平均長度超過門檻（例 30 字）時，這一欄與該列的鍵欄一起逐列變成事實。門檻沒有依據，要量測。
4. 資料列與其他文件的 conflict 偵測不到。接受為第一版的限制。
5. 合成測試故意放的 conflict 不要放在「簡報與清單的資料列」之間，另放一組在「簡報與報表」之間。

**沒有驗證的事。** 單表 `select` 的準確率。長文字欄的門檻。min、max、distinct 單獨的效果。資料列不進分群對主題頁品質的影響。

**決定。** design 第 5 節。

### 2.2 清單或報表的判斷，與一個 sheet 多個表（報告 A 第 2 節）

**問題。** 提案的規則：表頭恰好一列、至少 20 列、資料區沒有合併、每欄至少 90% 同型別、沒有空表頭。門檻有沒有依據？誤判多不多？

**選項。** (a) 提案的規則。(b) 提案的規則加修正。(c) 學習式分類器。(d) 一律由使用者指定。

**依據。**

- 沒有找到研究給出「表頭一列」「至少 N 列」「X% 同型別」的門檻。
- Pytheas（VLDB 2020）：表頭左右邊緣 1 到 2 欄可以空白。Canadian2K 上表加表頭的 precision 95.9%、recall 95.7%。多表都是上下堆疊。https://www.vldb.org/pvldb/vol13/p2075-christodoulakis.pdf 〔讀了原文〕
- Strudel（EDBT 2021）：表頭的 F1 在 GovUK .774、在 DeEx .807。〔讀了原文〕
- TabularNet：總計 cell 的 F1 只有 0.671。https://arxiv.org/abs/2106.03096 〔讀了原文，引用先前的報告〕
- `csv.Sniffer.has_header` 的原始碼：型別或長度不一致的欄不投票。https://raw.githubusercontent.com/python/cpython/main/Lib/csv.py 〔讀了原文〕
- 實驗 E3。〔做了實驗，12 張合成表與 6 個合成 csv，研究者 A 設計的陷阱，不代表真實檔案的比例〕
  - 誤判 6/12。夾「小計」列的報表通過全部條件，被判成清單。
  - 良率欄 12% 是「N/A」的清單被判成報表。一張 10,000 列的清單會因此變成 10,000 筆事實。
  - `has_header` 對 4 個有表頭的 csv 錯了 3 個（中文表頭、年份表頭）。

**建議。** 採用 (b)。

1. 算型別比例前，先去掉空值與空值字樣（空白、`-`、`—`、`N/A`、`#N/A`、`NA`、`無`）。字樣放在設定。
2. 文字寫的日期算日期。
3. 左右邊緣 1 到 2 欄可以是空表頭，欄名用「第 N 欄」。
4. 有 `SUM`、`SUBTOTAL` 指向同欄上方，或文字欄含「小計」「合計」「總計」「Total」「Subtotal」時，整張表判成報表。
5. 報表超過 `report_max_rows`（例 500 列）時留 warning `large_report`。500 沒有依據。
6. 20 列的門檻保留。
7. csv 預設第一列是表頭。第一列全是數字或日期、且和下面同型時，才判成沒有表頭。
8. 上下兩塊只隔一列空白、欄數相同、下方第一列不是全文字時，併成一張表。

**沒有驗證的事。** 真實檔案中清單、報表、多表 sheet 的比例。空值字樣與總計字樣的完整清單。

**決定。** design 第 5.4 節。

### 2.3 清單要不要另外轉成 Markdown 表格頁（報告 A 第 3 節）

**問題。** `sheets` 要不要放進通用 OKF Compose 的 `conversions`？放進去時每張表變成一頁 Markdown 表，超過 50 列另寫 CSV 附件（每檔 200 列）。

**選項。** (a) 不轉。(b) 全部轉。(c) 只轉表卡：表說明、3 列樣本、`select` 的範例，不列全部的列。

**依據。**

- 大表放進 prompt，準確率隨大小下降（第 2.1 節）。〔讀了原文〕
- 格式之間沒有一致的贏家。Sui 等人：HTML 62.43%，Markdown 54.71%（論文標題寫的 65.43% 與它自己的表對不上）。https://arxiv.org/html/2305.13062 〔讀了原文〕。Improving Agents：Markdown-KV 60.7%。https://www.improvingagents.com/blog/best-input-data-format-for-llms 〔只讀摘要〕
- 一張 20,000 列的表會產生 100 個 CSV 附件。〔推論，依程式的常數〕
- 通用 OKF Compose 原樣帶入已有 type 的 `.md`（`plugins/compose_okf_any/__init__.py` 第 9 行）。〔讀了 repo 程式〕

**建議。** 採用 (c)。`core.compose.sheets` 另外輸出表卡（files part 的 `.md`），`<project>/okf-knowledge` 的 `conversions` 加入表卡，不加入 rdb 的 `sheets`。

**沒有驗證的事。** Agent 會不會先找到表卡再用 `select`。

**決定。** design 第 5.3 節。

### 2.4 sheet 的大小上限（報告 A 第 4 節）

**問題。** 每個 sheet 20,000 列、256 欄合不合理？截斷時怎麼告知？

**選項。** (a) 提案：超過時只讀前面。(b) 開檔前以 cell 數為上限，清單與報表各設列數上限。(c) 不設上限。

**依據。**

- Excel 每個 sheet 1,048,576 列、16,384 欄。https://support.microsoft.com/en-us/excel/what-to-do-if-a-data-set-is-too-large-for-the-excel-grid 〔讀了原文〕
- Google Sheets：最多 2,000 萬個 cell 或 100 MB。https://support.google.com/drive/answer/37603 〔讀了原文〕
- Unstructured 的 `XLSX_MAX_CELLS` 預設 5,000,000，超過時丟出錯誤，不截斷。https://raw.githubusercontent.com/Unstructured-IO/unstructured/main/unstructured/partition/utils/config.py 〔讀了原文〕
- 實驗 E5：openpyxl 一般模式。2 萬列 144 MB，10 萬列 512 MB，30 萬列 1,527 MB。約每個 cell 500 位元組。〔做了實驗，開發機，10 欄合成資料〕
- openpyxl 一般模式在開檔時讀入整個 sheet。所以截斷不減少記憶體。〔推論〕
- 清單被截斷時，Agent 用 `select` 算的 count 與 sum 是錯的。〔推論〕

**建議。** 採用 (b)。

1. 開檔前檢查 cell 數。上限 `max_cells` 預設 500 萬，超過時拒收 `too_many_cells`。
2. 清單 `list_max_rows` 預設 200,000。報表 `report_max_rows` 預設 500。兩者沒有依據。
3. csv 用標準函式庫串流讀。
4. 截斷時在頁上的文字、warning `sheet_truncated`、表說明與表卡三處告知。
5. `max_cols` 256 保留。

**沒有驗證的事。** 伺服器的記憶體。read_only 模式能不能讀到合併範圍與隱藏列。rdb 寫入 20 萬列的時間。

**決定。** design 第 4.6 與 10 節。報告 B 主張成本上限預設拒收（第 2.15 節）。兩份報告的取捨見第 3 節。

### 2.5 Excel 的日期寫法（報告 A 第 5 節）

**問題。** 日期寫成原檔顯示的格式，還是 ISO 8601？

**選項。** (a) 顯示格式。(b) ISO 8601。(c) rdb 存 ISO 8601，可讀文字寫顯示格式，不同時加上 ISO 8601。

**依據。**

- Microsoft：「開頭有星號的日期與時間格式，會隨控制台的地區設定改變」。https://support.microsoft.com/en-us/excel/format-numbers-as-dates-or-times 〔讀了原文〕
- 內建 14 號格式就是 Excel 的「短日期」。〔推論，沒有讀到規格原文〕
- `[$-404]e"年"m"月"d"日"`：LibreOffice 顯示民國年，ssf 顯示西元年。〔做了實驗〕
- 序號 60（1900-02-29）、超出範圍的序號、只有時間、`[h]:mm`、General 格式的日期序號，openpyxl 各有不同的行為。例：超出範圍時回傳 `#VALUE!`，原數字遺失。〔做了實驗，`e1b_edges.xlsx`，報告 A 的內嵌指令產生，本次沒有重跑〕
- rdb 沒有日期型別（`formats.py` 第 41 到 42 行）。文字比較 `'2026/1/10' > '2026/1/5'` 是 False。〔讀了 repo 程式〕〔做了實驗〕

**建議。** 採用 (c)。

1. rdb：`YYYY-MM-DD`、`YYYY-MM-DDTHH:MM:SS`、`HH:MM:SS`。經過時間寫成小時數。
2. 可讀文字：格式明確時寫顯示的字，和 ISO 8601 不同時加「（2026-01-05）」。格式依地區而變時只寫 ISO 8601。
3. 序號 60 與超出範圍：寫原始序號，留 info `date_out_of_range`。
4. General 格式的日期序號：照數字輸出。

**沒有驗證的事。** Excel 實際怎麼顯示 `[$-404]e`。內建 14 號格式等於短日期。LLM 讀到雙寫法時事實的品質。

**決定。** design 第 7.2 節。

### 2.6 pptx 內嵌 workbook 的格式化（報告 A 第 6 節）

**問題。** pptx plugin 的 `_show` 只處理百分比。要不要改用共用的格式化函式？

**依據。**

- 實驗 E4：`_show` 在 38 個有參照的格式中只有 9 個和顯示相同。千分位、小數位數、日期、補零都不對。〔做了實驗，本次重跑相同〕
- 事實的 id 是內容的雜湊。文字改變時事實被當成新的，Cluster 重問 model。〔讀了 repo 文件〕
- `tests/` 沒有直接檢查 `_show` 輸出的測試。〔做了實驗，grep〕

**建議。** 改用 `kmp.tables.show`。`core.extract.pptx` 的版本號加一。理由：同一份 Excel 內容嵌在 pptx 與單獨上傳，應該得到相同的文字。

**沒有驗證的事。** 使用者既有 pptx 中內嵌 workbook 的數量。預覽圖過期時讀者看到的值。

**決定。** design 第 7.3 節。

### 2.7 數字的顯示格式化（報告 A 第 7 節）

**問題。** openpyxl 不提供格式化。用哪個做法？

**選項。** (a) 提案的最小函式。(b) ssf。(c) q2numfmt。(d) LibreOffice 依顯示存檔。(e) Apache POI 或 SheetJS（要 Java 或 Node）。(f) 只用標準函式庫自寫完整的格式化函式。

**依據。** 實驗 E2，41 個（值、格式），參照是 LibreOffice 依顯示存的 CSV，3 個地區相依的不計分。〔做了實驗，研究者 A 選的格式，本次沒有重跑〕

| 做法 | 相符 / 38 | 主要的錯 |
|---|---|---|
| 最小函式 | 21 | 捨入用「四捨六入五成雙」，`#,##0` 的 1234.5 寫成 `1,234`。不處理區段、字面值、會計格式、分數、縮放 |
| ssf | 32 | 科學記號是小寫。babel 2.13 以上時丟出 `KeyError` |
| q2numfmt | 12 | 不處理日期 |

- Excel 的 General 格式和欄寬有關。https://support.microsoft.com/en-us/office/available-number-formats-in-excel-0afe8f52-97db-41f1-b972-4b46e9f1e8d2 〔讀了原文，引用先前的報告〕

**建議。** 採用 (f)。

1. 依 ECMA-376 的語法：最多 4 個區段與條件區段，字面值，`0`、`#`、`?`、千分位、縮放、`%`、`E+`、分數，日期與時間代碼、`AM/PM`、`[h]`。
2. 捨入用 `decimal` 的 `ROUND_HALF_UP`，先以 `repr` 轉成 Decimal。
3. General：整數寫全部位數，小數最多 15 位有效數字。
4. 科學記號寫大寫 `E`。
5. 地區相依的日期格式寫 ISO 8601。
6. 讀不懂的格式退回 General，留 info `number_format_fallback`。
7. 測試用 E1 的 41 個案例。SheetJS SSF 的公開測試案例要先確認授權。
8. rdb 存原始數字，欄說明寫 number format。

**沒有驗證的事。** Excel 本身的輸出。中文地區格式的顯示。實作的程式量（估計數百行）。

**決定。** design 第 7.2 節。

### 2.8 CSV 附件的公式注入（報告 A 第 8 節）

**依據。**

- OWASP 列出危險的開頭字元，也寫「沒有通用的 CSV 清理策略」。https://community.owasp.org/attacks/CSV_Injection 〔讀了原文〕
- CWE-1236 承認「沒有完美的解法」。https://cwe.mitre.org/data/definitions/1236.html 〔讀了原文〕
- WPScan 不再接受這類回報。https://wpscan.com/blog/a-note-on-csv-injection-reports/ 〔讀了原文〕
- 跳脫會把負數 `-1.5` 改成 `'-1.5`。〔推論〕
- artifact 的讀者是 Agent，它讀文字，不執行公式。〔推論〕

**建議。** artifact 內不跳脫。給人下載 CSV 的出口才照 OWASP 跳脫，這不在本次範圍。表卡取代全表轉換，所以這次不增加新的暴露面。

**決定。** design 第 13 節。

### 2.9 註解、作者與隱藏的內容（報告 A 第 9 節）

**依據。**

- 北愛爾蘭警察局 2023 年的 Excel 外洩：一個沒人注意到的工作表外洩 9,483 人的資料。英國 ICO 罰款 £750,000。https://cy.ico.org.uk/about-the-ico/media-centre/news-and-blogs/2024/10/what-price-privacy-poor-psni-procedures-culminate-in-750k-fine 〔讀了原文〕
- ICO 的指引把隱藏的列、欄、工作表、套用中的篩選都列為外洩管道。https://cy.ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/security/disclosing-documents-to-the-public-securely/avoid-an-accidental-breach-when-personal-information-is-hidden-in-spreadsheets/ 〔讀了原文〕
- Excel 建立註解時，在內文前加上「作者名稱:」。https://github.com/roo-rb/roo/pull/562 〔讀了原文〕。所以只不輸出作者欄位不夠。〔推論〕
- sheet 名稱可能透露內容。位置不透露內容。〔推論〕

**建議。**

- 註解：輸出內文，去掉內文開頭的作者前綴，提供設定 `comments: include | exclude`（預設 include）。
- 隱藏的 sheet：略過，check 帶數量與位置，不帶名稱。
- 隱藏的列與欄：和隱藏 sheet 用同一個原則，預設不輸出，只記數量。報告 A 把這一點留給使用者決定。

**沒有驗證的事。** openpyxl 讀 Excel 產生的註解時，`text` 是否含作者前綴。

**決定。** design 第 4.6 節。協調者決定隱藏的列、欄、sheet 預設都不輸出。

### 2.10 rdb 欄型別要先正規化（報告 A 第 10.1 節）

**依據。** rdb 寫入前檢查每欄的型別，同一欄有兩種 JSON 型別時整次拒絕（`formats.py` 的 `_check_rows`）。〔讀了 repo 程式〕。openpyxl 把 `1` 讀成 int、`0.95` 讀成 float，兩者混在同一欄時發佈失敗。〔做了實驗，`e6_types.xlsx`，本次沒有重跑〕

**建議。** 寫 rdb 前正規化每一欄：有小數時整欄轉 float，空值字樣寫成 None，仍有兩種型別時整欄寫成文字並留 info `column_as_text`。

**決定。** design 第 5.3 節。

### 2.11 txt 與 md 的切頁（報告 B 第 1 節）

**問題。** 頁的大小怎麼定？3,000 字與切分層級 2 合不合理？頁碼怎麼保持穩定？

**選項。** A 固定長度。B 依標題（提案）。C 依標題加合併與均分。D 遞迴切分。E semantic chunking。F late chunking 等（這些是檢索 chunk 的技術，不是頁的切法）。

**依據。**

- GraphRAG：「GPT-4 extracted almost twice as many entity references when the chunk size was 600 tokens than when it was 2400」。https://arxiv.org/html/2404.16130v2 〔讀了原文〕
- ATOM：原子事實拆解要小於 400 token 才維持 exhaustivity 0.8 以上（claude-sonnet-4，新聞資料）。https://arxiv.org/html/2510.22590v2 〔讀了原文，圖 3 的數字沒有讀到〕
- Dense X Retrieval：約 100 字的段落，只在句末切，最後少於 50 字併入前段。https://arxiv.org/html/2312.06648v3 〔讀了原文〕
- Semantic chunking 的計算成本「not justified by consistent performance gains」。https://arxiv.org/abs/2410.13070 〔只讀摘要〕
- Unstructured 與 Docling 都合併小段。Docling 的 table 跨 chunk 時重複表頭。https://docs.unstructured.io/open-source/core-functionality/chunking 、https://docling-project.github.io/docling/concepts/chunking/ 〔讀了原文〕
- Azure Document Intelligence「counts pages in blocks of 3,000 characters」。這是計費的頁，不是品質的依據。〔讀了原文〕
- 字數與 token 的比例：繁體中文 0.97 字/token，英文 4.40。3,000 個繁體字約 3,101 token，英文約 682 token。〔做了實驗，用 GLM-OCR 的 tokenizer，不是預設 pipeline 的 model，本次沒有重跑〕
- Densify 的 `max_tokens` 是 6,000。回覆被截斷時 JSON 不完整，整頁可能沒有事實。〔讀了 repo 程式〕〔推論〕
- 實驗 `page_exp.py`：操作手冊型的 md 在 level 2 切出 30 頁，中位數 204 字，21 頁小於 300 字。合併到 1,500 字後 5 頁。〔做了實驗，三種合成文件，本次重跑相同〕
- W3C Web Annotation：只用位置的 selector「is very brittle」。https://www.w3.org/TR/annotation-model/ 〔讀了原文〕

**建議。** 採用 C。

1. 上限用估計 token（中日韓字數 + 其他字元數 ÷ 2）。`page_target` 1,000，`page_max` 1,500。1,000 是成本與漏抽的折衷，不是最佳值的證據，要實測。
2. `split_level` 2 只決定哪裡可以切。小段在同一個父標題下合併到目標。大段平均切開。
3. 頁的主題用標題路徑。
4. 無結構的文字依序在空行、換行、句末切，都沒有時硬切，留 info `paragraph_split`。小數點不是句末。
5. 不重疊。續頁重複標題路徑。
6. table 依列切並重複表頭。程式碼區塊在空行切。清單不在項目中間切。
7. 一個段落超過約 500 估計 token 時切成數個 text node。
8. `page` 用頁首在原檔的行號。`anchor` 寫 `line:起-迄` 與標題路徑。顯示改成「第 N 行起」。

**沒有驗證的事。** 預設 model 的 tokenizer。中文文件的事實數與頁大小的關係。建議的實測：同一份合成文字切成 400、800、1,600、3,200 token，在伺服器跑 Densify，量每 1,000 token 的事實數、`no_fact` 數、回覆 token 的 p95。

**決定。** design 第 4.2、4.3、6 節。

### 2.12 md 的解析（報告 B 第 2 節）

**選項。** A 自寫逐行解析。B markdown-it-py 加三個前處理。C B 再加 mdit-py-plugins。D mistune 或 Python-Markdown。

**依據。**

- markdown-it-py 4.3.0 已在 repo 的 `.venv`（由 dagster 經 rich 帶入）。MIT 授權，遵守 CommonMark。https://github.com/executablebooks/markdown-it-py 〔讀了原文〕〔做了實驗，`pip list`〕
- 逐行最小解析與 markdown-it-py 在 29 個情況中 10 個不同：三格縮排的 `#`、兩行的 Setext 標題、清單後的 `---`、四個反引號的圍欄、引用與清單內的 `#`、HTML 區塊內的 `#`、沒有外框的 table、空的 `#`。〔做了實驗，研究者 B 設計的情況，本次重跑相同〕
- CommonMark 規格。https://spec.commonmark.org/0.31.2/ 〔讀了原文〕
- markdown-it-py 的缺口：front matter 變成水平線加 H2，註腳的文字消失，`$a*b*c$` 變成 `$abc$`，刪除線的標記消失。〔做了實驗，本次重跑相同〕

**建議。** 採用 B。plugin 在 `pyproject.toml` 宣告 `markdown-it-py>=3`。前處理：front matter 原文輸出、註腳定義先取出、數學式原文保護。刪除線加「〔已刪除〕」。HTML 註解標 `retained_as: comment`。`data:` URI 的 PNG、JPEG、WebP 以 `base64` 解碼成 picture。網址與相對路徑的圖片不讀取。

**沒有驗證的事。** 使用者的 md 從哪裡來（各家方言不同）。markdown-it-py 對 CommonMark 規格測試的通過率。

**決定。** design 第 3 節 A15、第 4.3 節。

### 2.13 txt 的內容（報告 B 第 3 節）

**依據。**

- `str.splitlines()` 還會在 `\x0b`、`\x0c`、`\x1c` 到 `\x1e`、`\x85`、`\u2028`、`\u2029` 切行。〔做了實驗，本次重跑相同〕
- WHATWG MIME Sniffing 的 binary data byte 是 0x00 到 0x08。https://mimesniff.spec.whatwg.org/ 〔讀了原文〕
- 沒有找到偵測固定寬度表或 log 的可靠方法。

**建議。** 先把 `\r\n`、`\r` 轉成 `\n`，再以 `\n` 切行，不用 `splitlines()`。`\f` 當強制頁界（〔推論〕，沒有查證哪些工具這樣做）。移除 C0 控制字元，留 info `control_chars_removed`。保留行首空白。log 只提醒（info `looks_like_log`）。

**決定。** design 第 4.2 節。

### 2.14 編碼偵測（報告 B 第 4 節）

**依據。**

| 方法 | 正確 | 拒收 | 無聲亂碼 |
|---|---|---|---|
| 提案的串接 | 116 | 83 | 14 |
| 建議的串接 | 124 | 88 | 1 |
| charset-normalizer 3.5.3 | 209 | 0 | 4 |
| chardet 7.4.3（conda 環境） | 180 | 24 | 9 |

〔做了實驗，213 個合成例，研究者 B 選的文字，本次重跑前三列相同，chardet 沒有重跑〕

- 提案的順序讓沒有 BOM 的英文 UTF-16 變成亂碼（NUL 是合法的 UTF-8）。中日文 UTF-16 沒有 NUL，偵測不到。〔做了實驗〕
- cp950 誤收：10 字的 GBK 74.9%、EUC-KR 64.3%、EUC-JP 70.5%。提案的「不可列印字元超過 2% 就拒收」一例也沒有擋下。加 `looks_gb` 後 10 字以上都是 0%。〔做了實驗，每格 2,000 個隨機字串〕
- `looks_gb` 把 10 個 Big5 常用字誤判成 GB 的比例 0.55%，50 字以上 0%。〔做了實驗〕
- charset-normalizer 的 README 說它在自己的測試集上 98%，chardet 100%。chardet 7 的 README 說 chardet 99.7%、charset-normalizer 85.7%。兩者都是自己的測試集，數字互相矛盾。https://github.com/jawah/charset_normalizer 、https://github.com/chardet/chardet 〔讀了原文〕
- charset-normalizer 一定給答案，所以短文會變成無聲亂碼。〔做了實驗〕

**建議。** 只用標準函式庫，順序：BOM → UTF-16 的 NUL 樣式（一邊大於 30%、另一邊小於 5%）→ 二進位檢查（NUL 或 0x01 到 0x08，拒收 `format_mismatch`）→ 嚴格 UTF-8 → cp950 加 `looks_gb`（至少 8 個雙位元組字、第二位元組在 0x40 到 0x7E 的比例低於 8% 時判成 GB 系列，拒收）→ 拒收 `text_encoding_unknown`。拿掉不可列印字元的規則。拒收訊息寫嘗試過的編碼與「請以 UTF-8 另存」。

**沒有驗證的事。** 使用者檔案的編碼分布。Big5-HKSCS 的行為。真實 GBK 文件上 `looks_gb` 的效果。少於 8 個雙位元組字的檔案仍可能誤收。

**決定。** design 第 3 節 A14。

### 2.15 上限的三類（報告 B 第 5 節）

**依據。**

| 來源 | 上限 | 標記 |
|---|---|---|
| Pillow | `MAX_IMAGE_PIXELS = 89,478,485`。超過時警告，超過兩倍才丟錯 | 〔讀了原文〕https://pillow.readthedocs.io/en/stable/reference/Image.html 〔做了實驗〕 |
| Claude API 視覺 | 每張最大 8000×8000 px | 〔讀了原文〕https://platform.claude.com/docs/en/build-with-claude/vision |
| AWS Textract | 每邊 ≤ 10,000 px，文字最小高度 15 px | 〔讀了原文〕https://docs.aws.amazon.com/textract/latest/dg/limits-document.html |
| Google Document AI | 每頁 40 megapixel | 〔讀了原文〕https://docs.cloud.google.com/document-ai/limits |
| Azure Document Intelligence | 500 MB、2,000 頁，不能調整 | 〔讀了原文〕https://learn.microsoft.com/en-us/azure/ai-services/document-intelligence/service-limits |
| OWASP | 以解壓縮後的大小判斷，不信 Content-Type | 〔讀了原文〕https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html |

- 外部服務都拒收超過上限的輸入。沒有找到截斷後繼續處理的服務。〔讀了原文，上表〕

**建議。**

- 安全類：拒收。單檔 100 MB、zip、像素、SVG 與 data URI 10 MB。最大值寫死在 manifest，使用者只能調低。
- 成本類：預設拒收，設定 `on_limit: truncate` 時截斷。txt、md 以頁數計，`max_pages` 500。理由：截斷的 artifact 看起來完整，Agent 看不到 Extract 的 warning。
- 品質類：自動調整。頁太大就切開，影像太大就縮小。影像長邊 8,000 px。
- 長截圖不要只縮小，要切成重疊的 tile（長寬比大於 4，〔推論〕）。
- 拒收訊息帶實際值、上限值、建議的作法。`run.py` 在 build 結束時印出。

**沒有驗證的事。** 內部 OCR 服務與 VLM 的影像上限。伺服器的記憶體。使用者能接受的單份文件成本。500 頁是推論。

**決定。** design 第 10 節。

### 2.16 共通的輸入情況（報告 B 第 6 節）

**依據。** OWASP 的副檔名允許清單、不信 Content-Type、檔頭簽章不能單獨依賴、檔名由程式產生。〔讀了原文〕。WHATWG 的簽章表。〔讀了原文〕

**建議。**

- 0 位元組或沒有可讀文字：拒收 `empty_file`。
- txt、md 的內容是 ZIP、PDF、PNG、JPEG、GIF、WebP、CFB 的簽章時：拒收 `format_mismatch`，訊息寫偵測到的格式。不改走別的 plugin。
- 同名不同內容：兩份都是來源。出處的顯示加 sha256 前 8 碼。〔推論，研究者沒有讀 Compose 的註腳程式〕
- sha256 相同：略過。不做近似重複的刪除。
- 檔名只當顯示名稱。

**決定。** design 第 4.1 節。

### 2.17 螢幕擷圖（報告 C 第 1 節）

**選項。** (a) 只用 VLM。(b) 先 OCR，再交給 VLM（現有做法）。(c) 加 UI 元素偵測。(d) (b) 加上依擷圖子類型選提示詞。

**依據。**

- OCRBench v2：多數 VLM 低於 50 分。文字定位：GPT-4o 0。https://arxiv.org/html/2501.00321v2 〔子代理讀了原文〕
- ScreenAI 加上 OCR 輸入後每個項目都進步，例 InfoVQA 61.4 → 65.9。https://arxiv.org/html/2402.04615 〔子代理讀了原文〕
- Qwen2-VL-7B 的 OCRBench：固定 64 token 572 分，動態約 1,924 token 866 分。https://arxiv.org/html/2409.12191 〔子代理讀了原文〕
- OmniParser 與 ScreenSpot 量的是「點哪裡」，不是內容寫成知識。https://arxiv.org/html/2408.00203 〔子代理讀了原文〕〔推論〕
- 現有分類把螢幕畫面歸到 `other`。〔讀了 repo 程式〕

**建議。** 採用 (d)，不採用 (c)。新增類別 `screen`（應用程式、網頁、dashboard），描述寫出畫面名稱、區塊、欄位與值。在伺服器記錄 vLLM 的 `max_pixels`。

**沒有驗證的事。** 伺服器上的 VLM 在擷圖上的準確率。`max_pixels` 的設定值。

**決定。** design 第 4.4 節。

### 2.18 圖表與估讀值（報告 C 第 2 節）

**依據。**

- ChartBench：76.2% 的圖表沒有數值標籤。GPT-4o 有標籤 83.3、沒有標籤 61.0。https://arxiv.org/html/2312.15915v3 〔子代理讀了原文〕
- CharXiv：推理題人類 80.5、GPT-4o 47.1。https://arxiv.org/html/2406.18521 〔子代理讀了原文〕。報告 D 引用同一組數字，標為〔只讀摘要〕。
- DePlot：先轉成表再推理，ChartQA 人寫題從 38.2 升到 67.6。https://arxiv.org/html/2212.10505 〔子代理讀了原文〕
- 實驗：來源是「| 1月 | ≈45% |」時，事實「1月良率為45%」通過 `kmp.reading.unsupported`。估計值會變成確定的事實。〔做了實驗，5 個句子，研究者 C 寫的〕
- 圖片描述的 `unsupported` 欄位（D150）沒有被 Densify 讀取。〔讀了 repo 程式〕

**建議。** 輸出維持資料表加一句趨勢。加兩條程式核對：

1. 來源只以「≈ 數值」出現時，事實或知識也要有「≈」或「約」，否則不通過。
2. 圖片描述的 `unsupported` 數值不進事實：`kmp.reading` 在這些數值前加「〔未核對〕」。

**沒有驗證的事。** 加規則後被拒收的事實比例。管制圖、晶圓圖的數值準確率。

**決定。** design 第 7.4 節。

### 2.19 影像的提示詞與類別（報告 C 第 3 節）

**依據。** 分類提示詞只有 `{types}` 一個變數。單獨的影像檔沒有頁標題與附近文字。〔讀了 repo 程式〕。設定以 plugin 為單位，所以「影像檔用另一組設定」要放到另一個 project。〔讀了 repo 程式〕〔推論〕。Docling 的分類 model 有 16 類，沒有 `photo`。https://huggingface.co/ds4sd/DocumentFigureClassifier 〔子代理讀了原文〕。來源說明對分類準確率的影響沒有找到依據。

**建議。** 新增提示詞變數 `{origin}`（簡報中的圖片、文件中的圖片、單獨上傳的影像檔）。新增類別 `screen` 與 `code`。`logo` 的說明加上「圖示」。不新增 `scan`。

**決定。** design 第 4.4 節。

### 2.20 影像的成本與 OCR 失敗（報告 C 第 4 節）

**依據。**

- OCR 與分類的快取鍵只看影像位元組，同一個 logo 只算一次。〔讀了 repo 程式〕〔推論〕
- Docling：`picture_area_threshold = 0.05`，圖片分類與描述預設關閉。〔子代理讀了原文〕。LlamaParse 每頁只處理最大的 35 張圖。〔子代理讀了原文〕
- Docling 有 `PARTIAL_SUCCESS`。LlamaParse 有 `allowed_page_failure_ratio`。〔子代理讀了原文〕
- gateway 對 OCR 重試兩次後丟出 `URLError`，不是 `ServiceUnavailable`。框架把處理單位記為 failed，服務恢復後不自動補跑。〔讀了 repo 程式〕〔推論〕

**建議。**

- 保留「先分類再描述」。任一邊小於 `min_side` 的圖片不送 OCR、分類、描述。`min_area` 維持 0.003。不做 pHash 去重。
- 單張圖的 4xx：這張圖留 warning `ocr_failed`，其他圖照常。描述加 warning `figure_without_ocr`。
- 連不上或 5xx 重試後仍失敗：整個執行「之後重試」。要改 `gateway.py`。
- OCR 不改成 optional。理由：optional 失敗時品質無聲下降。

**決定。** design 第 9 節的核心改動 3。

### 2.21 影像的各種情況（報告 C 第 5 節）

**依據。** 全部〔做了實驗〕，Pillow 13.0.0，合成影像，本次重跑相同。

- 重新存成 PNG 時不傳 `exif=` 就沒有 `eXIf`、GPS、XMP、`tEXt`。ICC 會保留。
- 16-bit 灰階 `convert("L")` 整張變白。12-bit 資料除以 256 後接近全黑。浮點 TIFF 的結果不可預期。
- 透明背景的黑字直接轉 RGB 後字消失。
- APNG 有 3 個 frame，提案沒有提到。
- 2 億像素的 PNG 在 `Image.open` 就丟錯。1 億像素只有警告，可以先讀尺寸。
- 1080×20000 的長擷圖縮到長邊 8,192 後寬度剩 442 px（計算）。
- PaddleOCR 2.9.1 的 `det_limit_side_len` 預設 960。〔只讀摘要〕

**建議。** 存檔不傳 `exif=`、`xmp=`、`pnginfo=`。ICC 轉 sRGB 後丟掉。16-bit 與浮點依實際的最小與最大值線性拉伸，留 info `image_rescaled`。透明背景依不透明像素的亮度選黑底或白底，留 info `image_flattened`。APNG 同動畫 WebP。在 `Image.open` 後、解碼前比對像素數。長寬比大於 3 時切成重疊的片（片高為寬度的 1.8 倍、重疊 10%，沒有依據）。大 JPEG 用 `draft`。`Image.open` 用 `formats=` 限定格式。

**沒有驗證的事。** 有 ICC 的 CMYK 轉換。Adobe 反轉的 CMYK JPEG。RapidOCR 對長圖的縮放預設。片高與重疊比例。

**決定。** design 第 4.4 節。

### 2.22 SVG（報告 C 第 6 節）

**依據。**

- Python 文件：expat 低於 2.7.2 時可能受 billion laughs 等攻擊。https://docs.python.org/3/library/xml.html 〔讀了原文〕
- CVE-2025-59375：小的文件可以讓 expat 配置大量記憶體。〔只讀摘要〕
- 實驗：expat 2.6.3 擋下 billion laughs 與 quadratic blowup，不讀外部 entity。位元組事前掃描可以被 UTF-16 繞過。pyexpat 加四個 handler 擋下全部 6 個攻擊樣本。〔做了實驗，本次重跑相同〕
- Adobe Illustrator 的「另存為 SVG」寫出 DOCTYPE 與內部 entity。https://community.adobe.com/t5/illustrator/svg-invalid/m-p/10610652 〔只讀摘要〕。所以「看到 `<!ENTITY` 就拒收」會拒收正常的檔。〔推論〕
- defusedxml 最後的穩定版 0.7.1（2021-03-08）。https://pypi.org/project/defusedxml/ 〔子代理讀了原文〕
- resvg 測試集通過數：resvg 1,518、Chrome 1,421、librsvg 1,168、Inkscape 983。表中沒有 cairosvg 與 LibreOffice。https://linebender.org/resvg-test-suite/svg-support-table.html 〔子代理讀了原文〕
- resvg 不執行 script，usvg 不發網路請求，預設的影像解析器會讀本機檔。https://docs.rs/usvg/latest/usvg/struct.ImageHrefResolver.html 〔子代理讀了原文〕
- cairosvg 有 SSRF 與 `<use>` 的 CVE。librsvg 有 `<use>` 放大的 CVE。〔只讀摘要〕

**建議。** 解析用 pyexpat 加 handler（只用標準函式庫）。內部 entity 只接受值是純文字、不含 `&`、長度不超過 1,024 字的宣告。解析後重新寫出不含 DOCTYPE 的 SVG。清除 `script`、`foreignObject`、`on*`、外部的 `href`、`data:image/svg+xml`、`xi:include`、`@import`、外部 `url()`。`<use>` 展開後的元素數超過上限（例 10 萬）時不轉圖。轉圖在 LibreOffice 與 resvg 之間由使用者決定。

**沒有驗證的事。** LibreOffice 的 SVG 繪製品質。`resvg_py` 的 wheel 是否支援伺服器。`resvg_py` 能不能設定自訂的影像解析器。伺服器的 expat 版本。

**決定。** design 第 3 節 A5、A6，第 4.5 節。協調者選 resvg。

### 2.23 LibreOffice 轉檔（報告 C 第 7 節）

**依據。**

- 共用 profile 的多個 instance 會卡住。〔只讀摘要〕。現有程式已用獨立的 profile。〔讀了 repo 程式〕
- macro 安全檢查被繞過的 CVE（例 CVE-2024-6472、CVE-2025-1080）。https://www.libreoffice.org/about-us/security/advisories/ 〔子代理讀了原文〕。部分 CVE 編號的格式不尋常，研究者沒有核對。
- 加固設定：`MacroSecurityLevel=3`、`DisableMacrosExecution=true`、`BlockUntrustedRefererLinks=true`、Calc 的連結不更新。來源是 Kaspersky 與 hardentools。〔只讀摘要〕。Writer 的值兩個來源不一致。
- `subprocess.run` 逾時時只終止直接的子程序，`soffice.bin` 可能留著。〔推論〕
- xlrd 不讀圖表、圖片、註解。沒有找到不經 LibreOffice、品質足夠的 `.ppt` 讀法。〔子代理讀了原文〕

**建議。** 每次新的 profile，啟動前寫入加固設定。`start_new_session=True`，逾時時 `os.killpg`。啟動時檢查版本下限。伺服器裝 CJK 字型。不採用常駐服務，不採用 xlrd。

**沒有驗證的事。** `--convert-to` 是否執行 macro。`.xls` 載入時是否重算。逾時後 `soffice.bin` 是否留著。

**決定。** design 第 10 節。

### 2.24 加密的檔（報告 C 第 8 節）

**依據。**

- 合成的 RC4 40-bit PDF：只有 owner 密碼的檔不給密碼可以開啟。有 user 密碼的檔丟出 `PdfiumError`。兩者的位元組都含 `/Encrypt`。〔做了實驗，本次重跑相同〕
- PDFium 的錯誤碼 `FPDF_ERR_PASSWORD = 4`、`FPDF_ERR_SECURITY = 5`。https://raw.githubusercontent.com/chromium/pdfium/main/public/fpdfview.h 〔子代理讀了原文〕
- zip 成員的旗標第 0 位設為 1 時，`zipfile` 與 openpyxl 丟出 `RuntimeError`。CFB 檔頭的檔，python-pptx 與 openpyxl 的錯誤都沒有說是加密。〔做了實驗〕
- `.xls` 的 FILEPASS、`.ppt` 的 UserEditAtom。https://github.com/nolze/msoffcrypto-tool 〔子代理讀了原文〕

**建議。** 開檔前偵測，拒收 `encrypted`，detail 帶種類（`pdf_password`、`pdf_security_unsupported`、`ooxml_password`、`legacy_password`、`zip_member`）。只有 owner 密碼的 PDF 照常處理，留 info `pdf_permissions_only`。第一版不接受密碼。

**沒有驗證的事。** `.ppt` 加密時 LibreOffice headless 的行為。AES 加密的 PDF 與 zip 的錯誤。工作表保護的檔是否照常讀取。

**決定。** design 第 4.1 節。

### 2.25 Cluster 在規模變大與混合格式時（報告 D 第 1 節）

**依據。**

- 讀程式確認：切批依（來源、頁、id）排序，一批通常只含一份文件。只有一批時不合併。主題清單整份放進每一批的歸類提示。plugin 的 `ctx` 沒有 embedding。〔讀了 repo 程式〕
- TopicGPT：Wiki 上 P1 / ARI / NMI 0.74 / 0.60 / 0.70，BERTopic 0.58 / 0.28 / 0.50。https://arxiv.org/abs/2311.01449 〔子代理讀了原文〕
- Huang 與 He（EMNLP 2025）：一輪合併後五個資料集有四個多出 6 到 29 個標籤。https://arxiv.org/abs/2410.00927 〔子代理讀了原文〕
- TopicGPT 的程式碼重複合併到沒有配對超過門檻（`all-MiniLM-L6-v2`，cosine 0.5）。https://raw.githubusercontent.com/chtmp223/topicGPT/main/topicgpt_python/refinement.py 〔讀了原文〕
- Infer–Retrieve–Rank：上萬個標籤時先挑候選再由 LLM 選，HOUSE 的 RP@5 從 26.17 到 56.50。https://arxiv.org/abs/2401.12178 〔子代理讀了原文〕
- TopicGPT 換擬主題的抽樣時，與預設的一致度 P1 0.67。〔子代理讀了原文〕
- GraphRAG 1.0 的部落格：新內容會改變社群結構。〔子代理讀了原文〕
- 實驗 `batches.py`：一份 3,000 筆事實的大表、20 份簡報各 30 筆、5 張影像各 3 筆。現行排序下 80% 的擬主題批次只含大表。輪流取各來源仍是 80%。每來源最多 200 筆時 20%。〔做了實驗，只量批次的組成，沒有量主題品質〕

**建議。** 保留 LLM 擬主題與歸類，改五點。

1. 擬主題時每來源有上限 N，依頁平均抽。歸類仍處理全部事實。
2. 合併重複做到沒有相似的配對。有 embedding 時用 cosine，沒有時用字元 n-gram。合併時也比對舊主題。只有一批時也合併。
3. 主題清單超過預算時，先為每筆事實挑 top-k 候選主題，再由 LLM 選。
4. 一筆事實維持一個主題。
5. 新主題數或單一來源主題的比例超過門檻時，對整份主題清單跑一次合併。

另記三個 info：每個主題的來源數、單一來源主題的比例、各來源佔擬主題批次的比例。N、門檻、k 沒有依據，要量測。

**沒有驗證的事。** 伺服器 model 在中文事實上的分群品質。N、門檻、k 的合適值。字元 n-gram 能不能代替 embedding。

**決定。** design 第 8.1 節。

### 2.26 Synthesize 的可信度（報告 D 第 2 節）

**依據。**

- 讀程式確認：`unsupported` 的 token 是來源文字的子字串就通過，正負號被丟掉。Synthesize 的核對依據含主題名稱與出處字串「〔文件 A 第 N 頁〕」。〔讀了 repo 程式〕
- 實驗一：31 個案例，陳述與來源都是研究者 D 寫的句子。〔做了實驗，案例是設計出來的，改良版也是用這些案例調出來的，本次重跑相同〕

| 核對 | 應擋 17 例中誤放 | 應放 14 例中誤擋 |
|---|---|---|
| 現行 | 15 | 8 |
| 改良版（數值正規化加 token 邊界） | 2 | 0 |

- 現行誤放的例：「值為 5」對「值為 15.3」、「機台 EX-1」對「EX-12」、「-5°C」對「5°C」、「約 1.2 萬片」對「約 1.2 千片」。改良版仍誤放「增加三倍」對「增加兩倍」、「由 95% 降到 93%」對「由 93% 降到 95%」。
- 實驗二：事實在第 7 頁時，「漏率為 7」因為「第 7 頁」而通過。主題名稱「2025 年第 4 季」讓 `2025`、`4` 通過。〔做了實驗〕
- 實驗三：每格 3,000 次。來源有 8 個數時，陳述是錯的 1 位整數，現行誤放 92.4%，改良版 0.3%。〔做了實驗，本次重跑相同〕
- Yue 等人 2023：GPT-4 判斷引用時 30.6% 的錯來自數字、日期等細節。https://arxiv.org/html/2305.06311v2 〔讀了原文，研究者核對了這兩個數字〕
- MiniCheck-FT5 在 LLM-AggreFact 74.7，GPT-4 75.3。https://arxiv.org/html/2404.10774 〔子代理讀了原文〕
- EQUATE：九個 NLI model 在數量推理上沒有超過多數類基線。https://aclanthology.org/K19-1033/ 〔只讀摘要〕
- WikiContradict：Llama-3-70B 答對 10.4%，提示要求考慮矛盾時 43.8%。https://arxiv.org/html/2406.13805v1 〔子代理讀了原文〕
- Wikidata 用限定詞 P1480 標出「約」「推測」。https://www.wikidata.org/wiki/Property:P1480 〔子代理讀了原文〕

**建議。**

1. 數字核對改成數值正規化加 token 邊界。「百分比等於小數」與「日期拆成年月日」做成可以關掉的規則。單位只在陳述的單位不在來源時才擋。
2. Synthesize 的核對依據去掉出處字串與主題名稱。
3. 數值對但關係錯的陳述要第二層核對（小型核對 model 或 LLM）。先在伺服器量測。
4. 跨批 conflict：先依代號排序再切批，再由程式找候選配對，送 LLM 逐對判斷。
5. 事實帶取得方式（`derived`：`ocr`、`figure`、`chart_estimate`），傳到知識與 artifact。

**沒有驗證的事。** 真實事實上的誤放與誤擋比例。第二層核對對中文的準確度與成本。候選配對的數量。圖表數值的真實誤差。

**決定。** design 第 7.1、8.2 節。協調者決定這次不實作第二層核對。

### 2.27 同一內容的不同格式（報告 D 第 3 節）

**依據。** 實驗 `neardup.py`。〔做了實驗，合成文字與影像，本次重跑相同〕

| 配對 | 5-gram Jaccard | SimHash 距離 |
|---|---|---|
| pptx 與它匯出的 PDF | 0.725 | 9 |
| 舊版與新版（只改 1 個數字） | 0.941 | 3 |
| 不相干的同領域文件 | 0.000 | 31 |
| xlsx 與它匯出的 csv | 0.074 | 26 |

- 影像：png 與「只改了標籤數字」的圖，dHash 與 aHash 距離都是 0。
- SimHash 的常用門檻是漢明距離 3（Manku 等人 2007）。〔只讀摘要〕
- 13 個 embedding model 分辨「成長 2%」與「成長 20%」的平均準確度約 0.54。https://arxiv.org/abs/2509.05691 〔只讀摘要〕

**建議。** sha256 相同才略過。近似重複不刪，只記 info `near_duplicate_of`。不同來源中正規化後完全相同的事實，Synthesize 併成一個代號並列出全部出處。數字不同的近似事實列為 conflict 候選。不用 embedding 去重。

**決定。** design 第 8.3 節。

### 2.28 沒有 plugin 認領的副檔名（報告 D 第 4 節）

**依據。** 讀程式確認：`_inputs` 對宣告了 `formats` 的 plugin，副檔名不在清單內就回傳空清單。`plan` 對空輸入記為 `ok`。所以沒有被認領的文件沒有任何 check。`pipeline.upload` 的呼叫者不只 `run.py`。〔讀了 repo 程式〕。Unstructured 拒收，Azure AI Search 預設停止，Amazon Bedrock 記錄後略過。〔子代理讀了原文〕

**建議。** `run.py` 上傳前擋下。另外在 Extract 之後檢查「沒有輸出也沒有失敗」的來源，記 warning `source_unclaimed`。不在 `pipeline.upload` 依副檔名拒收。

**決定。** design 第 9 節的核心改動 2。協調者讀程式後確認它不需要改平台核心。

### 2.29 錯誤與部分失敗的回報（報告 D 第 5 節）

**依據。**

- 讀程式確認：`build` 只回報 status 不是 ok 的單位，不回報 warning、info、`dead`。Compose 讀不到 `runs` 表的 check。`runs` 表的主鍵是（plugin, unit），重跑時覆蓋。〔讀了 repo 程式〕
- Azure AI Search 的 `IndexerExecutionResult` 與 Amazon Bedrock 的 `IngestionJobStatistics`：依結果分類計數，加上以文件為鍵的錯誤清單。https://learn.microsoft.com/en-us/rest/api/searchservice/indexers/get-status 、https://docs.aws.amazon.com/bedrock/latest/APIReference/API_agent_IngestionJobStatistics.html 〔子代理讀了原文〕

**建議。** 每來源的處理報告（狀態：`complete`、`partial`、`failed`、`unclaimed`、`skipped_duplicate`、`rejected_format`），存成 JSON 與 Markdown。報告進 artifact，讓 Agent 讀得到。`dead` 的單位列進報告。

**決定。** design 第 9 節的核心改動 4。

### 2.30 驗收（報告 D 第 6 節）

**依據。** 現有的分群指標是 BCubed（`samples/pipeline/score.py`）。〔讀了 repo 程式〕。TopicGPT 用 purity、ARI、NMI。〔子代理讀了原文〕。ALCE 的引用評分與人的一致度 kappa 0.698 與 0.525。https://arxiv.org/html/2305.14627 〔子代理讀了原文〕。其餘指標的選擇是推論。

**建議。** 每個 stage 一組指標（design 第 11 節）。八組合成資料：已知答案的 sheet、已知數值的 chart、已知主題的混合格式文件集、種下的 conflict、種下的版本、種下的失敗、規模組、數字核對的對抗組。門檻沒有外部依據，第一次量測後再定。

**決定。** design 第 11 節。

## 3. 報告之間不一致的地方

| 題目 | 一份報告 | 另一份報告 | 協調者的處理 |
|---|---|---|---|
| 超過上限時截斷或拒收 | 報告 A：sheet 超過列數上限時截斷，並在三處告知 | 報告 B：成本上限預設拒收，可設定成截斷 | 照報告 B 的三類規則：預設拒收，`on_limit: truncate` 時照報告 A 的三處告知截斷 |
| 長擷圖切片的條件 | 報告 B：長寬比大於 4 | 報告 C：長寬比大於 3，片高為寬度的 1.8 倍、重疊 10% | 用報告 C 的值，寫成設定。兩者都是推論，要在伺服器量測 |
| 影像長邊上限 | 報告 B：8,000 px（Claude API 的上限） | 報告 C 沿用提案的 8,192 px 做計算 | 用 8,000 px。依據是外部服務的上限，不是伺服器 VLM 的上限 |
| 像素超過上限的代碼 | 報告 B：`too_large` | 報告 C 與提案：`image_too_large` | 用 `image_too_large`。檔案大小仍用 `too_large` |
| 多頁 TIFF 超過頁數 | 報告 C 同意提案：截斷並留 `pages_truncated` | 報告 B：成本上限預設拒收 | 照報告 B：預設拒收 `too_many_pages`，可設定成截斷 |
| CharXiv 的數字 | 報告 C：〔子代理讀了原文〕 | 報告 D：同樣的數字標〔只讀摘要〕 | 數字相同。本頁用較高的標記，並註明報告 D 的標記 |
| Improving Agents 的 60.7% | 報告 A：〔只讀摘要〕 | 提案第一版引用先前的報告：〔讀了原文〕 | 用〔只讀摘要〕 |
| 篩選隱藏的列 | 報告 A：篩選隱藏的列是檢視狀態，建議讀出並標記，也提到 ICO 把它列為外洩管道 | 協調者的決定 5：隱藏的列預設不輸出 | 篩選隱藏的列在 OOXML 裡也是 `hidden`。和其他隱藏列一樣預設不輸出 |
| OCR 斷線的修法 | 報告 C：可以由 OCR plugin 把 `URLError` 轉成 `ServiceUnavailable`，要確認 plugin 能 import | 依賴規則：plugin 不能 import `kmp_platform`（`tests/test_dependency_rules.py`） | 協調者讀程式確認 plugin 做不到，改 `gateway.py` |
| 報告 D 的 `source_unclaimed` | 報告 D：要改 `pipeline.py` | 協調者讀程式：`plan()` 加上 storage 的唯讀查詢就算得出 | 不改核心，放在新的唯讀模組（design 第 9 節） |

報告內部的不一致：

- 報告 A：Sui 等人的論文標題寫 65.43%，它自己的表是 62.43%。本頁用 62.43%。
- 報告 B：charset-normalizer 與 chardet 的 README 各自報告的準確率互相矛盾，兩者都是自己的測試集。
- 報告 C：LibreOffice 加固設定中 Writer 的連結更新值，兩個來源不一致。

## 4. 沒有驗證的事（彙整）

需要伺服器或真實 model 才能驗證：

- 頁大小與事實數的關係，`page_target` 與 `page_max` 的合適值。
- 伺服器 VLM 在擷圖與圖表上的準確率，`max_pixels` 的設定。
- 加上估讀值規則後被拒收的事實比例。
- Cluster 的每來源上限 N、合併門檻、候選數 k、重整門檻。
- 第二層核對（數值對但關係錯）的準確度與成本。
- 長截圖的片高與重疊比例。RapidOCR 對長圖的縮放。
- LibreOffice 是否執行 macro、是否重算 `.xls`、逾時後是否留下程序。
- `resvg_py` 的 wheel 能否在伺服器安裝。
- 伺服器的記憶體、expat 版本。

需要 Excel 或真實檔案才能驗證：

- Excel 對 41 個 number format 的實際顯示。
- openpyxl 讀 Excel 產生的註解時是否含作者前綴。
- 真實檔案的編碼分布、清單與報表的比例、md 的方言。

本次重跑沒有涵蓋：

- `a/e2_compare_formatters.py`（要另外安裝 ssf、babel 2.12.1、q2numfmt）。
- `b/tok_exp.py`（要 tokenizer 檔與 `tokenizers` 套件）。
- E1 的 LibreOffice 轉檔、E5 的 10 萬與 30 萬列、`e1b_edges.xlsx` 與 `e6_types.xlsx` 的內嵌指令。
- 報告 B 的 chardet 7.4.3 與 charset-normalizer 3.3.2（在另一個 conda 環境）。
