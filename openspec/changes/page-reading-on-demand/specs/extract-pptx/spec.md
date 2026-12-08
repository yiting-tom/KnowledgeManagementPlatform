## ADDED Requirements

### Requirement: 整頁解讀只在需要時呼叫 model
`core.extract.page` SHALL 在呼叫視覺 model 之前，只依該頁已擷取的元素與其位置、頁面影像的 OCR、頁面影像判斷是否需要整頁解讀；判斷 MUST NOT 呼叫任何 model。下列任一成立即 SHALL 解讀：頁面上有圖片或圖表；有沒有文字的圖形（整頁大小的背景除外）；有沒有接上兩個圖形的箭頭；有兩個有內容的元素左右並排；OCR 在頁面影像上讀到不屬於任何元素的文字；元素範圍以外的非背景區域超過門檻。都不成立的頁 SHALL 跳過。門檻 SHALL 可由設定調整。

#### Scenario: 純文字與原生表格
- **WHEN** 一頁只有標題、由上而下排列的文字與一張原生表格，OCR 讀到的字都在元素範圍內
- **THEN** 不呼叫視覺 model，該頁沒有整頁解讀的輸出

#### Scenario: 表格旁的說明文字
- **WHEN** 一頁的原生表格右側並排著一段說明文字
- **THEN** 該頁照常解讀

#### Scenario: 沒有成為元素的內容
- **WHEN** OCR 在頁面影像上讀到一行不在任何元素範圍內的文字
- **THEN** 該頁照常解讀

### Requirement: 跳過的頁留下紀錄
被跳過的頁 SHALL 留一筆 `info` 檢查 `page_not_read`，target 為該頁的頁面影像，detail 寫明頁碼與原因；頁面影像 SHALL 列在 `dropped`，原因寫明未解讀。

#### Scenario: 跳過一頁
- **WHEN** 一份文件有一頁被判斷為不需要解讀
- **THEN** 執行紀錄中有一筆 `page_not_read`，指向該頁的頁面影像

### Requirement: 可設定為一律解讀
設定 `always` 為 true 時，`core.extract.page` SHALL 每一頁都呼叫視覺 model，行為與輸出等同改動前。預設為 false。沒有被跳過的頁，提示詞 SHALL 與一律解讀時相同。

#### Scenario: 一律解讀
- **WHEN** project 把 `core.extract.page` 的 `always` 設為 true
- **THEN** 每一頁都呼叫一次視覺 model，沒有 `page_not_read`

#### Scenario: 沒跳過的頁輸出不變
- **WHEN** 同一份文件先以一律解讀、再以預設設定執行
- **THEN** 第二次沒跳過的頁，整頁解讀的輸出與第一次相同，model 的回覆取自快取
