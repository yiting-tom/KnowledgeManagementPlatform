## ADDED Requirements

### Requirement: 階段與處理單位對應到 asset 與分割
`kmp-dagster` SHALL 提供一份 Dagster 定義，其中 Extract、Densify、Cluster、Synthesize、Compose 各為一個 asset，上游為前一個階段；Acquire SHALL 以不由 Dagster 執行的外部 asset 呈現。這些 asset SHALL 共用一個動態分割，分割鍵為 `<project>/<處理單位>`。定義 MUST NOT 因 project 或 plugin 的增減而需要修改或重新部署。

#### Scenario: 載入定義
- **WHEN** 載入 `kmp_dagster` 的定義
- **THEN** 有六個 asset，名稱與 `pipeline.STAGES` 相同，五個可執行的 asset 共用同一個動態分割，且定義通過 Dagster 的檢查

#### Scenario: 安裝新 plugin
- **WHEN** 在 `plugins/` 新增一個 plugin 後重新啟動
- **THEN** 不修改 `kmp-dagster` 的程式，新 plugin 就在它所屬階段的執行中被執行

### Requirement: 一次執行處理一個階段的一個處理單位
`pipeline.run_stage(project, stage, unit)` SHALL 執行這個階段對這個處理單位所有待處理的 plugin，順序與提交方式和 `driver.run_pipeline` 相同，直到這個階段對這個單位沒有可執行的項目為止；回傳值 SHALL 只含 plugin 名稱、狀態與筆數。asset 的執行 SHALL 呼叫它，並把每個 plugin 的狀態與筆數記為 metadata。

#### Scenario: 與迴圈驅動的結果相同
- **WHEN** 同一份輸入、相同的 model 回覆，一個 project 由 `driver.run_pipeline` 跑完，另一個 project 由 sensor 與 asset 執行跑到沒有待處理項目
- **THEN** 兩個 project 各階段的 record 數量、類型與 payload 相同

#### Scenario: 只重跑一格
- **WHEN** 對一個已完成的階段與處理單位再執行一次，輸入與設定都沒變
- **THEN** 沒有 plugin 被執行，執行成功，metadata 顯示執行數為 0

### Requirement: 輸入有變時由 sensor 觸發
每個可執行的階段 SHALL 有一個 sensor。`pipeline.pending_stages(project)` SHALL 回傳可以立刻執行的（階段, 處理單位, 記號），記號由該階段對該單位可執行的 plugin 的輸入指紋算出。sensor SHALL 對所有 data project 取得屬於自己階段的項目，登記尚未存在的分割，並各觸發一次執行，以記號作為 run key，使同樣的輸入不被重複觸發。上游階段有非選用 plugin 未完成的處理單位 MUST NOT 被觸發。

#### Scenario: 新文件
- **WHEN** 一個 project 上傳一份新文件後，Extract 的 sensor 執行一次
- **THEN** 該文件的分割被登記，且有一個針對它的 Extract 執行請求

#### Scenario: 執行中不重複觸發
- **WHEN** sensor 連續執行兩次，期間平台的狀態沒有變化
- **THEN** 兩次的 run key 相同

#### Scenario: 上游完成後觸發下游
- **WHEN** 一份文件的 Extract 執行完成並提交後，Densify 的 sensor 執行一次
- **THEN** 有一個針對該文件的 Densify 執行請求；在 Extract 完成之前沒有

#### Scenario: 沒有變化
- **WHEN** 所有處理單位都已完成，sensor 執行一次
- **THEN** 沒有執行請求

### Requirement: 失敗的呈現
非選用的 plugin 在一個處理單位失敗時，該次 Dagster 執行 SHALL 標為失敗，其他處理單位的執行不受影響；該單位下游的階段 MUST NOT 被觸發。選用的 plugin 失敗時，執行 SHALL 成功，失敗 SHALL 記在 metadata。系統 MUST NOT 自動重試；以同樣輸入失敗的單位 SHALL 等人從介面重跑，或等輸入、設定改變。

#### Scenario: 非選用的 plugin 失敗
- **WHEN** 兩份文件中有一份讓一個非選用的 Extract plugin 丟出例外
- **THEN** 該文件的 Extract 執行為失敗，另一份成功；失敗那份沒有 Densify 的執行請求，sensor 也不再為它觸發 Extract

#### Scenario: 選用的 plugin 失敗
- **WHEN** 一個選用的 plugin 對一份文件丟出例外
- **THEN** 該次執行成功，metadata 顯示該 plugin 失敗，下游照常被觸發

### Requirement: Dagster 不保存內容
Dagster 的 metadata、事件紀錄與執行時輸出的訊息 MUST 只含 project 名稱、階段、處理單位 id、plugin 名稱、狀態與筆數，MUST NOT 含 record 的 payload、來源檔案的內容、提示詞或 model 的回覆。例外訊息 SHALL 只取例外的類別與處理單位，不取訊息本文。

#### Scenario: 事件紀錄沒有內容
- **WHEN** 以含已知字串的樣本跑完所有階段，其中一個 plugin 丟出訊息中含樣本文字的例外
- **THEN** 該 Dagster instance 的事件紀錄與 metadata 中找不到這些已知字串

### Requirement: 本機啟動與同時執行數
系統 SHALL 能以一個指令在本機啟動 Dagster 的介面與 sensor，連到既有的平台儲存；同時進行的執行數 SHALL 由設定限制，預設值 SHALL 使同時對外的呼叫數不超過單一行程 `KMP_WORKERS` 的兩倍。

#### Scenario: 介面上看到狀態
- **WHEN** 依 `README.md` 的指令啟動、上傳一份樣本並開啟 sensor
- **THEN** 介面上各階段對該文件的分割依序變為已完成，Compose 完成後可以由平台查詢到內容
