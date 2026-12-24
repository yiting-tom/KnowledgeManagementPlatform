決策記在 `design-notes.html` 的 D212–D214。形狀與用法在 `docs/interfaces/ontology-dictionary.md`。本文只列設計的骨架。

1. 順序：先做字典 artifact 與 query 時展開。量過效果，再決定做不做 annotation（D212）。
   2026-12-23 後續說明：「量過效果再決定」這個條件已被 D215 取代。ontology 管理要實作，位置在 publish 之後、release 之前。第 1、2 期的內容不變。流程見 `docs/artifact/platform-flow.md`。
2. 字典 artifact 的形狀：graph part `concepts` 與 rdb part `aliases`（D213）。形狀的常數與形狀檢查放在 SDK 的 `kmp.dictionary`，平台核心不認得字典。
3. 多義的 alias：字典用 `primary` 標明主要的意思。只對到一個 concept 的 alias，`primary` 是 true（D214）。
4. 詞條表的來源：一般文件裡的表格。上游是 Densify 的頁單元（`core/unit.page@0` 的 `tables`）。plugin 依表頭認出三種表：concept、alias、關係。理由：Compose 只讀得到最近一個有 plugin 的上游階段，讀不到 Acquire 的原始檔案。頁單元的 `tables` 是現有 Compose 讀表格的慣例。
5. 不合格的詞條表：plugin 丟出 `ValueError`，列出全部問題。這一次執行記為失敗，上一版的紀錄不變。
6. query 時展開：`kmp.dictionary.expand(call, 字典, 文字, narrower)`。預設 `narrower` 為 true，沿 `broader` 往下拿到下位 concept 的 alias。不走 `part_of` 與 `related`。
7. 平台核心不改。MCP 不加操作，也不改參數。
