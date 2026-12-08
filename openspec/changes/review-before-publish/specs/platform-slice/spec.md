## ADDED Requirements

### Requirement: 發佈分為候選與定稿
平台 SHALL 可以先產生候選版本：不可變，`current` 指標不動，只能經審核用的 grant 讀取。定稿 SHALL 套用 reviewed view 與審核政策、產生正式的版本並移動 `current`。既有的一步發佈 SHALL 等同候選後立即定稿。

#### Scenario: 候選版本對一般取用者不可見
- **WHEN** 產生候選版本後，有一般 grant 的調取 project 查詢該 artifact
- **THEN** 得到的是先前的 `current` 版本的內容

#### Scenario: 定稿後才對外
- **WHEN** 候選版本定稿
- **THEN** `current` 指向新的版本，一般的查詢得到新的內容

### Requirement: Envelope 的審核狀態反映實際情況
Access layer 回傳的每個項目的 `review` SHALL 是該項目依據的單元在 reviewed view 中的狀態；依據多個單元時取最低者。

#### Scenario: 核准過的項目
- **WHEN** 一個項目依據的單元已被核准
- **THEN** 該項目的 `review` 為 `human-reviewed`

#### Scenario: 只要人工審核過的內容
- **WHEN** 查詢時指定只要 `human-reviewed`
- **THEN** 結果不含 `auto-passed` 的項目
