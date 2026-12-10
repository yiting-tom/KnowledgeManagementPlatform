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

#### Scenario: PDF 的陷阱樣本
- **WHEN** 以 PDF 的 Extract plugin 處理 `sample-pdf-01.pdf` 與它的掃描版
- **THEN** 預期結果中的文字、角色、閱讀順序、表格、圖片、頁首頁尾都相符，`traps.invisible` 的文字不在輸出中，`traps.visible` 的文字在輸出中

#### Scenario: 樣本可重新產生
- **WHEN** 執行樣本的產生腳本
- **THEN** 產出與已提交的樣本內容相同的檔案

### Requirement: 逐項答案集
每份合成樣本 SHALL 有一份與產生器並列的逐項答案（`samples/<樣本>.extract.json`），列出 Extract 應產出的每段原生文字、每張原生表格的每一格與底色、每個圖表的資料點、作者保留的內容、每張圖片的位置、類型與圖上的字、標記、版面關係與整頁關係。已經在 `expected.json` 或其他比對腳本中的答案 SHALL 直接引用，MUST NOT 另抄一份。答案檔中的原生文字與儲存格 SHALL 能在樣本檔中找到，圖上的字 SHALL 能在產生器的原始碼中找到。

#### Scenario: 產生器改了內容
- **WHEN** 產生器改掉一段文字並重新產生樣本，答案檔沒有跟著改
- **THEN** 答案集的單元測試失敗，指出那段文字

#### Scenario: 不重抄既有答案
- **WHEN** 比對 sample-03 的陷阱與標記
- **THEN** 答案取自 `sample-03.expected.json`

### Requirement: 逐項比對工具
專案 SHALL 提供一個只跑 Extract 的比對工具，對每份樣本、每一類輸出（文字、作者保留的內容、陷阱、原生表格、底色、貼圖表格、圖表、圖片、圖片類型、OCR、標記、版面關係、整頁關係、圖片描述）報告正確數、應有數、多出數，並逐筆列出不符與多出。結果 SHALL 存成 JSON，並可以不重跑而重新比對、與另一次的結果對照。程式產生的內容 SHALL 精確比對；model 產生的內容 SHALL 以可判定的規則檢查，MUST NOT 由另一個 model 判定。

#### Scenario: 原生表格錯一格
- **WHEN** 一張原生表格有一格的文字與答案不同
- **THEN** 表格類的正確數比應有數少 1，不符清單列出該格的位置、應有與實際的文字

#### Scenario: 多出的文字
- **WHEN** 答案列全了某份樣本的原生文字，Extract 卻多產出一段畫布外的文字
- **THEN** 文字類的多出數為 1，並列出該段文字

#### Scenario: 圖片描述漏了數字
- **WHEN** 一個圖片內容的事實含有數字 92，而同頁圖片的描述中沒有 92
- **THEN** 圖片描述類記為缺，不符清單列出該事實與缺的 92

#### Scenario: 改動前後對照
- **WHEN** 以兩個 label 各跑一次
- **THEN** 兩份 JSON 的同一類可以直接比較，工具可列出合計的差異

