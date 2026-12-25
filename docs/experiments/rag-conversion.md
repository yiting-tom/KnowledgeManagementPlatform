# 實驗紀錄：統一 Hybrid Search RAG 轉換

本檔記可引用的數據。每一筆寫明日期、目的、環境、資料、方法、結果、誰量的、限制。新的實驗加在最後。設計與規則見 [`../interfaces/generic-rag-compose.md`](../interfaces/generic-rag-compose.md)。決策見根目錄 `design-notes.html` 的 D205–D211。

標記：

- **實測**：在平台或程式上實際跑出的數字。
- **推估**：由實測數字計算的數字，沒有實際跑過。

共同的環境：開發用筆電上的容器（PostgreSQL、MinIO、Milvus 各一個，`deploy/compose.yaml`）。平台程式在同一台筆電上執行。不呼叫 model。R1–R3 沒有 embedding 服務（環境沒有 `KMP_EMBED_URL`），向量用假向量 `fake-bigram-64`（`samples/graphrag/rag.py`）：字元二元組雜湊到 64 維，只反映字面重疊。R5 用真實向量，見該筆。

共同的資料：全部是合成資料。示範資料是 project `graphrag-demo`。產生器的成品由 `tests/test_okf_any_gen.py` 的 `Gen` 與 `big` 產生，種子固定（20261217）。

---

## R1. 示範資料：段數、略過、名次

| 項目 | 內容 |
|---|---|
| 日期 | 2026-12-18 |
| 目的 | 在平台上發佈兩份檢索成品，確認段數、略過的紀錄、三種 mode 的名次與「命中後回到原紀錄」 |
| 資料 | `graphrag-demo` 的 Compose 紀錄（GraphRAG 與 AAS 兩份來源） |
| 方法 | `uv run python samples/graphrag/rag_any.py --fake`。設定 `samples/graphrag/e2e.py` 的 `RAG_CONVERSIONS`：graphrag 加 `skip: [sources]`，aas 不加 |
| 誰量的 | 實作的子代理 |

結果（實測）：

| 成品 | 版本 | 段數 | 依來源部件 | 略過 | 在記憶體中的轉換時間 |
|---|---|---|---|---|---|
| `rag-graphrag` | `2026-12-18.1` | 87 | entities 18、attributes 35、passages 22、communities 12 | 2 筆（`skip` 的 `sources`） | 0.00 秒 |
| `rag-aas` | `2026-12-18.1` | 167 | structure 70、properties 31、documents 47、descriptions 19 | 0 | 0.01 秒 |

沒有 `skip` 時，`rag-graphrag` 是 111 段，多出 `sources` 的 24 段（實測，在記憶體中）。

處理單位（實測）：裝上 `core.compose.rag_any` 後，`core.compose.rag_any` 跑了兩次（各 254 筆輸出），`core.compose.okf_any` 跑了一次（794 筆輸出）。之後沒有 pending 的單位。

目標段落的名次（實測，top_k 10，假向量）：

| 成品 | 查詢 | 目標 | keyword | vector | hybrid |
|---|---|---|---|---|---|
| `rag-graphrag` | `LT-24107` | `entities/lot:LT-24107` | 2 | 未進前 10 | 10 |
| `rag-aas` | `aas:EX-06` | `structure/aas:EX-06` | 1 | 1 | 1 |

回到原紀錄（實測）：graph 用 `follow` 與 `traverse`，rdb 用 `follow` 與 `select`，files 用 `read` 加 `span`，有鍵的 retrieval 用 `follow`。四種都取得原紀錄。

既有成品的版本（實測，發佈前後相同）：`graphrag`、`okf`、`aas` 是 `2026-12-10.1`。`naive-rag`、`hybrid-rag` 是 `2026-12-11.1`。`okf-graphrag`、`okf-aas` 是 `2026-12-18.6`。

限制：

- 假向量的名次不代表檢索品質。
- `LT-24107` 的 keyword 第 1 名是一段 community 摘要，它也列了這個批號。

---

## R2. 大的合成成品：轉換時間與段落的分布（在記憶體中）

| 項目 | 內容 |
|---|---|
| 日期 | 2026-12-18 |
| 目的 | 量轉換的時間、段數、每段字數、`meta` 與依據數的最大值 |
| 資料 | `big()`：20,000 筆紀錄。5,000 個點（一個點有 3,000 條以上往外的邊）、3,000 列、6,000 個 `.md` 檔、500 段落，加一個小成品 |
| 方法 | `uv run pytest -q -s tests/test_rag_any_gen.py::test_big_artifact`。只在記憶體中，不發佈 |
| 誰量的 | 實作的子代理 |

結果（實測）：

| 項目 | 數字 |
|---|---|
| 轉換時間 | 0.7 秒 |
| 段數 | 35,487（rdb 23,868、files 6,000、graph 5,119、retrieval 500） |
| 每段字數 | 中位 1,022、p90 1,022、p99 1,022、最大 1,022 |
| `meta` 最大值 | 3,213 位元組（上限 65,536） |
| 依據數最大值（估計） | 110（上限 4,096） |
| 很多線的點 | 120 段：點本身 1 段。其餘的邊每 50 條一組，一組超過預算時再切段 |

`big()` 的表有一欄是隨機文字，其中一部分是 70,000 字。所以大多數段是滿預算的切段，字數分布集中在 1,022（標頭約 22 字加 1,000 字）。這個分布不代表一般的資料。

產生器測試的 200 個小成品（實測）：97,344 段（rdb 77,821、graph 9,124、retrieval 7,024、files 3,375），連同全部檢查 18.8 秒。

推估：

- 在平台上發佈 35,487 段，`gateway.embed` 要送 35,487 次請求（一段一次）。時間沒有量。

限制：平台上的大成品發佈沒有做（建向量會很慢，D211）。

---

## R3. 檢索檢查：已知答案的名次

| 項目 | 內容 |
|---|---|
| 日期 | 2026-12-18 |
| 目的 | 確認段落寫進檢索索引後，已知答案查得到 |
| 資料 | `tests/test_rag_any_search.py` 的合成成品：20 個設備點、40 列批號、6 份長手冊。三個已知答案，各有字面相近的干擾項 |
| 方法 | `uv run pytest -q -s tests/test_rag_any_search.py`。段落經 `formats.write` 寫進 Milvus（假向量），經 MCP 的 `search` 查，top_k 10 |
| 誰量的 | 實作的子代理 |

結果（實測）：

| 已知答案 | keyword | vector | hybrid |
|---|---|---|---|
| 點的鍵 `tool:QX-7781` | 1 | 5 | 1 |
| 列的值 `ZK-55023` | 1 | 1 | 1 |
| 長 `.md` 後段的一句 | 1 | 未進前 10 | 2 |

通過條件：keyword 第 1，hybrid 前 3。三項都通過。

過程：第一版的手冊填充句用了查詢裡的詞（真空泵、保養），每段的假向量幾乎相同。那一版的 `.md` 句子 hybrid 是第 6，沒有通過。填充句改成與查詢無關的詞之後是第 2。這說明 hybrid 的名次在假向量下受語料影響大。

限制：這一筆只用假向量。示範資料上的真實向量結果見 R5。這個檢索檢查沒有用真實向量跑。

---

## R4. 待決事項與還沒量的東西

待決事項（要需求方決定）：

| 事項 | 現況 |
|---|---|
| 暫定的常數 | 預算 1,000 字、重疊 100 字、30 與 50 條邊。要用真實向量量過再調（D207）。R5 只有 4 個查詢，不足以調 |
| 平台的三項修正 | 批次建向量、快取清理、分批寫入，這一輪不做（D211） |
| 兩個 Compose 互讀 | 同時裝兩者時 `core.compose.okf_any` 多跑一次、rev 加 1（D205）。要不要在平台讓 Compose 只讀指定的 composer，待決定 |

還沒量的東西：

- 真實向量的檢索品質：R5 只有 4 個查詢，2 個有目標。要有答案的查詢集。
- R3 的檢索檢查用真實向量的名次。
- 平台上大成品的發佈時間與 Milvus 的寫入。
- 段落大小對答案品質的影響。

---

## R5. 示範資料：真實向量的名次

| 項目 | 內容 |
|---|---|
| 日期 | 2026-12-18 |
| 目的 | 用真實向量發佈兩份檢索成品，記錄三種 mode 的名次與「命中後回到原紀錄」 |
| 環境 | 開發用筆電上的容器。embedding 經內部的模型閘道。成品紀錄的 `embed_model` 是 `bge-m3` |
| 資料 | 同 R1：`graphrag-demo` 的 Compose 紀錄 |
| 方法 | `uv run python samples/graphrag/rag_any.py`（不加 `--fake`）。設定同 R1 |
| 誰量的 | 主 session。量測一次，沒有複驗 |

段數（實測）：與 R1 相同。段落規則不看向量，所以段數不變。

| 成品 | 版本 | 段數 | 依來源部件 | 略過 |
|---|---|---|---|---|
| `rag-graphrag` | `2026-12-18.3` | 87 | attributes（rdb）35、communities（retrieval）12、entities（graph）18、passages（retrieval）22 | 2 筆（`skip` 的 `sources`） |
| `rag-aas` | `2026-12-18.3` | 167 | descriptions（retrieval）19、documents（files）47、properties（rdb）31、structure（graph）70 | 0 |

有目標的查詢：目標段落的名次（實測，top_k 10）。假向量的欄位抄自 R1，假向量不評估品質。

| 成品 | 查詢 | 目標 | keyword | vector（假向量） | vector（bge-m3） | hybrid（假向量） | hybrid（bge-m3） |
|---|---|---|---|---|---|---|---|
| `rag-graphrag` | `LT-24107` | `entities/lot:LT-24107` | 2 | 未進前 10 | 1 | 10 | 2 |
| `rag-aas` | `aas:EX-06` | `structure/aas:EX-06` | 1 | 1 | 5 | 1 | 1 |

keyword 不用向量，兩次的名次相同。

前 3 個段落鍵（實測，bge-m3）：

| 查詢 | mode | 名次 | 前 3 個段落鍵 |
|---|---|---|---|
| `LT-24107` | keyword | 2 | `communities/community:v_2a21a8d9ff4a%2Fp3`、`entities/lot:LT-24107`、`communities/community:v_2a21a8d9ff4a%2Fp2` |
| `LT-24107` | vector | 1 | `entities/lot:LT-24107`、`communities/community:v_2a21a8d9ff4a%2Fp3`、`attributes/tbl_3ab82f58/v_2a21a8d9ff4a%2Fp2%2Fr2` |
| `LT-24107` | hybrid | 2 | `communities/community:v_2a21a8d9ff4a%2Fp3`、`entities/lot:LT-24107`、`attributes/tbl_3ab82f58/v_2a21a8d9ff4a%2Fp2%2Fr2` |
| `aas:EX-06` | keyword | 1 | `structure/aas:EX-06`、`structure/sm:EX-06%2FDocumentation`、`structure/el:EX-06%2FRelations%2FEX_08` |
| `aas:EX-06` | vector | 5 | `structure/el:O-ring%2FRelations%2FEX_06`、`structure/el:EX-05%2FRelations%2FEX_06`、`structure/el:EX-08%2FRelations%2FEX_06` |
| `aas:EX-06` | hybrid | 1 | `structure/aas:EX-06`、`structure/el:EX-06%2FRelations%2FEX_08`、`structure/el:EX-06%2FRelations%2FEX_05` |

解讀：

- `LT-24107`：vector 把目標排第 1。keyword 與 hybrid 的第 1 名是一段 community 摘要，它也列出這個批號。
- `aas:EX-06`：vector 把關係元素排在前面。前 3 名都是其他資產指向 EX-06 的關係元素。keyword 把目標排第 1，hybrid 也是第 1。

開放式問題（實測，bge-m3）：沒有設定目標段落，所以名次是 None。下表只列前 3 個段落鍵。沒有人核對這些段落是否答對問題。

| 成品 | 查詢 | mode | 前 3 個段落鍵 |
|---|---|---|---|
| `rag-graphrag` | 壓力上限警報要調成多少？ | keyword | `attributes/tbl_eec7fa44/v_25bcdd02a30c%2Fp9%2Fr2`、`passages//p_3591cf44de95%2Fa-b5d6e3f9`、`passages//p_3591cf44de95%2Fa-dd2074a6` |
| `rag-graphrag` | 壓力上限警報要調成多少？ | vector | `attributes/tbl_eec7fa44/v_25bcdd02a30c%2Fp9%2Fr2`、`passages//p_3591cf44de95%2Fa-dd2074a6`、`passages//p_3591cf44de95%2Fa-b5d6e3f9` |
| `rag-graphrag` | 壓力上限警報要調成多少？ | hybrid | `attributes/tbl_eec7fa44/v_25bcdd02a30c%2Fp9%2Fr2`、`passages//p_3591cf44de95%2Fa-b5d6e3f9`、`passages//p_3591cf44de95%2Fa-dd2074a6` |
| `rag-aas` | O-ring 更換週期 | keyword | `documents/assets%2FO-ring.md/s3#1`、`descriptions/aas:O-ring`、`descriptions/aas:EX-05` |
| `rag-aas` | O-ring 更換週期 | vector | `documents/assets%2FO-ring.md/s3#1`、`documents/assets%2FO-ring.md/s3#2`、`documents/assets%2FEX-06.md/s3#1` |
| `rag-aas` | O-ring 更換週期 | hybrid | `documents/assets%2FO-ring.md/s3#1`、`descriptions/aas:O-ring`、`documents/assets%2FO-ring.md/s3#2` |

回到原紀錄（實測）：每個呼叫都回 `ok`。

| 命中的段落 | 回到原紀錄的步驟 |
|---|---|
| `communities/community:v_2a21a8d9ff4a%2Fp3`（retrieval，有鍵） | `follow` |
| `entities/lot:LT-24107`（graph） | `follow`，再 `traverse` 取得 13 筆 |
| `attributes/tbl_3ab82f58/v_2a21a8d9ff4a%2Fp2%2Fr2`（rdb） | `follow`，再 `select` 同一張表 |
| `structure/aas:EX-06`（graph） | `follow`，再 `traverse` 取得 13 筆 |
| `documents/aas.json/s1#3`（files） | `read`，再取 `span` 1748–2726 的原文 |
| `descriptions/aas:EX-06`（retrieval，有鍵） | `follow` |

限制：

- 只有 4 個查詢，其中 2 個有目標。這不足以對檢索品質下結論。
- 之後要有答案的查詢集，才能比較三種 mode 與調整常數。
- 只量一次，沒有複驗。

---

## R6. 平台自動轉換：大表要不要逐列切段

- 日期：2026-12-25。誰量的：階段 3b 的實作者（Claude 子代理）。只量一次。
- 目的：平台加工時沒有設定（D237）。決定列數很多的 rdb 部件怎麼進 `rag_chunks`。
- 環境：同本檔開頭。`artifact.build` 的向量是假的，每次請求不等待網路。
- 資料：一份 3,000 列、5 欄的合成 csv，經 `core.compose.sheets` 做成 `sheets`（rdb，3,000 列）與 `sheet_cards`（files，1 檔）。

結果（實測）：

| 項目 | 全部逐列切段 | 超過 200 列只留欄位說明 |
|---|---|---|
| `rag_chunks` 的段數 | 3,005 | 5 |
| `rag_chunks` 寫入的 JSON | 4.2 MB | 7 KB |
| embedding 請求數 | 3,005 | 5 |
| 轉換（OKF 與切段） | 0.40 秒 | 0.19 秒 |
| 算向量（假的服務，只有平台的額外時間） | 17.4 秒 | 0.03 秒 |
| 寫 `rag_chunks` | 3.1 秒 | 2.3 秒 |
| 整個 `build` | 22.1 秒 | 3.7 秒 |

- 兩種做法的其他部件相同：`sheets` 3,000 列寫 0.8 秒。`okf_bundle` 20 個檔、0.56 MB，寫 0.1 秒（表頁列 50 列，完整的列在 CSV 附件）。
- 沒有改變時再執行一次 `build`：0.27 秒。
- 對檢索的影響見 R7：逐列切段讓其他題目的名次變差，但查清單的一列時會命中。

採用的規則：一張表超過 200 列時，`rag_chunks` 只有一段欄位說明，寫明列數與用 `select` 查。規則只看列數，不看部件名稱。沒有切段的列記在加工版本的 notes。

限制：

- 只量了 3,000 列。200 這個門檻沒有量測依據。它在「小的對照表逐列可以查到」與「大表不拖慢加工」之間。
- 真實 embedding 服務的時間沒有量。

---

## R7. 檢索比較：OKF 的 search、之前的 chunks、平台的 rag_chunks

- 日期：2026-12-25。誰量的：階段 3b 的實作者（Claude 子代理）。
- 目的：D237 的 (d) 不產生 OKF 的 `search`。比較「之前」與「之後」的命中名次。
- 程式：`uv run python samples/pipeline/compare_search.py`。加 `--no-list` 時不放資料清單。每種各跑兩次。
- mode：只有 keyword。**vector 與 hybrid 沒有量**，因為環境沒有 embedding 服務。
- 資料：`sample-01`、`sample-02`、`sample-03` 三份合成投影片，加上一份 3,000 列的合成 csv。
- 問題：驗收測試的題目，共 33 題（sample-02 有 20 題，sample-03 有 13 題）。不含圖片承載與 chart 的題目，因為這裡不跑 OCR 與 VLM。
- 知識：確定性的替身產生，不是 model。每個元素一筆事實，一頁一個主題，每筆事實一個重點。三種查法用同一批知識。
- 命中：名次最前的一筆，出處含答案的那一頁，而且出處不超過 3 頁（與驗收測試相同）。MRR 只算前 10 名。
- 答案代號：題目的 `fact` 裡的代號與數字，有多少出現在前 5 筆的文字裡。

結果（實測，含資料清單，33 題，第一次執行）：

| 查法 | 段數 | 第 1 名 | 前 3 名 | 前 5 名 | 前 10 名 | MRR | 答案代號的比例 | 前 5 筆的平均字數 |
|---|---|---|---|---|---|---|---|---|
| 之前：OKF `search` | 31 | 14 | 17 | 18 | 19 | 0.482 | 0.841 | 9,710 |
| 之前：`rag-knowledge` 的 `chunks` | 645 | 15 | 16 | 17 | 18 | 0.476 | 0.706 | 448 |
| 之前：每題取兩者中較好的 | | 15 | 18 | 18 | 19 | 0.500 | 0.827 | 8,366 |
| **之後：`rag_chunks`** | 650 | 15 | 16 | 17 | 18 | 0.476 | 0.710 | 446 |
| 對照：`rag_chunks`，3,000 列逐列切段 | 3,650 | 14 | 15 | 16 | 19 | 0.451 | 0.651 | 455 |

結果（實測，不含資料清單，33 題，第一次執行）：

| 查法 | 第 1 名 | 前 3 名 | 前 5 名 | 前 10 名 | MRR | 答案代號的比例 | 前 5 筆的平均字數 |
|---|---|---|---|---|---|---|---|
| 之前：OKF `search` | 14 | 17 | 18 | 20 | 0.485 | 0.857 | 10,088 |
| 之前：`rag-knowledge` 的 `chunks` | 15 | 16 | 17 | 18 | 0.476 | 0.700 | 448 |
| 之前：每題取兩者中較好的 | 15 | 18 | 18 | 20 | 0.503 | 0.837 | 8,745 |
| **之後：`rag_chunks`** | 15 | 16 | 17 | 18 | 0.476 | 0.700 | 448 |

第二次執行的差別：前 10 名的題數最多差 1，MRR 最多差 0.003，答案代號的比例最多差 0.023。原因可能是來源 id 每次不同，分數相同的段落順序跟著改變。這一點沒有查證。

看到的事：

1. `rag_chunks` 與之前的 `chunks` 相比沒有變差。兩者的規則相同，多出的段落只有資料清單的說明與表卡。
2. 和「之前兩者取較好的」相比，之後變差。四次執行都是前 3 名少 2 題，前 5 名少 1 題。前 10 名少 0 到 2 題，MRR 少 0.021 到 0.027。
3. 差別來自 OKF `search`。它一段是整張主題頁，所以問題的詞分散在一頁的幾個元素時仍找得到。例：「為什麼判定微粒不是腔壁上的聚合物剝落造成的？」在 OKF `search` 是第 2 名，在 `rag_chunks` 不在前 10 名。
4. OKF `search` 前 5 筆的文字約是 `rag_chunks` 的 22 倍。答案代號的比例較高，一部分來自文字較多。
5. 3,000 列逐列切段時，前 5 名少 1 題，MRR 少 0.025。查「批號 L01234 的厚度」時，逐列切段在第 1 名找到那一列。採用的規則只找到這張表的說明，要再用 `select` 查。之前的兩種查法都找不到那一列。

限制：

- 替身把一頁當成一個主題、一個元素當成一段。這讓 OKF `search` 的一段剛好是答案的那一頁。真實 model 的主題會跨頁，結果可能不同。
- 33 題不足以分辨 1 到 2 題的差別是不是偶然。
- 沒有量 vector 與 hybrid。向量可能縮小或擴大差別。

結論：依這次的量測，之後比之前的兩份合起來略差。需求方 2026-12-25 決定不保留 OKF 的 `search`（D242）。接上 embedding 服務後，再比較向量與混合模式。

### 加工的時間

同一批資料（含 3,000 列的 csv，不算向量），每次都不沿用之前的步驟，量三次（實測）：

| | 發佈 | 加工 |
|---|---|---|
| 之前：`okf-knowledge` 與 `rag-knowledge` 兩份 | 2.4–4.3 秒 | 9.1–9.4 秒 |
| 之後：`knowledge` 一份 | 2.0–2.3 秒 | 6.9–7.3 秒 |

之前的數字不含兩個 Compose plugin 的執行時間，也不含 `naive-rag`。之後的加工時間含轉換。
