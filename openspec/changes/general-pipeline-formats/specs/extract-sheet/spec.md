## ADDED Requirements

### Requirement: 一個 sheet 一頁
Extract SHALL 提供一個確定性的 plugin `core.extract.sheet`，manifest 宣告 `formats: ["xlsx", "xlsm", "xls", "csv"]`。頁碼 SHALL 是 sheet 在 workbook 內的順序，從 1 起算，含隱藏與略過的 sheet。csv SHALL 是第 1 頁。每頁 SHALL 輸出一筆 `kind: sheet` 的 container 與一筆 `role: title` 的 sheet 名稱。每筆 locator 的 `label` SHALL 是「sheet「<sheet 名稱>」」，csv 的 sheet 名稱是「CSV」。plugin MUST NOT 呼叫 model，MUST NOT 讀取文件屬性。

#### Scenario: 隱藏的 sheet 不改變頁碼
- **WHEN** 一份 workbook 的第 2 個 sheet 是隱藏的
- **THEN** 第 3 個 sheet 的頁碼是 3，第 2 頁沒有內容

### Requirement: 表格的切分與表頭
Excel 的 Table 物件 SHALL 各成一張表，表頭列數取自 `headerRowCount`。其餘的 cell SHALL 以四方向的連通區塊切成表，左右並排的區塊 MUST NOT 合併。上下兩塊只隔一列空白、欄數相同、下方第一列不是全文字時 SHALL 併成一張表。沒有 Table 物件時，表頭 SHALL 依表頭帶規則判斷（最多 4 列），判斷不出時 SHALL 退回第一列並留 `header_guessed`。每張表的 locator SHALL 帶 `range`。

#### Scenario: 一個 sheet 兩張表
- **WHEN** 一個 sheet 有兩個以三列空白隔開的區塊
- **THEN** 產出兩筆 `core/node.table`，各自帶自己的 `range`

#### Scenario: 兩層表頭
- **WHEN** 表格的前兩列是合併的分類與欄名，第三列開始是數字
- **THEN** `header_rows` 是 2

### Requirement: 值與顯示的寫法
cell 的 `text` SHALL 是快取值以 `kmp.tables.show` 依 number format 產生的顯示寫法。格式依地區而變的日期 SHALL 寫成 ISO 8601。格式明確的日期與 ISO 8601 不同時 SHALL 加上括號內的 ISO 8601。序號 60 與超出範圍的日期序號 SHALL 寫原始序號並留 `date_out_of_range`。formula SHALL 存在 cell 的 `formula`，MUST NOT 出現在可讀文字。沒有快取值的 formula SHALL 讓 `text` 留空並留 `formula_without_cache`。錯誤值 SHALL 照原樣寫進 `text`。文字型的數字 MUST NOT 被轉型。

#### Scenario: 百分比
- **WHEN** 一個 cell 的值是 0.153，number format 是 `0.0%`
- **THEN** 它的 `text` 是 `15.3%`

#### Scenario: 依地區而變的日期
- **WHEN** 一個 cell 是 2026-01-05，number format 是內建 14 號
- **THEN** 它的 `text` 是 `2026-01-05`

#### Scenario: formula
- **WHEN** 一個 cell 的 formula 是 `=B2*C2`，快取值是 1.5
- **THEN** `text` 是 `1.5`，`formula` 是 `=B2*C2`，表格的 `text` 不含 `=B2*C2`

### Requirement: 隱藏的內容預設不輸出
設定 `hidden` 的預設值 SHALL 是 `exclude`。`exclude` 時，隱藏的 sheet、列、欄（含篩選隱藏的列）MUST NOT 被輸出或寫進 rdb，plugin SHALL 留 `hidden_sheet_skipped`、`hidden_rows_skipped`、`hidden_cols_skipped`，帶數量與位置，MUST NOT 帶 sheet 名稱。`include` 時，隱藏的 sheet SHALL 輸出成 `visibility: retained`、`retained_as: hidden_container`，隱藏的列與欄的 cell SHALL 帶 `hidden: true`，可讀文字 SHALL 加「（隱藏）」。

#### Scenario: 預設略過隱藏的列
- **WHEN** 第 4 列被隱藏，`hidden` 是預設值
- **THEN** 輸出沒有第 4 列，有一筆 `hidden_rows_skipped` 帶列號 4，其他列的列號不變

#### Scenario: 打開隱藏的內容
- **WHEN** `hidden` 是 `include`
- **THEN** 第 4 列的 cell 帶 `hidden: true`，可讀文字含「（隱藏）」

### Requirement: 註解與 macro
註解 SHALL 輸出成 `role: comment`、`retained_as: comment` 的文字，MUST NOT 帶作者。內文開頭等於作者清單中的名稱加冒號時，這個前綴 SHALL 被去掉。設定 `comments: exclude` 時註解 MUST NOT 被輸出。macro、macro sheet、pivot cache、資料驗證、命名範圍 MUST NOT 被輸出，有 macro 或 macro sheet 時 SHALL 留 info。

#### Scenario: 註解的作者前綴
- **WHEN** 一個註解的內文是「作者甲:\n請確認」，作者清單有「作者甲」
- **THEN** 輸出的文字是「請確認」

#### Scenario: xlsm 的 macro
- **WHEN** 上傳一份含 `vbaProject.bin` 與 XLM macro sheet 的 xlsm
- **THEN** 沒有任何 macro 被執行或輸出，有 `has_macro` 與 `macro_sheet_skipped`

### Requirement: 圖片與 chart
sheet 內的圖片 SHALL 輸出成 `core/node.picture`，locator 的 `range` SHALL 是錨定的 cell 範圍。圖片中心落在表格內時，payload 的 `cell` SHALL 帶相對的列欄與表頭。chart 與 chart sheet SHALL 輸出成 `core/node.chart`，數值先取快取。讀不到的物件 SHALL 各留一筆固定代碼的 check。

#### Scenario: 表格內的圖片
- **WHEN** 一張圖片錨定在表格的第 3 列「外觀」欄
- **THEN** picture 的 `cell` 帶這一列與「外觀」

### Requirement: 不可信輸入與上限
開檔前 SHALL 以 `kmp.safety` 檢查大小、zip 的上限、加密與 DTD，不通過時 SHALL 拒收並以固定代碼回報。開檔前 SHALL 計算 cell 數，超過 `max_cells`（預設與最大值都是 1,000,000）時 SHALL 以 `too_many_cells` 拒收。清單超過 `list_max_rows` 或表超過 `max_cols` 時，預設 SHALL 拒收，`on_limit: truncate` 時 SHALL 只讀前面，並在頁上的文字、`sheet_truncated` 的 warning、表說明三處寫明。報表超過 `report_max_rows` 時 SHALL 留 `large_report`。Strict OOXML SHALL 以 `strict_ooxml` 拒收。plugin MUST NOT 連線。

#### Scenario: zip bomb
- **WHEN** 一份 xlsx 的 part 解壓縮後超過上限
- **THEN** 處理單位為 failed，訊息含 `zip_limits`，openpyxl 沒有被呼叫

#### Scenario: cell 太多
- **WHEN** 一份 xlsx 的 `<dimension>` 宣告 600 萬個 cell
- **THEN** 處理單位為 failed，訊息含 `too_many_cells` 與上限值

### Requirement: csv
csv SHALL 以 `kmp.safety` 的編碼規則解碼，以標準函式庫串流讀取。分隔符號 SHALL 從逗號、分號、Tab、`|` 判斷，判斷不出時 SHALL 用逗號並留 `csv_dialect_guessed`。第一列 SHALL 預設是表頭，只在第一列的每個值都是數字或日期、且和下面同型時判成沒有表頭。欄數不一的列 SHALL 補空格。以 `=` 開頭的值 SHALL 照原文存成文字。

#### Scenario: 中文表頭
- **WHEN** 一份 csv 的第一列是「機台,良率」，下面是文字與數字
- **THEN** 第一列是表頭

#### Scenario: 分號分隔
- **WHEN** 上傳一份以分號分隔、cp950 編碼的 csv
- **THEN** 欄位正確切開，文字沒有亂碼

### Requirement: xls 在 plugin 內轉檔
檔頭是舊格式的 xls SHALL 以 `kmp.office` 轉成 xlsx 再處理，並留 `converted_from_legacy`。有 FILEPASS 的 xls SHALL 在轉檔前以 `encrypted`（detail `legacy_password`）拒收。轉檔失敗 SHALL 以 `conversion_failed` 拒收，逾時 SHALL 以 `conversion_timeout` 拒收。原檔 MUST NOT 被改寫。

#### Scenario: 被改名的 xlsx
- **WHEN** 一份副檔名是 xls 的檔案內容是 zip
- **THEN** 它照 xlsx 處理，不經過轉檔
