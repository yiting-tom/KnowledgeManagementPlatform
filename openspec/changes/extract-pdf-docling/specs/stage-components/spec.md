## ADDED Requirements

### Requirement: Plugin 可宣告處理的來源格式
Manifest SHALL 可選填 `formats`：小寫的來源副檔名清單。以文件為處理單位、宣告了 `formats` 的 plugin，對來源副檔名不在清單中的文件 SHALL 沒有任何輸入，因此不執行，狀態為 ok。沒有宣告 `formats` 的 plugin SHALL 照舊處理所有文件。

#### Scenario: PDF 不交給 pptx 的 plugin
- **WHEN** 上傳一份 PDF，`core.extract.render` 與 `core.extract.pptx` 宣告 `formats: ["pptx"]`
- **THEN** 這兩個 plugin 對這份文件不執行，沒有失敗紀錄，下游照常處理這份文件

#### Scenario: 同一 project 有兩種格式
- **WHEN** 一個 project 有一份 pptx 與一份 PDF
- **THEN** pptx 只由宣告 `pptx` 的 plugin 解析，PDF 只由宣告 `pdf` 的 plugin 解析，兩份的共用層 record 都交給下游

#### Scenario: 沒有宣告的 plugin
- **WHEN** `core.extract.ocr` 沒有宣告 `formats`
- **THEN** 它處理兩種格式的文件
