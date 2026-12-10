# parallel-execution Specification

## Purpose
TBD - created by archiving change run-units-in-parallel. Update Purpose after archive.
## Requirements
### Requirement: 同一輪的處理單位同時執行，輸出與逐一執行相同
框架 SHALL 能同時執行多個彼此不相依的（plugin, 處理單位），即 `plan()` 中同一輪狀態為 `pending` 的項目。提交 SHALL 依這些項目在 `plan()` 中的順序逐一進行，使 record 的 id、payload、lineage、產生順序與 checks 和逐一呼叫 `run_unit` 時逐筆相同。狀態為 `wait` 的項目 MUST NOT 在它等待的 plugin 提交之前執行。`run_unit` SHALL 維持可單獨呼叫。

#### Scenario: 平行與逐一的輸出相同
- **WHEN** 同一份輸入、相同的 model 回覆，分別以逐一呼叫 `run_unit` 與同時執行的方式跑完 Extract
- **THEN** 兩次的 record（不含時間）與每個處理單位的 checks、輸入指紋逐筆相同，順序也相同

#### Scenario: 下游等上游提交
- **WHEN** 乙讀甲的輸出，甲與乙對同一份文件都待處理
- **THEN** 甲這一輪的所有單位提交後，乙才執行，且乙的輸入含甲的輸出

#### Scenario: 多份文件同時處理
- **WHEN** 一個 plugin 對四份文件都待處理，並行度為 4
- **THEN** 四個單位同時執行，該輪的耗時接近一個單位的耗時

### Requirement: 一個單位失敗不影響同一輪的其他單位
Plugin 在一個處理單位丟出例外時，框架 SHALL 只把該單位記為失敗（checks 的 target 為該單位），同一輪其他單位的輸出 SHALL 照常提交。框架本身的錯誤（例如儲存連不上） SHALL 在同一輪其餘單位提交之後才丟出，且例外 SHALL 註明是哪個（plugin, 處理單位）。

#### Scenario: plugin 對一份文件失敗
- **WHEN** 同一輪三份文件中有一份讓 plugin 丟出例外
- **THEN** 該單位為 failed、checks 的 target 是它；另外兩份的 record 已提交

#### Scenario: 框架錯誤
- **WHEN** 同一輪中一個單位在框架內遇到連線錯誤
- **THEN** 其餘單位已提交，丟出的例外註明該 plugin 與處理單位

### Requirement: Plugin 內部的項目以 ctx.map 同時處理
`StageContext` SHALL 提供 `map(fn, items)`：對每個項目呼叫 `fn`，項目之間可以同時執行，回傳值 SHALL 依 `items` 的順序。任一項丟出例外時呼叫 SHALL 丟出例外。`fn` 內的 model 與 OCR 呼叫 SHALL 照常經 gateway；record 的 `producer.model` SHALL 依項目順序決定，與完成的先後無關。在 `fn` 內再呼叫 `ctx.map` SHALL 能完成（逐一執行），不得卡住。

#### Scenario: 結果依項目順序
- **WHEN** plugin 以 `ctx.map` 處理 8 張圖片，各張完成的先後不同
- **THEN** 回傳的清單第 i 項是第 i 張圖片的結果

#### Scenario: 一項失敗
- **WHEN** `ctx.map` 的其中一項丟出例外，plugin 沒有攔下
- **THEN** 該處理單位記為失敗，checks 帶例外的類別

### Requirement: 並行度可設定且有上限
並行度 SHALL 由環境變數 `KMP_WORKERS` 設定。同一行程同時執行的處理單位、`ctx.map` 同時處理的項目，以及同時對外送出的 model 與 OCR 呼叫，SHALL 都不超過這個值。

#### Scenario: 對外呼叫的上限
- **WHEN** `KMP_WORKERS` 為 4，兩個處理單位各以 `ctx.map` 處理 10 張圖片
- **THEN** 任何時刻同時進行中的 model 與 OCR 呼叫不超過 4 個

