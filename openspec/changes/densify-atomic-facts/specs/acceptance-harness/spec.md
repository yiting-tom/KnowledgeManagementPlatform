## ADDED Requirements

### Requirement: 測試 1 輸出逐題結果
測試 1 SHALL 為每一題記錄檢索取回的頁、agent 引用的頁、是否命中，並寫成檔案。通過與否的判定 SHALL 不變。

#### Scenario: 分辨沒中的原因
- **WHEN** 一題沒有命中
- **THEN** 紀錄可以看出是檢索沒有取回正確的頁，還是取回了但 agent 引用別頁

### Requirement: 陷阱樣本題組
題目檔 SHALL 包含以 `sample-03` 出題的題目。這些題目 SHALL 只記錄，不計入測試 1 的命中率。

#### Scenario: 備忘稿的題目
- **WHEN** 題目的答案只在備忘稿
- **THEN** 紀錄列出該題是否命中，測試 1 的命中率不受影響

### Requirement: 重複執行的彙整
測試框架 SHALL 提供一個指令，重複執行測試 1 指定的次數，列出每一題命中的次數。

#### Scenario: 判斷差異是否超過波動
- **WHEN** 以該指令執行 3 次
- **THEN** 輸出每題的命中次數與每次的命中率
