決策記在 `design-notes.html` 的 D205–D211。規則與實例在 `docs/interfaces/generic-rag-compose.md`。本文只列設計的骨架。

1. 獨立的 Compose，與統一 OKF 並列，讀其他 Compose 的紀錄（D205）。段落規則放在 `kmp.chunking`。
2. 只輸出 `core/chunk@0`：`text`、`key`、`part`、`src`。不帶 `refs`（D206）。
3. 四條規則：graph 一個點鍵一段，rdb 一表一段加一列一段，files 依標題與預算切，retrieval 原文加參照。預算 1,000 字、重疊 100 字，暫定（D207）。
4. 段落鍵 `<部件>/<身分…>[#n]`，百分比編碼，過長時加雜湊（D208）。
5. 四個保證的 RAG 版，產生器測試檢驗。`meta` 會超過上限的段落不輸出，紀錄列為略過（D209）。
6. 提示 `title`、`skip`。不去重（D210）。
7. 平台核心不改（D211）。
