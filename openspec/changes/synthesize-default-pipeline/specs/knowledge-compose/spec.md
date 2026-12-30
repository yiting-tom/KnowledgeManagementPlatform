## ADDED Requirements

### Requirement: 群與知識排成三個部件
Compose SHALL 提供 `core.compose.knowledge`：每個群 SHALL 成為 graph 部件 `topics` 的一個點（`key` 是群的 `label`，`kind` 是 `topic`）；每句知識 SHALL 成為 retrieval 部件 `insights` 的一段；群的每個成員單元 SHALL 成為 retrieval 部件 `evidence` 的一段。兩種段落的 `refs` SHALL 指到所屬群的點。

#### Scenario: 轉成 OKF 主題頁
- **WHEN** 通用 OKF Compose 以 label `knowledge` 轉換這三個部件
- **THEN** 每個群有一頁 `topics/topic/<label>.md`，知識與依據併在這一頁，每段帶來源註腳，`okf.check` 沒有違規

#### Scenario: Synthesize 失敗或被關閉
- **WHEN** 沒有任何知識
- **THEN** 主題頁仍在，列出群的依據

### Requirement: 主題點不帶過時的內容
點的 `description` SHALL 是同一個群的 `summary`，並帶未經審核的標示。沒有 `summary` 時 SHALL NOT 寫 `description`。群的 `note` SHALL NOT 出現在任何部件。引用的紀錄不在這次輸入的知識 SHALL NOT 發佈。

#### Scenario: 文件被取代後沿用舊的群
- **WHEN** 群的 `note` 含有只在舊文件出現的數值，而舊文件已被取代
- **THEN** 發佈的每個部件都沒有這個數值

#### Scenario: 文件被取代後 Synthesize 失敗
- **WHEN** 平台留著 Synthesize 上一次的知識，而它引用的單元已經不在
- **THEN** 這些知識不發佈，主題頁列出現有的依據

### Requirement: 未經審核的標示
Compose 輸出的每個點的 `props` SHALL 帶 `review: none`，每段知識的文字 SHALL 標明「模型綜合，未經審核」。人看過的內容在發佈時改標，見 change `review-web`（D292）。

#### Scenario: 讀一張主題頁
- **WHEN** 取用方讀一張沒有人看過的主題頁
- **THEN** 頁上的欄位表有 `review | none`，知識的標題有「未經審核」

### Requirement: Chunk 成品不含綜合的知識
`core.compose.chunks` SHALL NOT 讀 `core/knowledge.*`。

#### Scenario: 有知識的 project
- **WHEN** project 有 Synthesize 的輸出
- **THEN** `core.compose.chunks` 的輸入只有單元，輸出與沒有知識時相同
