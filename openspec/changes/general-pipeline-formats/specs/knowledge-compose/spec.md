## ADDED Requirements

### Requirement: 標出含圖片判讀的數字
`core.compose.knowledge` 寫出知識時，`derived` 含 `figure` 或 `chart_estimate` 的知識 SHALL 在標題加註「（含圖片判讀的數字）」。註腳的頁 SHALL 依 locator 的 `kind` 寫。

#### Scenario: 圖表來的知識
- **WHEN** 一段知識引用了圖片描述中帶「≈」的數值
- **THEN** 主題頁的這段知識有「（含圖片判讀的數字）」
