## ADDED Requirements

### Requirement: 表格標明資料清單或報表
`core.extract.sheet` SHALL 為每張表寫入 `layout`：`list` 或 `report`。判斷 SHALL 依序：`layout_overrides`、csv 是清單、Excel 的 Table 物件是清單、有總計列是報表、其餘條件全部成立是清單。算型別比例前 SHALL 去掉 `null_words` 的值。文字寫的日期 SHALL 算日期。左右邊緣 1 到 2 欄的空表頭 SHALL 被允許。每張表 SHALL 留一筆 `table_layout` 的 info，帶判斷結果與不成立的條件。

#### Scenario: 夾小計列的表
- **WHEN** 一張表每個區段後有一列含「小計」
- **THEN** 它的 `layout` 是 `report`

#### Scenario: 含 N/A 的清單
- **WHEN** 一張 300 列的表，良率欄有 12% 是「N/A」，其餘是數字
- **THEN** 它的 `layout` 是 `list`

### Requirement: 資料清單產生表說明
`core.densify.facts` 對 `layout: list` 的表 MUST NOT 逐列產生事實。它 SHALL 產生一筆 `origin: program` 的表說明事實，內容 SHALL 包含：表名、sheet 名稱、範圍、列數、每欄的原表頭與 rdb 欄名與型別與非空值數與不同值數、數字與日期欄的 min 與 max、類別欄的前 3 個值與次數、3 列樣本、number format、截斷的說明。`layout: report` 的表 SHALL 照現有規則逐列產生事實。

#### Scenario: 3,000 列的清單
- **WHEN** 一個 csv 有 3,000 列資料
- **THEN** Densify 對它只產生一筆表說明，說明含每個數字欄的 min 與 max

### Requirement: 長文字欄逐列產生事實
清單中平均長度超過 `long_text_chars` 的欄 SHALL 和該列的鍵欄一起逐列產生事實，進入 Cluster 與 Synthesize。

#### Scenario: 術語表
- **WHEN** 一張清單有「術語」與「說明」兩欄，說明欄平均 60 字
- **THEN** 每一列產生一筆含術語與說明的事實

### Requirement: 資料清單寫進 rdb part
Compose SHALL 提供 `core.compose.sheets`，把頁單元裡 `layout: list` 的表轉成 `core/row@0`。寫入前每一欄 SHALL 正規化：空值字樣寫成 None，欄內有小數時整欄數字轉成 float，日期寫成 ISO 8601，數字存原始值，仍有兩種型別時整欄寫成文字並留 `column_as_text`。欄名 SHALL 由 `kmp.compose.column_names` 產生。每列 SHALL 帶固定欄 `source`、`page`、`row`（原檔的列號），support 的 `within` SHALL 指到原檔的那一列。`<project>/okf-knowledge` SHALL 包含這個 rdb part `sheets`。

#### Scenario: 整數與小數混合的欄
- **WHEN** 一欄有 1 與 0.95
- **THEN** 發佈成功，這一欄的型別是 number

#### Scenario: Agent 查詢明細
- **WHEN** Agent 以 MCP 的 `select` 查 `sheets`
- **THEN** 它拿到資料列，每列可以由 `source`、`page`、`row` 追回來源、sheet 與原檔的列

### Requirement: 每張清單有一張表卡
`core.compose.sheets` SHALL 為每張清單輸出一筆 `core/file@0` 的 Markdown 表卡，內容是表說明、3 列樣本、一個 `select` 的範例。表卡 MUST NOT 列出全部的資料列。`<project>/okf-knowledge` SHALL 包含 files part `sheet_cards`，通用 OKF Compose 的 `conversions` SHALL 包含 `sheet_cards`，MUST NOT 包含 `sheets`。

#### Scenario: 大表的表卡
- **WHEN** 一張清單有 20,000 列
- **THEN** 它的表卡只有 3 列樣本，沒有 CSV 附件
