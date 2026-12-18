## ADDED Requirements

### Requirement: 每個群綜合成幾句知識
Synthesize SHALL 提供一個 plugin，讀 Cluster 的群（`core/relation@1`）與它的成員單元，每句知識產出一筆 `core/knowledge.insight@0`。種類 SHALL 只有 `summary`、`point`、`conflict`。每個群的 `summary` SHALL 至多一筆。知識的 `support` SHALL 只包含它引用的單元，`topic` SHALL 是所屬群的 `label`。

#### Scenario: 一般的群
- **WHEN** 一個群有幾筆事實
- **THEN** 產出的每一句都引用本群的事實，`topic` 是群的名稱，最多一筆 summary

#### Scenario: 不屬於任何群的單元
- **WHEN** 一筆單元不是任何群的成員
- **THEN** 它被列入捨棄清單，不出現在任何知識的 support

### Requirement: 知識由程式核對
每句知識引用的單元 SHALL 屬於同一批。陳述與說明中的數字與代號 SHALL 出自引用的單元。`conflict` SHALL 引用至少兩筆、且出處（來源、頁）不同的單元。每筆單元 SHALL 被引用或列入捨棄。不符合時 SHALL 附上問題重問一次；仍不符合的陳述 SHALL 被丟棄並留下 `insight_rejected` 的 warning。

#### Scenario: 陳述含引用的事實裡沒有的數字
- **WHEN** model 的陳述寫了引用的事實裡沒有的數字
- **THEN** 重問一次；仍然如此時該陳述不產出，有一筆 `insight_rejected`

#### Scenario: 同一出處的衝突
- **WHEN** model 把同一頁的兩筆事實標成 conflict
- **THEN** 這筆 conflict 不產出

### Requirement: 大的群分批處理
一群的事實 SHALL 依固定順序（加入的時間、來源、頁、id）依序裝成批，每批不超過 `batch_chars`。多批時每批 SHALL 只產生 `point` 與 `conflict`；`summary` SHALL 由各批通過核對的句子產生，它的 support SHALL 是那些句子引用的單元的聯集。送出前 SHALL 估計提示的字數，超過 `prompt_chars` 時 SHALL NOT 送出。

#### Scenario: 超過一批的群
- **WHEN** 一群的事實文字超過 `batch_chars`
- **THEN** 每批各呼叫一次、引用只指向該批，summary 的 support 是聯集

#### Scenario: 加入一筆新事實
- **WHEN** 一個已分批的群多了一筆新文件的事實
- **THEN** 前面裝滿的批提示不變，只有最後一批改變
