# Naive RAG 成品與 Hybrid Search RAG 成品：部件 → 向量 → MCP 三種查法

| | |
|---|---|
| 狀態 | 可執行的示範（2026-12-11）。內建 plugin 的路徑與服務加 Dagster 的路徑都用 bge-m3 向量跑過（見第 6 節） |
| 讀者 | 想看兩種 RAG 成品長什麼樣、怎麼查的人 |
| 程式 | [`samples/graphrag/e2e.py`](../../samples/graphrag/e2e.py)（部件清單 `NAIVE_PARTS`、`HYBRID_PARTS`）、[`samples/graphrag/rag.py`](../../samples/graphrag/rag.py)（三種查法的比較）、`packages/kmp-platform/src/kmp_platform/artifact.py`（做加工版本時建向量）、`mcp_server.py`（`search` 的 `mode`） |
| 測試 | `tests/test_rag.py`（三種 mode 與錯誤訊息，假向量）、`tests/test_graphrag.py` 的 `test_samples_to_mcp`（兩份成品的端到端，假向量） |
| 決策 | 設計紀錄 D180 |

```text
sample-01.pptx ┐  extract_pptx → extract_blocks → densify_basic（頁單元）─┬─ core.compose.chunks   → 每頁一段 ─┬─ naive-rag：chunks
sample-02.pptx ┘          （都不呼叫 model）                             │                                     └─ hybrid-rag：chunks
                                                                        └─ core.compose.graphrag → 每份文件一個檔 ── hybrid-rag：sources
做加工版本時：平台呼叫 Embedding 服務，為每段建 dense 向量，存進同一個 Milvus collection
```

兩份成品不需要新的 Compose。它們只是新的部件清單，取既有 Compose 的輸出。

另有統一 Hybrid Search RAG Compose（`core.compose.rag_any`，[`generic-rag-compose.md`](generic-rag-compose.md)）。差別：

| 項目 | 本文的兩份成品 | 統一 Hybrid Search RAG Compose |
|---|---|---|
| 段落從哪來 | `core.compose.chunks` 的頁單元，一頁一段 | 任何成品的四種部件（graph、rdb、files、retrieval），只看型別 |
| 長文字 | 不切 | 依 1,000 字的預算切段，重疊 100 字 |
| 回到原紀錄 | 只有 `locators`（來源與頁） | 每段的 `src`：部件、型別、鍵或表或路徑、紀錄 id，檔案另帶字元位置 |
| 示範的成品 | `naive-rag`、`hybrid-rag` | `rag-graphrag`、`rag-aas`、預設 pipeline 的 `rag-knowledge` |

兩者並存。`naive-rag` 在預設 pipeline 仍會發佈。

> 2026-12-25 起（D237），向量只建在平台部件 `rag_chunks`，不建在第一階段的 `chunks`。`rag.py` 查詢時不給 `part`，查的是 `rag_chunks`。以 `part: chunks` 用 `vector` 或 `hybrid` 會得到「沒有建向量」的錯誤。第 6 節的結果是之前的做法量的。

## 1. 怎麼跑

內建 plugin（pipeline 以迴圈執行）。先跑過 `e2e.py build`：

```text
uv run python samples/graphrag/e2e.py build         # 建 graphrag-demo 與全部成品（已建就略過）
KMP_EMBED_URL=http://<OCR_HOST>:8766 \
uv run python samples/graphrag/rag.py                # 補發佈並 release naive-rag、hybrid-rag（已 release 就不動），再比較三種查法
```

提供者的服務加 Dagster：

```text
uv run python samples/graphrag/rag.py service --fake # 跑 e2e_service（清掉並重建 graphrag-svc-demo），再比較三種查法
```

`rag.py` 不加 `--fake` 時，平台呼叫 `KMP_EMBED_URL` 的 Embedding 服務建向量。`--fake` 改用假向量 `fake-bigram-64`，不連 Embedding 服務。測試也用假向量。`<OCR_HOST>` 的說明見 [`runbook-ocr.md`](../operations/runbook-ocr.md) 的「佔位符」一節。

`e2e.py build` 與 `e2e_service.py` 也會發佈並 release 這兩份成品。沒有設定 `KMP_EMBED_URL` 時，它們沒有向量，只能用關鍵字查。

## 2. 部件

| 成品 | 部件 | 型別 | 內容 | 筆數 | 來源 Compose |
|---|---|---|---|---|---|
| `naive-rag` | `chunks` | retrieval | 每頁一段：頁的文字與 dense 向量 | 19 段 | `core.compose.chunks` |
| `hybrid-rag` | `chunks` | retrieval | 同上。查的時候可用關鍵字、向量或兩者合併 | 19 段 | `core.compose.chunks` |
| `hybrid-rag` | `sources` | files | 每份來源文件一個 Markdown 檔 `<來源 id>.md`：各頁文字依頁序串起來 | 2 個檔 | `core.compose.graphrag` |

選擇的理由（設計紀錄 D180）：

- Naive RAG 只做「問句 → 最近的段落」。一個 retrieval 部件就夠。
- Hybrid Search RAG 加上關鍵字與向量的合併排名。合併在查詢時做，所以 `chunks` 仍是一個部件。
- `sources` 讓代理讀命中段落所在的整份文件。代理從段落的 `locators` 取來源 id，再讀 `<來源 id>.md`。

兩份成品的 `chunks` 是同一批紀錄。做加工版本時各寫一個 collection。第二次的向量來自 project 的快取，不再呼叫 Embedding 服務。

## 3. Compose 寫法

兩份成品不寫新的 plugin，只宣告部件清單（`samples/graphrag/e2e.py`）：

```python
NAIVE_PARTS = [{"name": "chunks", "type": "retrieval", "composer": "core.compose.chunks"}]
HYBRID_PARTS = NAIVE_PARTS + [{"name": "sources", "type": "files", "composer": "core.compose.graphrag"}]
```

`core.compose.chunks` 把每個頁單元變成一筆 `core/chunk@0`（`text`、`unit`）。`core.compose.graphrag` 的 `core/file@0` 是每份來源文件一個檔。寫法見 [`graphrag-end-to-end.md`](graphrag-end-to-end.md) 第 3 節。

服務加 Dagster 的路徑用同一份清單。`e2e_service.py` 把 `core.compose.graphrag` 換成服務 `graphrag.compose.graphrag`。`core.compose.chunks` 仍是內建 plugin。

向量不是 Compose 產生的。平台做加工版本時做這幾步（`artifact.build`，D235）：

1. 從發佈時存的內容快照讀該部件的 item。
2. 部件是 retrieval、且有設定 `KMP_EMBED_URL` 時，呼叫 Embedding 服務，每段得到一個向量。
3. `formats.write` 建 collection：BM25 的稀疏向量加上 dense 向量。
4. 把 model 名稱記在 `control.artifact_build_parts.embed_model`。查詢時用同一個 model 轉換問句。

GraphRAG、OKF、AAS 的 retrieval 部件也照這個規則。有設定 `KMP_EMBED_URL` 時，它們也會有向量。

## 4. 資料庫裡實際的樣子

以下取自 `graphrag-demo` 的實際發佈（版本 `2026-12-11.1`，bge-m3 向量）。D235 之後，`location` 與 `embed_model` 記在 `control.artifact_build_parts`，這個版本是 `2026-12-11.1-b1`。

**PostgreSQL `control.artifact_part_versions`**：

| name | part | type | location | composer | embed_model |
|---|---|---|---|---|---|
| `graphrag-demo/naive-rag` | `chunks` | retrieval | `dp_3591cf44de95_2f7b7d21a6` | `core.compose.chunks` | `bge-m3` |
| `graphrag-demo/hybrid-rag` | `chunks` | retrieval | `dp_3591cf44de95_1da1364181` | `core.compose.chunks` | `bge-m3` |
| `graphrag-demo/hybrid-rag` | `sources` | files | `dp-3591cf44de95/artifacts/5360ba01db` | `core.compose.graphrag` | （空） |

**Milvus collection `dp_3591cf44de95_2f7b7d21a6`**（description `kmp:retrieval`，19 筆）：

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | VARCHAR(512) | 紀錄 id，主鍵 |
| `text` | VARCHAR(65535) | 段落文字。analyzer 為 `chinese` |
| `sparse` | SPARSE_FLOAT_VECTOR | 由 `text` 算出的 BM25 稀疏向量。索引 `SPARSE_INVERTED_INDEX`，metric `BM25` |
| `dense` | FLOAT_VECTOR(1024) | Embedding 向量（已正規化）。索引 `AUTOINDEX`，metric `IP`。維度取自 Embedding 服務回傳的向量。假向量時是 64 維 |
| `meta` | JSON | `envelope`（回傳給代理的內容）與 `lineage` |
| `lineage_ids` | ARRAY | 上游紀錄與來源 id，撤回過濾用 |
| `key` | VARCHAR | 這個 Compose 不填 |

其中一筆（第 9 頁「後續行動」）：

```text
id           p_3591cf44de95/a-b5d6e3f9
text         後續行動\n項目: O-ring 更換週期由 6 個月縮短為 4 個月 | 負責單位: 設備課 | 期限: 12/05\n
             項目: 壓力上限警報由 85 調整為 80 mTorr | 負責單位: 製程課 | 期限: 12/12\n…
dense        1024 維：[-0.028, -0.031, -0.028, 0.026, -0.015, -0.063, -0.04, 0.002, …]
lineage_ids  [p_3591cf44de95/a-b5d6e3f9, v_25bcdd02a30c/u-48cc8b97, …, v_25bcdd02a30c]
meta.envelope.locators  [{"kind": "slide", "page": 9, "source": "v_25bcdd02a30c"}]
```

**MinIO bucket `dp-3591cf44de95`，前綴 `artifacts/5360ba01db/`**：

```text
index.json            39501 bytes   每個檔一筆：rid、locators、lineage、path、media_type、size
v_25bcdd02a30c.md      2341 bytes   sample-01（蝕刻機台 EX-07 腔體壓力異常分析）
v_2a21a8d9ff4a.md     10173 bytes   sample-02（EX-07 CH-B Pressure OOC — RCA & CA Summary）
```

## 5. 經 MCP 查詢

`search` 多了參數 `mode`：

| mode | 做什麼 | 用在 |
|---|---|---|
| `keyword` | BM25 關鍵字 | 全部 retrieval 部件 |
| `vector` | 只用 dense 向量，分數是內積（cosine） | 有建向量的部件 |
| `hybrid` | BM25 與向量各取 `top_k × 4` 筆，以 RRF 合併 | 有建向量的部件 |

不給 `mode` 時由平台選（D264）：

- 要查的部件都有向量：用 `vector`。
- 有任何一個部件沒有向量：用 `keyword`。
- embedding 服務不能用（連不上、逾時、沒有設定 `KMP_EMBED_URL`、model 不同）：用 `keyword` 回答，不報錯。

回覆的 `mode` 是實際用的模式。因為後兩種原因改用 `keyword` 時，回覆多一個 `mode_reason` 寫原因，這時結果可能較差。查代號或表格裡的數值，而前幾筆沒有答案時，可以用 `mode=keyword` 再查一次。

其他規則：

- 問句的向量由 MCP server 呼叫 Embedding 服務取得。它用部件上記的 `embed_model`。明確指定 `vector` 或 `hybrid`，而服務回報的 model 不同時，回傳錯誤。
- RRF（Reciprocal Rank Fusion）只看兩邊的名次，不看分數。合併用 Milvus 的 `RRFRanker`，與 `access.query` 的混合檢索相同（D127）。
- 部件沒有向量時，`vector` 與 `hybrid` 回傳 `bad_request: 部件 passages 沒有建向量，只能用 mode=keyword`。
- 明確指定 `vector` 或 `hybrid`，而 Embedding 服務連不上時，回傳 `unavailable: 無法把問句轉成向量…`。
- 問句轉成向量只試一次，逾時是 5 秒。這是連線與每次讀取各自的上限，不是總時間，也不含 DNS 查詢。服務斷斷續續回應時會等得更久。
- `describe` 對有向量的部件多回傳 `embed_model`。代理可以先看它，再決定 `mode`。
- 三種 mode 的分數尺度不同，不能互相比較。

從段落到整份文件：

```text
>>> search {"artifact": "graphrag-demo/hybrid-rag", "part": "chunks", "text": "壓力上限警報要調成多少？", "top_k": 3, "mode": "keyword"}
  {"item_id": "p_3591cf44de95/a-b5d6e3f9", "score": 5.9934, "content": {"text": "後續行動\n…", "unit": "page"},
   "locators": [{"kind": "slide", "page": 9, "source": "v_25bcdd02a30c"}]}
>>> read {"artifact": "graphrag-demo/hybrid-rag", "part": "sources", "path": "v_25bcdd02a30c.md"}
  1277 字，第一行：# 蝕刻機台 EX-07 腔體壓力異常分析
```

## 6. 三種模式的比較結果

2026-12-11 的實際輸出。指令是設定 `KMP_EMBED_URL` 後執行 `uv run python samples/graphrag/rag.py`（不加 `--fake`）。問句的向量與段落的向量都由內部主機上的 Embedding 服務以 bge-m3 產生。問題是「壓力上限警報要調成多少？」。答案在 sample-01 第 9 頁：「壓力上限警報由 85 調整為 80 mTorr」。`v_25bc…` 是 sample-01。

| 名次 | keyword | vector（bge-m3） | hybrid（bge-m3） |
|---|---|---|---|
| 1 | 5.9934 `v_25bc…` 第 9 頁 後續行動 | 0.6346 `v_25bc…` 第 6 頁 監控系統畫面 | 0.0323 `v_25bc…` 第 9 頁 後續行動 |
| 2 | 4.8193 `v_25bc…` 第 5 頁 異常處理流程 | 0.6031 `v_25bc…` 第 5 頁 異常處理流程 | 0.0323 `v_25bc…` 第 5 頁 異常處理流程 |
| 3 | 3.8245 `v_25bc…` 第 2 頁 摘要 | 0.5894 `v_25bc…` 第 9 頁 後續行動 | 0.0320 `v_25bc…` 第 6 頁 監控系統畫面 |

- `naive-rag` 以 `vector` 查，得到與 `hybrid-rag` 的 `vector` 相同的結果。
- `naive-rag` 不給 `mode`，得到與 `keyword` 相同的結果。這是當時的預設。現在的預設見第 5 節（D264）。
- 讀 `hybrid-rag` 的 `sources` 中的 `v_25bcdd02a30c.md`，得到 1277 字。
- `graphrag-demo/graphrag` 的 `passages` 發佈時沒有建向量。以 `vector` 查時回傳 `bad_request: 部件 passages 發佈時沒有建向量，只能用 mode=keyword`。

觀察：

- 三種模式的前 3 名都來自 sample-01。
- `keyword` 與 `hybrid` 把第 9 頁排第 1。
- `vector` 把第 9 頁排第 3。

這是一個問題、19 筆資料的結果。它**不能用來推論整體檢索品質**。

服務加 Dagster 的路徑（`graphrag-svc-demo`）也用 bge-m3 跑過（2026-12-11）。步驟如下：

1. 設定 `KMP_EMBED_URL` 後執行 `uv run python samples/graphrag/e2e_service.py keep`。五份成品發佈到 `graphrag-svc-demo`，檢索部件的 `embed_model` 是 `bge-m3`。
2. 以 `rag.tour_rag("graphrag-svc-demo")` 經 MCP 查同一個問題。

三種 mode 的結果與上表相同：分數相同，名次相同。原因是兩個 project 的段落文字相同，model 也相同。來源 id 不同：這個 project 的 sample-01 是 `v_5e35d80a63bb`。另一個差別在 `graphrag/passages`：這個 project 發佈時已建向量，以 `vector` 查時回傳 5 筆，沒有錯誤。

## 7. 目前的限制

- **測試只用假向量**：兩條路徑都用 bge-m3 手動跑過一次（第 6 節）。自動測試只用假向量 `fake-bigram-64`（`rag.fake_vector`：字元二元組雜湊到 64 維）。
- **檢索品質沒有評估**：bge-m3 的結果只有一個問題、19 筆資料。
- **一頁一段**：段落是整頁的文字，沒有再切。頁很長時，向量可能抓不到頁內的細節。
- **`chunks` 沒有 `refs` 指到 `sources`**：`core.compose.chunks` 不知道有 `sources`。代理要從 `locators` 的來源 id 自己組出檔名。
- **`hybrid-rag` 依賴 `core.compose.graphrag`**：`sources` 取自 GraphRAG 的 Compose。只要 Hybrid Search RAG 時，也要安裝它。
- **RRF 的參數固定**：每邊取 `top_k × 4` 筆，RRF 的 k 用 Milvus 的預設值。沒有權重可調。
- **沒有權限把關**：與 GraphRAG 相同，MCP server 直接讀登記與儲存。
