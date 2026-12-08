## MODIFIED Requirements

### Requirement: 貼圖的表格
被分類為表格的圖片 SHALL 另外產出一筆 `core/node.table`，`origin` 為 `ocr`，support 指向該圖片。表格的結構與文字 SHALL 由表格辨識引擎與 OCR 取得，MUST NOT 由生成式 model 轉寫。OCR 讀到的文字未出現在表格中時 SHALL 留下 warning。

#### Scenario: 表格的截圖
- **WHEN** 投影片上貼了一張表格的截圖
- **THEN** 產出一筆表格，列數與欄數與截圖相符，`origin` 為 `ocr`

#### Scenario: 不經視覺 model
- **WHEN** 處理一張表格的截圖
- **THEN** 產出表格的過程沒有任何生成式 model 的呼叫紀錄
