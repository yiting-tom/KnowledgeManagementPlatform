## ADDED Requirements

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
