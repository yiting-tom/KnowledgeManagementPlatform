# extract-conformance Specification

## Purpose
TBD - created by archiving change extract-shared-types. Update Purpose after archive.
## Requirements
### Requirement: 與格式無關的合格檢查
專案 SHALL 提供一組合格檢查，輸入一個資料管理 project 的 Extract 輸出，回傳違反清單。任何格式的 Extract plugin 的輸出都 SHALL 通過。檢查項目至少包含：共用 node 通過 schema 且 payload 不含位置；每筆 node 有來源位置；`origin` 與 lineage 相符；文字不為空；同一容器內沒有內容與位置都相同的重複 node；表格的儲存格不重疊且不超出列欄數；圖片可解碼且長寬比與其範圍框相符；關係與衍生 node 所指的對象存在；每個容器有一筆容器 record。

#### Scenario: 合格的輸出
- **WHEN** 對樣本簡報的 Extract 輸出執行合格檢查
- **THEN** 違反清單為空

#### Scenario: 圖片未套用裁切
- **WHEN** 一筆圖片 node 的影像長寬比與它在頁面上的範圍框明顯不符
- **THEN** 違反清單指出該筆 node

#### Scenario: 位置寫進了 payload
- **WHEN** 一筆共用 node 的 payload 含容器序號
- **THEN** 違反清單指出該筆 node

### Requirement: 每種格式附陷阱樣本
每種格式的解析 plugin SHALL 附一份合成的陷阱樣本與預期結果，逐項列出該格式中「原生結構與畫面不一致」的情況：每一項註明必須出現的文字、不得出現的文字，以及預期的檢查結果。陷阱樣本 MUST 是合成的。

#### Scenario: pptx 的陷阱樣本
- **WHEN** 以 pptx 的 Extract plugin 處理 `sample-03.pptx`
- **THEN** 預期結果中每一項「必須出現」的文字都在輸出中，每一項「不得出現」的文字都不在輸出與檢查結果中，且預期的檢查結果都存在

#### Scenario: 樣本可重新產生
- **WHEN** 執行樣本的產生腳本
- **THEN** 產出與已提交的樣本內容相同的檔案

