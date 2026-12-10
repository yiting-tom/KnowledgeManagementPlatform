# stage-components Specification

## Purpose
TBD - created by archiving change extract-components. Update Purpose after archive.
## Requirements
### Requirement: 同階段 plugin 以 type 串接
同一階段可安裝多個 plugin。Plugin 的輸入 SHALL 為上游階段的現行輸出，加上同階段其他 plugin 的現行輸出中符合其 `input_types` 的 record；plugin MUST NOT 讀到自己的輸出。框架 SHALL 依 type 的相符關係決定同階段內的執行順序，不需另外的流程定義。不同 plugin 之間的相符關係 MUST NOT 形成循環。Plugin 的 `input_types` 與它自己的 `output_types` 相符不算循環。

#### Scenario: 下游部件讀到上游部件的產出
- **WHEN** 同一階段中甲的 `output_types` 含 `core/node.picture@0`，乙的 `input_types` 含 `core/node.picture@0`
- **THEN** 乙在甲之後執行，且乙的 `inputs` 含甲對該處理單位產出的 picture record

#### Scenario: 循環被拒絕
- **WHEN** 安裝的 plugin 使同一階段內不同 plugin 之間的 type 相符關係形成循環
- **THEN** 安裝失敗，訊息指出形成循環的 plugin 名稱

#### Scenario: 讀寫同一個 type
- **WHEN** 甲輸出 `core/node.structure@0`，乙的 `input_types` 與 `output_types` 都含 `core/node.structure@0`
- **THEN** 安裝成功，乙在甲之後執行，乙的輸入含甲的 structure record 而不含乙自己的

### Requirement: 每個 plugin 各自記錄、略過與提交
框架 SHALL 以（plugin, 處理單位）為單位記錄輸入指紋、狀態與 checks，並以此判斷是否需要執行。輸入指紋 SHALL 包含 plugin 的版本與生效設定的雜湊。提交 SHALL 是原子的，範圍為一個 plugin 在一個處理單位的輸出。

#### Scenario: 升級一個部件只重跑它與它的下游
- **WHEN** 一份文件已處理完成，之後只有 OCR plugin 的版本改變
- **THEN** 待處理清單含 OCR plugin 與讀取其產出的 plugin，不含解析與頁面轉圖

#### Scenario: 輸入與設定都沒變時不執行
- **WHEN** 對已處理完成的 project 再次查詢待處理清單
- **THEN** 清單為空

### Requirement: 上游階段未完成時下游不執行
處理單位在上游階段尚有待處理或失敗的非選用 plugin 時，框架 MUST NOT 執行下游階段對該單位的 plugin。選用 plugin 失敗或被關閉 MUST NOT 阻擋下游。

#### Scenario: 解析失敗
- **WHEN** 一份文件的解析 plugin 失敗
- **THEN** 該文件的 Densify 不執行，其他文件不受影響

#### Scenario: 選用部件失敗
- **WHEN** 一份文件的整頁解讀失敗，其餘 Extract plugin 成功
- **THEN** 該文件的 Densify 照常執行

### Requirement: 選用部件
manifest 宣告 `optional: true` 的 plugin 才能由 project 的設定關閉。被關閉的 plugin SHALL 不執行，且其既有輸出 SHALL 不再是現行輸出。

#### Scenario: 關閉非選用部件
- **WHEN** project 的設定試圖關閉 `optional` 不為 true 的 plugin
- **THEN** 設定被拒絕

### Requirement: 可依 plugin 檢視產物
檢視指令 SHALL 能依 plugin 篩選某個 project 的 record 與最近一次執行的狀態與 checks。

#### Scenario: 檢視 OCR 的產出
- **WHEN** 以 plugin 名稱 `core.extract.ocr` 執行檢視指令
- **THEN** 只列出該 plugin 產出的 record，以及它在各處理單位的狀態與 checks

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

