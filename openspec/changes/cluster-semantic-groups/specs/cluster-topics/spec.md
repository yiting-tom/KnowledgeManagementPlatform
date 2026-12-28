## ADDED Requirements

### Requirement: 以 LLM 把單元分成群組
Cluster SHALL 提供一個 plugin，讀一個資料管理 project 的 Densify 單元，由 LLM 依語意分群。每個群組 SHALL 產出一筆 `core/relation@1`，`kind` 為 `related`，帶成員、主題名稱與範圍說明，support 指向全部成員。每個輸入的單元 SHALL 是恰好一個群組的成員。沒有主題的單元 SHALL 放進固定的群組「其他內容」。只有這個群組 MAY 只有一個成員，其他群組 SHALL 至少兩個。

#### Scenario: 跨頁講同一件事
- **WHEN** 兩頁各有一筆單元在講同一個異常的處置
- **THEN** 兩筆單元是同一筆群組 record 的成員，該 record 有主題名稱

#### Scenario: 沒有同伴的單元
- **WHEN** 一筆單元與其他單元都不屬於同一個主題
- **THEN** 它是「其他內容」的成員，即使這個群組只有它一個成員

#### Scenario: 舊的群組只剩一個成員
- **WHEN** 移除來源後，一個舊的群組只剩一個成員，而且沒有新的單元
- **THEN** 那個成員在「其他內容」，其他群組不變，沒有呼叫 model

#### Scenario: 範圍限於單一 project
- **WHEN** 兩個資料管理 project 各有內容相近的單元
- **THEN** 沒有任何群組 record 同時包含兩個 project 的單元

### Requirement: 分群的結果由程式核對
每個單元 SHALL 恰好屬於一個群組。群組的成員 SHALL 都是輸入中存在的單元，主題名稱 SHALL 在 project 內唯一。Model 的回覆不符合時 SHALL 重問一次；仍不符合的單元 SHALL 放進「其他內容」，並留下 warning。

#### Scenario: Model 把一個單元歸到兩群
- **WHEN** model 的回覆中同一個單元出現在兩個主題
- **THEN** 附上問題重問一次；仍然如此時該單元在「其他內容」，有一筆 `unit_not_grouped` 的 warning，另有一筆 `units_not_grouped` 寫出歸類失敗的筆數

#### Scenario: Model 引用不存在的主題
- **WHEN** model 把單元歸到清單上沒有的主題代號
- **THEN** 該筆歸類不被採用

### Requirement: 重跑時既有的群組保持穩定
重跑時，內容沒有改變的單元 SHALL 留在原來的群組，且 SHALL NOT 為它再呼叫 model。新增的單元 SHALL 優先歸到既有的主題。

#### Scenario: 加入一份新文件
- **WHEN** project 已分群，再上傳一份文件並重跑
- **THEN** 既有群組的主題名稱不變，model 呼叫只涉及新文件的單元

### Requirement: 提示不超過上限
分群的每一步（擬主題、合併、歸類）SHALL 分批，每批的文字不超過設定的 `batch_chars`。送出前 SHALL 估計整個提示的字數，超過 `prompt_chars` 時 SHALL NOT 送出，並留下 `prompt_too_long` 的 warning。

#### Scenario: 主題清單太長
- **WHEN** 既有的主題多到歸類的提示超過 `prompt_chars`
- **THEN** 那一批沒有送出，有一筆 `prompt_too_long` 的 warning，那些單元這次在「其他內容」，每個單元有一筆 `unit_not_grouped`，另有一筆 `units_not_grouped` 寫出歸類失敗的筆數
