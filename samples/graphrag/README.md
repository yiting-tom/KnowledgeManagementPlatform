# GraphRAG 成品的範例

本目錄有兩組東西。教學 [`docs/engineering/03-write-a-pipeline.md`](../../docs/engineering/03-write-a-pipeline.md) 以第一組為例。

## 平台實跑的版本

真樣本（`sample-01.pptx`、`sample-02.pptx`）在平台上跑出 GraphRAG、OKF、AAS 三份成品，再經 MCP 查詢。Compose 是 `plugins/compose_graphrag/`、`plugins/compose_okf/`、`plugins/compose_aas/`。通用 OKF Compose（`plugins/compose_okf_any/`）再把 GraphRAG 與 AAS 各轉成一份 OKF 成品。統一 Hybrid Search RAG Compose（`plugins/compose_rag_any/`）把兩者各轉成一份檢索成品。

| 檔案 | 內容 |
|---|---|
| `e2e.py` | 內建 plugin 版：真樣本 → pipeline → 三個 Compose 加通用 OKF Compose → 發佈七份成品 → 經 MCP 查詢。說明見 [`docs/engineering/04-artifacts-and-mcp.md`](../../docs/engineering/04-artifacts-and-mcp.md) |
| `e2e_service.py` | 服務版：三個 Compose 以範本架成服務 → 註冊 → Dagster → 發佈 → MCP。說明見 [`docs/engineering/03-write-a-pipeline.md`](../../docs/engineering/03-write-a-pipeline.md) |
| `okf_any.py` | 在 `e2e.py` 建好的 `graphrag-demo` 上跑通用 OKF Compose，發佈 `okf-graphrag`、`okf-aas`，印出頁數與檢查結果。說明見 [`docs/engineering/04-artifacts-and-mcp.md`](../../docs/engineering/04-artifacts-and-mcp.md) |
| `rag.py` | Naive RAG 與 Hybrid Search RAG：在 `graphrag-demo` 補發佈 `naive-rag`、`hybrid-rag`，再用 `keyword`、`vector`、`hybrid` 三種 mode 經 MCP 查同一個問題。`service` 改走服務加 Dagster 的路徑。`--fake` 用假向量。說明見 [`docs/engineering/04-artifacts-and-mcp.md`](../../docs/engineering/04-artifacts-and-mcp.md) |
| `rag_any.py` | 在 `e2e.py` 建好的 `graphrag-demo` 上跑統一 Hybrid Search RAG Compose，發佈 `rag-graphrag`、`rag-aas`（段落部件 `chunks` 加原樣附上的來源部件），印出段數、三種 mode 的名次，並用段落的 `src` 回到原紀錄。`--fake` 用假向量。說明見 [`docs/engineering/04-artifacts-and-mcp.md`](../../docs/engineering/04-artifacts-and-mcp.md) |
| `okf_bench.py` | 量測：大的合成成品經通用 OKF Compose 轉換與發佈的時間、記憶體、資料庫大小。結果記在 [`okf-conversion.md`（舊版）](https://github.com/yiting-tom/KnowledgeManagementPlatform/blob/b7acd51/docs/experiments/okf-conversion.md) |
| `service/`、`service_okf/`、`service_aas/` | 三個服務的目錄：各有自己的 `manifest.yaml`，程式連到 `plugins/` 的同一份 |

這六支要平台套件與 `deploy/compose.yaml` 起的 PostgreSQL、MinIO、Milvus，不呼叫任何 model。`rag.py`、`rag_any.py` 不加 `--fake` 時呼叫 Embedding 服務建向量。2026-12-18 用 bge-m3 跑過一次，名次見 [`rag-conversion.md`（舊版）](https://github.com/yiting-tom/KnowledgeManagementPlatform/blob/b7acd51/docs/experiments/rag-conversion.md) R5。

## 本機檢查器的例子（虛構資料）

下列檔案的資料全為虛構（機台 T-01、零件 P-9、型號 DEMO-X 都是示範代號）。它們只當本機檢查器的例子：示範 Compose 要交出什麼紀錄，以及不起任何服務時怎麼先檢查部件與引用。它們不是平台實跑的資料，部件數（4 個）與切法（每句一段）也與實跑版（5 個部件、一頁一段）不同。

| 檔案 | 內容 |
|---|---|
| `upstream.json` | Compose 收到的上游紀錄：三份虛構文件抽出的 13 筆原子事實（其中 3 筆是表格逐列拆出的） |
| `compose_graphrag.py` | `run(inputs, cfg)`：產生 `entities`、`attributes`、`communities` 的紀錄。`chunks(inputs)` 代表內建的 `core.compose.chunks`（產生 `passages`） |
| `check_parts.py` | 本機檢查器：照提案的宣告檢查與發佈時檢查做的最小版本 |
| `other_cases.py` | 另外兩個組合：一般問答（一個檢索索引）、SOP 文件庫（檔案目錄＋檢索索引） |
| `demo.py` | 串起來跑一遍，印出各部件樣本、發佈後的樣子、一次取用的四步。用 `assert` 確認正常資料通過、弄壞 `refs` 時被擋 |
| `test_graphrag_sample.py` | 檢查器的自我檢驗 |

只用 Python 標準函式庫（3.11 以上），不需要安裝任何套件：

```
python3 samples/graphrag/demo.py
python3 samples/graphrag/test_graphrag_sample.py
```

也可以 `uv run pytest samples/graphrag/`（專案的 `testpaths` 只含 `tests/`，所以要指定路徑）。

`demo.py` 裡「存成什麼樣」與「取用」兩段是照提案在記憶體裡模擬的，不是平台的輸出。Compose 的 `run` 寫成不依賴平台套件的純函式。接到平台時的寫法在 `compose_graphrag.py` 檔尾。

## 與平台的關係

平台端做到哪裡、還缺什麼，見 [`docs/engineering/04-artifacts-and-mcp.md`](../../docs/engineering/04-artifacts-and-mcp.md)。
