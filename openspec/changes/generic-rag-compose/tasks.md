## 1. 程式

- [x] 1.1 `kmp.chunking`：選紀錄、型別表、標題順序、段落鍵、切段、`.md` 切節、四條規則
- [x] 1.2 `plugins/compose_rag_any`：manifest（`before: core.compose.okf_any`）、defaults、pyproject、`meta` 與依據數的檢查
- [x] 1.3 手寫測試 `tests/test_rag_any.py`：每條規則、鍵的編碼與相撞、`skip`、不認得的型別、斷點與重疊、`span`、`meta` 過大

## 2. 保證與檢索

- [x] 2.1 產生器測試 `tests/test_rag_any_gen.py`：200 個小成品加 1 個大成品，四個保證
- [x] 2.2 檢索檢查 `tests/test_rag_any_search.py`：keyword 第 1、hybrid 前 3（假向量）
- [ ] 2.3 用真實向量跑檢索檢查與示範（本輪沒有 embedding 服務）

## 3. 示範與預設 pipeline

- [x] 3.1 `samples/graphrag/rag_any.py`：在 `graphrag-demo` 發佈 `rag-graphrag`、`rag-aas`，MCP 三種 mode 與回到原紀錄
- [x] 3.2 `samples/pipeline/run.py` 多發佈 `<project>/rag-knowledge`，替身實跑一次
- [ ] 3.3 大成品在平台上發佈（等 D211 的平台修正）

## 4. 文件

- [x] 4.1 `docs/interfaces/generic-rag-compose.md`、`docs/experiments/rag-conversion.md`、`design-notes.html` D205–D211
- [x] 4.2 索引、README、預設 pipeline 與 RAG 成品的說明同步
