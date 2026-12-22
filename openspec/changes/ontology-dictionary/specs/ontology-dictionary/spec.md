## ADDED Requirements

### Requirement: 字典 artifact 的形狀
字典 artifact SHALL 有一個 graph part `concepts` 與一個 rdb part `aliases`。`concepts` 的 node SHALL 只有 kind `concept`，key 是 concept 代號，props 有 `label`、`label_en`、`category`。edge 的 kind SHALL 是 `broader`、`part_of`、`related` 之一。`aliases` SHALL 有表 `aliases`，欄位是 `concept`、`text`、`lang`、`kind`、`primary`（布林）。

#### Scenario: 形狀檢查
- **WHEN** 呼叫 `kmp.dictionary.is_dictionary`，參數是一份 artifact 的 MCP `describe` 結果
- **THEN** 符合上面的形狀時回傳 true，缺一個 part、多一種 edge kind 或缺一欄時回傳 false

### Requirement: Compose 把詞條表組成字典
`core.compose.dictionary` SHALL 讀頁單元的表格，依表頭認出 concept、alias、關係三種表，輸出字典的 node、edge 與 alias 的列。每個 concept 的 `label` 與 `label_en` SHALL 也成為 kind `label` 的 alias。只對到一個 concept 的 alias，`primary` SHALL 是 true。

#### Scenario: 沒有詞條表
- **WHEN** 輸入的頁單元都沒有詞條表
- **THEN** plugin 不輸出紀錄，每個頁單元列在 `dropped`

### Requirement: 拒絕不合格的詞條表
plugin SHALL 在下列任一情況整次拒絕，列出全部問題，不輸出紀錄：concept 代號重複、alias 指到不存在的 concept、edge 的一端不存在、同一個 alias 文字有多個 `primary`、`broader` 有循環、alias 或 edge 的 kind 不在允許的值之內。

#### Scenario: broader 有循環
- **WHEN** 詞條表有 A broader B 與 B broader A
- **THEN** 執行失敗，錯誤寫明「broader 有循環」，上一版的紀錄不變

### Requirement: query 時展開
`kmp.dictionary.expand` SHALL 只用 MCP 現有的 `select` 與 `traverse`。它 SHALL 用查詢文字找到 concept。多義時 SHALL 只取 `primary` 的 concept。`narrower` 為 true 時 SHALL 沿 `broader` 加上全部下位 concept。它 SHALL 只回傳 `primary` 為 true 的 alias，第一個是原查詢文字。

#### Scenario: 多義的 alias 只展開到主要的意思
- **WHEN** 字典標明 `PM` 的主要意思是預防保養，Agent 查「專案經理」
- **THEN** 展開的 alias 不含 `PM`。查「預防保養」時，展開的 alias 含 `PM`

#### Scenario: 展開下位
- **WHEN** Agent 查「設備維護」，`narrower` 為 true
- **THEN** concept 包含預防保養、密封件更換、腔體調機，alias 包含它們的 alias
