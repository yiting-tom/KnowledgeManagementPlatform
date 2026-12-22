## 1. 第 1 期：字典是一份 artifact

- [x] 1.1 `kmp.dictionary`：形狀的常數與 `is_dictionary`
- [x] 1.2 `plugins/compose_dictionary`：依表頭讀三種詞條表、檢查、輸出 node、edge 與 alias 的列
- [x] 1.3 測試 `tests/test_dictionary.py`：輸出的筆數、`primary`、六種拒絕、沒有詞條表、形狀檢查

## 2. 第 2 期：query 時展開

- [x] 2.1 `kmp.dictionary.expand`：只用 MCP 的 `select` 與 `traverse`。多義時只取主要的意思，預設展開下位
- [x] 2.2 測試 `tests/test_dictionary.py`：用模擬的 MCP 檢查展開的結果
- [x] 2.3 示範 `samples/dictionary/demo.py`：兩個 project、發佈、經 MCP 印出對照（表格部件，用 PostgreSQL）。2026-12-23 實跑，結果在 `docs/interfaces/ontology-dictionary.md` 第 7.1 節
- [x] 2.4 示範的 `--retrieval`：用 keyword search 查檢索部件（要 Milvus）。2026-12-23 實跑。觀察：用了字典之後，「預防保養」「PM」「設備維護（展開下位）」都回傳全部 8 筆，rdb 路徑同樣的 query 只回 4 筆（「預防保養」「PM」）與 6 筆（「設備維護」）。原因未查，可能是 keyword search 對中文的斷詞，加上範例只有 8 筆、沒有分數門檻。結果在 `docs/interfaces/ontology-dictionary.md` 第 7.2 節

## 3. 文件

- [x] 3.1 `docs/interfaces/ontology-dictionary.md`，`README.md` 與 `docs/README.md` 的連結
- [x] 3.2 `design-notes.html` D212–D214，第 2.7 節後面的說明
- [x] 3.3 補完 `docs/interfaces/ontology-dictionary.md`：問題與例子、欄位、詞條表的完整例子、多義的規則、Agent 的用法、已知的限制（2026-12-23）
