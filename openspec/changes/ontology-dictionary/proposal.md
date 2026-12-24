## Why

同一件事常有好幾種寫法。Agent（向平台查資料的 AI 程式）用一種寫法 query，就找不到其他寫法的資料。設計提案 `slides-ontology.html` 提議加一份 ontology 字典，並分五期做。這個 change 做第 1 期與第 2 期。這兩期不改平台核心。

## What Changes

- 新增 Compose plugin `core.compose.dictionary`（`plugins/compose_dictionary/`）：把詞條表組成字典 artifact。詞條表是一般文件裡的表格，經 Extract 與 Densify 成為頁單元的 `tables`。plugin 檢查詞條表，不合格時整次拒絕。
- 字典 artifact 有兩個 part：`concepts`（graph）與 `aliases`（rdb）。形狀記在 D213。
- 新增 SDK 模組 `kmp.dictionary`：形狀檢查 `is_dictionary`，與 query 時展開 `expand`。`expand` 只用 MCP 現有的 `select` 與 `traverse`。
- 多義的 alias 由字典標明主要的意思（D214）。展開時只取主要的意思。
- 新增示範 `samples/dictionary/demo.py`：印出「沒用字典」與「用了字典」的 query 結果對照。資料全部是合成的。
- 平台核心不改。MCP 不加操作，也不改參數。

## Capabilities

### New Capabilities
- `ontology-dictionary`：字典 artifact 的形狀、詞條表的檢查、形狀檢查、query 時展開。

### Modified Capabilities

## Impact

- 新增 `plugins/compose_dictionary/`、`packages/kmp-sdk/src/kmp/dictionary.py`、`samples/dictionary/`、`tests/test_dictionary.py`、`docs/interfaces/ontology-dictionary.md`。
- `driver.make()` 會裝上這個 plugin。沒有詞條表的 project 裡，它不輸出任何紀錄。它是選用的 plugin，project 可以關掉它。
- `design-notes.html` 新增 D212–D214，並在第 2.7 節後面加說明。
- 不在範圍內：annotation、MCP 的 concept 選項、設定表、grant 檢查、停用與取代關係、量效果（第 3 期）。
- 2026-12-23 後續說明：D215 定了新的平台流程。ontology 管理要實作，不再等第 3 期量過效果才決定。這個 change 的範圍不變。後續的工作包見 `docs/artifact/platform-flow.md`。
