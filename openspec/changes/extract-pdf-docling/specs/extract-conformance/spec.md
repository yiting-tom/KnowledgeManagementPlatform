## MODIFIED Requirements

### Requirement: 每種格式附陷阱樣本
每種格式的解析 plugin SHALL 附一份合成的陷阱樣本與預期結果，逐項列出該格式中「原生結構與畫面不一致」的情況：每一項註明必須出現的文字、不得出現的文字，以及預期的檢查結果。陷阱樣本 MUST 是合成的。

#### Scenario: pptx 的陷阱樣本
- **WHEN** 以 pptx 的 Extract plugin 處理 `sample-03.pptx`
- **THEN** 預期結果中每一項「必須出現」的文字都在輸出中，每一項「不得出現」的文字都不在輸出與檢查結果中，且預期的檢查結果都存在

#### Scenario: PDF 的陷阱樣本
- **WHEN** 以 PDF 的 Extract plugin 處理 `sample-pdf-01.pdf` 與它的掃描版
- **THEN** 預期結果中的文字、角色、閱讀順序、表格、圖片、頁首頁尾都相符，`traps.invisible` 的文字不在輸出中，`traps.visible` 的文字在輸出中

#### Scenario: 樣本可重新產生
- **WHEN** 執行樣本的產生腳本
- **THEN** 產出與已提交的樣本內容相同的檔案
