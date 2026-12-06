## ADDED Requirements

### Requirement: 解讀疊在其他元素上的標記
Extract SHALL 找出疊在或指向其他元素的標記（打勾、打叉、圈選、框、底線、箭頭、色塊），並產出 `core/node.structure`（`kind` 為 `mark`），記錄標記的種類與它標記的確切內容。被標記的文字 SHALL 是對象原生文字的一段。

#### Scenario: 圈起文字的一部分
- **WHEN** 一個橢圓圖形疊在一段文字的某個數值上
- **THEN** 產出一筆 `mark`，種類為 `circle`，`target_text` 是該數值

#### Scenario: 箭頭指向表格的一格
- **WHEN** 一個箭頭的端點落在表格的某個儲存格
- **THEN** 產出一筆 `mark`，種類為 `arrow`，並指出該儲存格的列與欄

### Requirement: 方格勾選
文字或儲存格裡有方格選項，且有標記疊在上面時，Extract SHALL 在 `mark` 中列出已勾選與未勾選的選項。方格為文字符號或另外畫的圖形時 SHALL 都適用。

#### Scenario: 文字裡的方格
- **WHEN** 文字為「□ 合格 □ 不合格」，一個勾疊在第一個方格上
- **THEN** `checked` 為「合格」，`unchecked` 為「不合格」

#### Scenario: 小貼圖的勾
- **WHEN** 打勾是一張小圖片
- **THEN** 結果與圖形的勾相同

### Requirement: 標記不得無聲消失
程式找到候選、但解讀沒有通過核對時，Extract SHALL 留下 warning 並註明所在頁面。

#### Scenario: model 回覆的文字不在原文裡
- **WHEN** model 兩次回覆的 `target_text` 都不是對象原生文字的一段
- **THEN** 不產出 `mark`，檢查結果有一筆 warning `mark_unresolved`

### Requirement: 嵌入的活頁簿
嵌入的 xlsx 活頁簿 SHALL 由程式讀出，產出 `core/node.table`，`origin` 為 `native`。

#### Scenario: 嵌入的 Excel 表格
- **WHEN** 投影片嵌入一份 xlsx
- **THEN** 產出一筆表格，儲存格的值與活頁簿顯示的範圍相同，不再有 `unsupported_embedded`

### Requirement: 貼圖的表格
被分類為表格的圖片 SHALL 另外產出一筆 `core/node.table`，`origin` 為 `model`，support 指向該圖片。OCR 讀到的數字未出現在表格中時 SHALL 留下 warning。

#### Scenario: 表格的截圖
- **WHEN** 投影片上貼了一張表格的截圖
- **THEN** 產出一筆表格，列數與欄數與截圖相符

### Requirement: 儲存格底色取自頁面影像
表格儲存格的底色 SHALL 反映頁面影像上實際顯示的顏色，包含表格樣式帶來的底色。重複出現的裝飾性配色（表頭、隔列變色）SHALL NOT 逐格輸出。

#### Scenario: 套用樣式的表格中有一格標紅
- **WHEN** 表格套用隔列變色的樣式，其中一格另外填成紅色
- **THEN** 只有那一格帶有底色，名稱為紅
