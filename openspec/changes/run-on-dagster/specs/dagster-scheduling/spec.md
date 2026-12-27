## ADDED Requirements

### Requirement: Plugin 與處理單位對應到 asset 與分割
`kmp-dagster` SHALL 在載入時依平台目前的 plugin（`plugins/` 下的內建 plugin 與已註冊的服務）產生 Dagster 定義：每個 plugin 一個 asset，key 為 `[<階段>, <plugin 名稱的 . 換成 _>]`；Acquire SHALL 以不由 Dagster 執行的外部 asset 呈現。這些 asset SHALL 共用一個動態分割，分割鍵為 `<project>/<處理單位>`。定義 MUST NOT 因 project、plugin 或服務的增減而需要修改 `kmp-dagster` 的程式。

#### Scenario: 載入定義
- **WHEN** 只有內建 plugin 時載入 `kmp_dagster` 的定義
- **THEN** 每個內建 plugin 各有一個 asset，另有 Acquire 的外部 asset；可執行的 asset 共用同一個動態分割，且定義通過 Dagster 的檢查

#### Scenario: 同階段的上下游
- **WHEN** 載入定義
- **THEN** 讀其他 plugin 輸出的 plugin，其 asset 的上游含那些 plugin 的 asset（例如 `core.extract.ocr` 在 `core.extract.render` 之後）

### Requirement: 一次執行處理一個 plugin 的一個處理單位
asset 的執行 SHALL 呼叫 `pipeline.run_unit(project, plugin, unit)`，並把狀態、輸出筆數與檢查筆數記為 metadata。內建 plugin SHALL 在執行的行程內執行；服務型 plugin SHALL 由平台呼叫其服務。

#### Scenario: 與迴圈驅動的結果相同
- **WHEN** 同一份輸入、相同的 model 回覆，一個 project 由 `driver.run_pipeline` 跑完，另一個 project 由 sensor 與 asset 執行跑到沒有待處理項目
- **THEN** 兩個 project 各階段的 record 數量、類型與 payload 相同

#### Scenario: 只重跑一格
- **WHEN** 對一個已完成的 plugin 與處理單位再執行一次，輸入與設定都沒變
- **THEN** 該 plugin 照常執行並提交，record 的 id 與 payload 不變，執行成功

### Requirement: 輸入有變時由 sensor 觸發
`pipeline.pending_runs(project)` SHALL 回傳 `plan` 中狀態為 `pending` 的（plugin, 處理單位, 記號），記號為該項目的輸入指紋。一個 sensor SHALL 對所有 data project 取得這些項目，登記尚未存在的分割，並對每一項觸發一次只選該 plugin 的 asset 的執行，以 `<asset>:<分割鍵>:<記號>` 為 run key；該處理單位執行過時，run key SHALL 另含它上一次執行的時間（D256）。服務狀態不是在線時 SHALL NOT 觸發它的項目。上游階段有非選用 plugin 未完成的處理單位 MUST NOT 被觸發。

#### Scenario: 新文件
- **WHEN** 一個 project 上傳一份新文件後，sensor 執行一次
- **THEN** 該文件的分割被登記，且 Extract 中沒有同階段上游的 plugin 各有一個針對它的執行請求

#### Scenario: 執行中不重複觸發
- **WHEN** sensor 連續執行兩次，期間平台的狀態沒有變化
- **THEN** 兩次的 run key 相同

#### Scenario: 輸入回到更早的一次
- **WHEN** 移除剛加入的來源，使 project 層的輸入和加入之前相同
- **THEN** 該處理單位的 run key 和之前的都不同，Dagster 會執行它

#### Scenario: 上游完成後觸發下游
- **WHEN** 一份文件的 `core.extract.render` 執行完成並提交後，sensor 執行一次
- **THEN** 有一個針對該文件的 `core.extract.ocr` 執行請求；在 render 完成之前沒有

#### Scenario: 沒有變化
- **WHEN** 所有處理單位都已完成，sensor 執行一次
- **THEN** 沒有執行請求

### Requirement: 服務的監控與恢復
一個健康檢查 sensor SHALL 定時對每個已註冊的服務呼叫 `pipeline.check_service`，MUST NOT 發起執行；有服務不在線或 manifest 已變時，SHALL 在該次 sensor 的紀錄中列出服務名稱與狀態。服務連不上而使執行沒有提交時（平台同時把服務的狀態設為不在線），服務恢復在線後 sensor SHALL 再觸發一次該項目，不需人工重跑；這 SHALL 在健康檢查從未看到服務不在線時同樣成立。服務太慢、服務使用的 model 斷線，以及內建 plugin 使用的服務斷線時，sensor SHALL 在第 1 次之後至少等 10 分鐘、第 2 次之後至少等 60 分鐘再觸發（D256）。同一項目以同一指紋斷線或太慢滿 3 次後，sensor SHALL NOT 再為它回報，由人在介面重跑；該項目 SHALL 仍為待處理（D253）。

#### Scenario: 服務停止
- **WHEN** 一個已註冊的服務停止後，健康檢查 sensor 執行一次
- **THEN** 該 sensor 的紀錄列出這個服務為 `down`；觸發用的 sensor 不再為它回報執行請求

#### Scenario: 服務恢復
- **WHEN** 一個服務在處理單位執行中停止（該執行失敗、沒有提交），之後重新啟動並經健康檢查變為在線
- **THEN** 觸發用的 sensor 為該處理單位回報一個新的 run key，執行後提交

#### Scenario: 健康檢查沒看到中斷
- **WHEN** 服務在一次執行中斷線後立刻自行重啟，前後的健康檢查都連得上
- **THEN** 該執行沒有提交；下一次健康檢查之後，觸發用的 sensor 為該處理單位回報一個新的 run key

#### Scenario: 每次都使服務中斷的輸入
- **WHEN** 某份文件每次送到服務都使服務中斷後重啟
- **THEN** 該處理單位最多被觸發 3 次，第 3 次後 sensor 不再為它回報執行請求；該單位仍為待處理，由人重跑

#### Scenario: 內建 plugin 的服務長時間中斷
- **WHEN** LLM 服務中斷，一個內建 plugin 的處理單位沒有完成
- **THEN** 10 分鐘內 sensor 不為它回報執行請求，之後回報一個新的 run key。滿 3 次後不再回報，該單位仍為待處理

#### Scenario: 太慢的服務
- **WHEN** 服務一直在線，但處理一份文件每次都超過註冊的逾時
- **THEN** 該處理單位最多被觸發 3 次，每次之間照上述間隔等待

### Requirement: 註冊後重新載入定義
`kmp_dagster` 的註冊與移除指令 SHALL 先完成平台的註冊或移除，再重新載入 Dagster 的 code location，使服務的 asset 出現或消失，不需要修改程式或重新部署。服務只換建置時 MUST NOT 需要重新載入。

#### Scenario: 註冊一個服務
- **WHEN** 以指令註冊一個服務
- **THEN** 重新載入後定義中有該服務的 asset，且 sensor 為它所屬 project 的待處理文件回報執行請求

#### Scenario: 服務換了建置
- **WHEN** 已註冊的服務換了建置、健康檢查更新了註冊
- **THEN** 不重新載入，sensor 為該服務所有已完成的處理單位以新的 run key 回報執行請求

### Requirement: 失敗的呈現
Plugin 在一個處理單位的狀態不是 ok 時，該次 Dagster 執行 SHALL 標為失敗，其他執行不受影響。是否觸發下游 SHALL 只依平台的 `plan`：非選用的 plugin 失敗時該單位下游的階段 MUST NOT 被觸發；選用的 plugin 失敗不擋下游。系統 MUST NOT 自動重試以同樣輸入失敗的單位；它們 SHALL 等人從介面重跑，或等輸入、設定、建置改變。

#### Scenario: 非選用的 plugin 失敗
- **WHEN** 兩份文件中有一份讓一個非選用的 Extract plugin 丟出例外
- **THEN** 該文件在該 plugin 的執行為失敗，另一份成功；失敗那份沒有 Densify 的執行請求，sensor 也不再為它觸發該 plugin

#### Scenario: 選用的 plugin 失敗
- **WHEN** 一個選用的 plugin 對一份文件丟出例外
- **THEN** 該次執行為失敗，下游照常被觸發

### Requirement: Dagster 不保存內容
Dagster 的 metadata、事件紀錄與執行時輸出的訊息 MUST 只含 project 名稱、plugin 名稱、處理單位 id、服務名稱、狀態、check 的 code 與筆數，MUST NOT 含 record 的 payload、來源檔案的內容、提示詞或 model 的回覆。例外訊息 SHALL 只取例外的類別或平台定義的原因，不取訊息本文。

#### Scenario: 事件紀錄沒有內容
- **WHEN** 以含已知字串的樣本跑完 Extract，其中一個 plugin 丟出訊息中含樣本文字的例外
- **THEN** 該 Dagster instance 的事件紀錄與 metadata 中找不到這些已知字串

### Requirement: 本機啟動與同時執行數
系統 SHALL 能以一個指令在本機啟動 Dagster 的介面與 sensor，連到既有的平台儲存；同時進行的執行數 SHALL 由設定限制，預設值 SHALL 使內建 plugin 同時對外的呼叫數不超過單一行程 `KMP_WORKERS` 的兩倍。

#### Scenario: 介面上看到狀態
- **WHEN** 依 `README.md` 的指令啟動、上傳一份樣本並開啟 sensor
- **THEN** 介面上 Extract 各 plugin 對該文件的分割依序變為已完成，完成後可以由平台查詢到 Extract 的 record
