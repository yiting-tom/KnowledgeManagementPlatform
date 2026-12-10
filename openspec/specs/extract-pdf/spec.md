# extract-pdf Specification

## Purpose
TBD - created by archiving change extract-pdf-docling. Update Purpose after archive.
## Requirements
### Requirement: PDF 產出共用層的紀錄
Extract SHALL 提供一個確定性的 plugin，讀來源 PDF，只產出共用層的 type：每頁一筆 `core/node.page_image` 與一筆 `core/node.container`（`kind: page`），以及頁面上的 `core/node.text`、`core/node.table`、`core/node.picture`。它 MUST NOT 輸出格式專屬的 type，也 MUST NOT 呼叫生成式 model。每筆的 support 指向來源，locator 帶頁碼、`kind: page`、範圍框、閱讀順序與 anchor。

#### Scenario: 每頁的容器與影像
- **WHEN** 處理一份 5 頁的 PDF
- **THEN** 產出 5 筆 `page_image` 與 5 筆 `container`，頁碼 1 到 5

#### Scenario: 下游不必修改
- **WHEN** PDF 的 Extract 完成後，圖片分類、圖片描述、OCR、整頁解讀與 Densify 照常執行
- **THEN** 這些 plugin 的版本與程式都沒有改變，且沒有因輸入而失敗

#### Scenario: 通過合格檢查
- **WHEN** 以 `tests/conformance/extract.py` 檢查 PDF 的 Extract 輸出
- **THEN** 沒有違反項目

### Requirement: 文字依閱讀順序並帶角色
文字 SHALL 依讀者的閱讀順序排列（locator 的 `order`），並帶角色：標題、段落、清單項目（含巢狀層級）、圖說、註腳、頁首、頁尾。取自文字層的文字 `origin` 為 `native`。

#### Scenario: 雙欄版面
- **WHEN** 一頁的內文排成左右兩欄
- **THEN** 左欄所有段落的 `order` 都小於右欄的段落

#### Scenario: 頁首頁尾
- **WHEN** 每頁上方有相同的頁首、下方有頁碼
- **THEN** 它們的角色為 `header`、`footer`，不併入頁單元的內文

#### Scenario: 巢狀清單
- **WHEN** 一個清單項目底下有兩個第二層項目
- **THEN** 第二層項目的 `level` 為 2，`order` 緊接在它們的上層項目之後

### Requirement: 表格以一筆 node 表達
PDF 上的表格 SHALL 各產出一筆 `core/node.table`，含列數、欄數、表頭列數、合併儲存格與每格文字；儲存格底色取自畫面，經 `kmp.tables.keep_fills` 只保留有意義的。有框線的表格 SHALL 在 locator 帶格線。跨頁的表格每頁一筆。

#### Scenario: 合併儲存格
- **WHEN** 表格的內文有一格向下跨兩列
- **THEN** 該格只出現一次，帶 `rowspan: 2`

#### Scenario: 無框線、跨兩頁的表格
- **WHEN** 一張沒有框線的 49 列表格跨兩頁，每頁重複表頭
- **THEN** 產出兩筆表格，各帶表頭，兩筆的資料列合起來是 48 列

#### Scenario: 標紅的格
- **WHEN** 表格中只有一格填成紅色
- **THEN** 只有那一格帶 `fill`，名稱為紅

### Requirement: 圖片取讀者看到的樣子
PDF 上的圖片 SHALL 從頁面轉圖依它在頁面上的範圍裁出，存成影像，`origin` 為 `native`。公式 SHALL 同樣裁成圖片，交給圖片描述。

#### Scenario: 內嵌圖片
- **WHEN** 頁面上有一張圖片與它的圖說
- **THEN** 產出一筆 `picture`，影像的長寬比與它在頁面上的範圍相符；圖說是一筆角色為 `caption` 的文字

### Requirement: 看不到的文字不產出
文字層裡有、但畫面上沒有任何像素的文字（與背景同色、被不透明的物件蓋住、隱形文字）SHALL NOT 產出，只留一筆 info `excluded_invisible`。

#### Scenario: 白色字
- **WHEN** 白底的頁面上有一段白色的文字
- **THEN** 輸出中沒有這段文字，並有一筆 `excluded_invisible`

#### Scenario: 被圖片蓋住的字
- **WHEN** 一段文字被一張不透明的圖片完全蓋住
- **THEN** 輸出中沒有這段文字

### Requirement: 沒有文字層的頁以 OCR 讀出
一頁沒有看得到的文字層，或文字層多半是無法對應的字元時，SHALL 以 OCR 讀出這一頁，產出同樣的文字、表格與圖片，文字與表格的 `origin` 為 `ocr`。

#### Scenario: 掃描檔
- **WHEN** 處理一份每頁都只有影像的 PDF
- **THEN** 產出各頁的文字與表格，`origin` 為 `ocr`，角色與閱讀順序與文字版相同

#### Scenario: 可搜尋的掃描檔
- **WHEN** 一頁是掃描影像，上面疊了一層隱形的 OCR 文字
- **THEN** 這一頁以 OCR 讀出，不使用那層隱形文字

### Requirement: 讀不到的內容留下紀錄
一頁解析失敗時 SHALL 記 warning `pdf_page_not_parsed`，該頁的頁面影像與容器照常產出，其他頁照常處理。頁面上有註解時 SHALL 記 warning `unsupported_comment`。

#### Scenario: 一頁解析失敗
- **WHEN** 文件解析服務對第 3 頁一直回傳錯誤
- **THEN** 第 3 頁仍有 `page_image` 與 `container`，並有一筆 `pdf_page_not_parsed`；其他頁的內容照常產出

#### Scenario: 頁面上有註解
- **WHEN** 一頁上有一則便利貼註解
- **THEN** 有一筆 `unsupported_comment` 指出該頁

