# extract-table-image Specification

## Purpose
TBD - created by archiving change recognize-table-images. Update Purpose after archive.
## Requirements
### Requirement: 圖片中的表格由辨識引擎還原
Extract SHALL 提供一個確定性的 plugin，把被分類為表格的圖片交給表格辨識引擎，為圖片中的每一張表產出一筆 `core/node.table`，`origin` 為 `ocr`，support 指向該圖片。此 plugin MUST NOT 呼叫生成式 model。

#### Scenario: 表格的截圖
- **WHEN** 投影片上貼了一張 6 列 4 欄的表格截圖
- **THEN** 產出一筆 6 列 4 欄的表格，每格的文字是 OCR 讀到的文字

#### Scenario: 合併儲存格
- **WHEN** 截圖中的表頭有一格橫跨兩欄
- **THEN** 該格只出現一次，帶 `colspan: 2`

#### Scenario: 一張圖片有兩張表
- **WHEN** 一張圖片中上下排了兩張表
- **THEN** 產出兩筆表格，各自的位置落在圖片的對應範圍

#### Scenario: 輸入沒變時略過
- **WHEN** 圖片與設定都沒有改變，重跑 pipeline
- **THEN** 此 plugin 不執行

### Requirement: 底色取自影像
表格辨識 SHALL 從影像取得每一格的底色。重複出現的裝飾性配色（表頭、隔列變色）SHALL NOT 逐格輸出，判定規則與原生表格相同。

#### Scenario: 截圖中有一格標紅
- **WHEN** 截圖的表格隔列變色，其中一格另外填成紅色
- **THEN** 只有那一格帶有底色

### Requirement: OCR 讀到的文字不得遺漏
落在表格範圍內的 OCR 文字行 SHALL 都出現在某一格。有遺漏時 SHALL 留下 warning。引擎沒有找到表格時 SHALL 留下 warning，且不產出表格。

#### Scenario: 引擎漏了一列
- **WHEN** OCR 在表格範圍內讀到的一行文字不在任何一格
- **THEN** 表格仍產出，並有一筆 `table_ocr_not_covered` 的 warning

#### Scenario: 找不到表格
- **WHEN** 圖片被分類為表格，但引擎回傳沒有表格
- **THEN** 不產出表格，留下一筆 `table_not_read` 的 warning

### Requirement: 表格範圍不含表格外的內容
表格辨識 SHALL 只把屬於表格的列納入表格。表格上方或下方的內容（導覽列、工具列、篩選條件、標題、卡片），其文字不延續表格的欄位對齊或列距時，SHALL NOT 成為表格的列、欄或合併格。判斷 MUST 只依影像上文字的位置與間距，不針對特定來源的畫面。

#### Scenario: 網頁截圖的導覽列與篩選條件
- **WHEN** 截圖上方有深色導覽列與一行「Tool: … | Range: …」的篩選條件，下面是只有列間橫線的表
- **THEN** 表格的第 0 列是表頭，列數與欄數與畫面上的表相同，沒有跨欄的合併格

#### Scenario: 表格上方的 KPI 卡片
- **WHEN** 表格上方有一排數字卡片，與表格的間距比表格的列距寬
- **THEN** 卡片的文字不出現在表格中

#### Scenario: 兩層表頭
- **WHEN** 表頭的上層有一格置中橫跨兩欄
- **THEN** 該列仍是表格的第 0 列，帶 `colspan: 2`

#### Scenario: 範圍原本就正確
- **WHEN** 表格上方是標題、下方是註腳，版面模型框出的範圍只含表格
- **THEN** 輸出與加入這項處理之前相同

### Requirement: 只有一欄的不算表格
表格辨識 SHALL NOT 回傳只有一欄的表格。

#### Scenario: 資訊卡
- **WHEN** 畫面旁邊有一張上下排列標籤與數字的資訊卡，被版面模型認成表格
- **THEN** 回傳的表格清單不含它

### Requirement: 後處理改變時引擎名稱跟著改變
表格辨識的後處理改變時，表格引擎的名稱 SHALL 改變，使 gateway 不回傳以舊處理方式得到的快取結果；使用它的 plugin SHALL 同時改用新名稱。

#### Scenario: 已處理過的圖片
- **WHEN** 服務更新後，再處理一張之前辨識過的表格圖片
- **THEN** gateway 以新的引擎名稱查快取，沒有命中，服務重新辨識

