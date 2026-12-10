## ADDED Requirements

### Requirement: 強調關係可以帶意義
`core/node.structure` 的 `kind` 為 `emphasis` 時 SHALL 可以帶 `meaning`（意義）、`signal`（標示的方式）、`basis`（`legend` 或 `context`）、`evidence`（依據的原文）、`cells`（涵蓋的儲存格）與 `target_text`。帶 `meaning` 時 `basis` SHALL 必填；`basis` 為 `legend` 時 `evidence` SHALL 必填。這些欄位由框架依 schema 驗證。

#### Scenario: 缺少依據
- **WHEN** plugin 提交一筆帶 `meaning` 但沒有 `basis` 的 `emphasis`
- **THEN** 該筆不提交，留下 `payload_schema` 的 error

#### Scenario: 既有的強調關係仍然合格
- **WHEN** 整頁解讀提交一筆只有 `members` 與 `note` 的 `emphasis`
- **THEN** 該筆通過驗證
