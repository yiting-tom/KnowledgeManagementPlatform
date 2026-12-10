# extract-highlight Specification

## Purpose
TBD - created by archiving change adjudicate-highlights. Update Purpose after archive.
## Requirements
### Requirement: 標示的意義由一個獨立的步驟裁決
Extract SHALL 提供一個選用的 plugin，收集一頁上已擷取的標示（有底色的儲存格、有顏色或螢光標示的文字區段、已解讀的標記），依對象與標示方式分組，由 LLM 裁決每一組的意義。有意義的組 SHALL 各產出一筆 `core/node.structure`（`kind` 為 `emphasis`，`origin` 為 `model`），帶 `meaning`、`signal` 與 `basis`。此步驟 SHALL 排在標記解讀之後、圖片描述與整頁解讀之前。

#### Scenario: 表格旁有圖例
- **WHEN** 一張表有數格紅色底，同一頁有文字「紅色：超出 UCL」
- **THEN** 產出一筆 `emphasis`，`cells` 列出那幾格，`meaning` 表達超出管制上限，`basis` 為 `legend`，`evidence` 為圖例的原文

#### Scenario: 同一種標示只裁決一次
- **WHEN** 一張表有 12 格相同的紅色底
- **THEN** 只產出一筆 `emphasis`，涵蓋 12 格

#### Scenario: 裝飾性的標示
- **WHEN** model 判斷某一組標示只是裝飾
- **THEN** 不產出 `emphasis`，該組標示不會留下未交代的 warning

#### Scenario: 關閉此步驟
- **WHEN** project 關閉這個 plugin
- **THEN** pipeline 仍可走完，下游只看到標示的形式

### Requirement: 裁決由程式核對
`basis` 為 `legend` 時，`evidence` SHALL 是該頁原文中連續的一段。`meaning` 中的數字與代號 SHALL 出現在該頁的原文。不通過時 SHALL 重問一次；仍不通過的組 SHALL NOT 產出，並留下 warning。

#### Scenario: 編造的圖例
- **WHEN** model 回答的 `evidence` 不在該頁的任何原文中
- **THEN** 重問一次；仍然如此時不產出，留下一筆 `highlight_unresolved` 的 warning

#### Scenario: 由上下文推得
- **WHEN** 頁面上沒有說明文字，model 依標題與內容推得意義
- **THEN** 產出的 record 的 `basis` 為 `context`，沒有 `evidence`

### Requirement: 下游的文字寫出意義
被標示的內容在頁單元與原子事實中 SHALL 帶有裁決的意義。`basis` 為 `context` 的意義 SHALL 以推測的語氣表達。圖片描述與整頁解讀的提示詞 SHALL 可以帶入已裁決的標示。

#### Scenario: 表格逐列的事實
- **WHEN** 表格的一列有一格被裁決為「超出管制上限」
- **THEN** 該列的原子事實包含這個意義

#### Scenario: 檢索得到被標示的內容
- **WHEN** 詢問哪些項目超出管制上限
- **THEN** 檢索取回該表格所在的頁

### Requirement: 圖片分類的回覆上限與 reasoning 可設定
圖片分類 SHALL 接受 `classifier.max_tokens` 與 `classifier.reasoning` 兩個設定，預設值 SHALL 與現行行為相同。

#### Scenario: 不設定時行為不變
- **WHEN** project 沒有覆蓋這兩個設定
- **THEN** 分類的呼叫與改動前相同，快取仍然命中

