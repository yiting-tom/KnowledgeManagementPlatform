# 實驗紀錄：預設 pipeline（主題分群、主題綜合、知識 Compose）

本檔記可引用的數據。每一筆寫明日期、目的、環境、資料、方法、結果、誰量的、限制。新的實驗加在最後。設計與契約見 [`../interfaces/default-pipeline.md`](../interfaces/default-pipeline.md)。決策見根目錄 `design-notes.html` 的 D197–D204。

標記：

- **實測**：在平台或程式上實際跑出的數字。
- **推估**：由實測數字計算或由規則算出的數字，沒有實際跑過。
- **人工觀察**：人讀了輸出後的看法，不是量測。

共同的環境：開發用筆電上的容器（PostgreSQL、MinIO、Milvus 各一個，`deploy/compose.yaml`）。平台程式在同一台筆電上執行。沒有 OCR 服務（`KMP_OCR_URL` 沒有設定），所以只跑 PPTX。E1、E2 不呼叫 model，也沒有 embedding 服務。E5、E6 的 model 經內部的模型閘道。

共同的資料：全部是合成資料。`samples/` 的合成投影片，與 `tests/test_knowledge.py` 的合成語料。

---

## E1. 合成語料：分群的正確性與穩定度（假的 model）

| 項目 | 內容 |
|---|---|
| 日期 | 2026-12-18 |
| 目的 | 確認分群、綜合、知識 Compose 的程式核對與分批，在已知答案的語料上結果正確 |
| 資料 | `tests/test_knowledge.py` 的 `CORPUS`：兩份文件 7 筆事實。標準答案是 3 個主題（漏率、O-ring、良率），1 筆不成群。`LATER` 是第三份文件的 2 筆事實 |
| 方法 | 確定性的替身代替 model：依提示裡的關鍵字回答。`uv run pytest -q tests/test_knowledge.py`。評分用 `samples/pipeline/score.py` 的 BCubed |
| 誰量的 | 實作的子代理 |

結果（實測）：

| 項目 | 結果 |
|---|---|
| BCubed precision、recall | 1.0、1.0（7 筆） |
| 加入第三份文件後，舊單元留在原群的比例 | 1.0（6/6） |
| 加入後重問的單元 | 只有新的 2 筆與上次沒成群的 1 筆。舊成員的文字不在任何提示裡 |
| 沒有新單元時的 model 呼叫 | 0 次 |
| 30 筆事實的群、`batch_chars` 600 | 切成多批。每句的引用只在同一批。summary 的 support 是 30 筆的聯集 |
| 同樣的輸入跑兩次 | 每次呼叫的提示逐字相同 |
| 加入第 31 筆事實 | 前面的批提示不變，只有最後一批改變 |
| 主題清單超過 `prompt_chars` | 沒有送出，記 `prompt_too_long` |

限制：替身照關鍵字回答，分數只證明程式的核對與組裝正確，不代表真實 model 的分群品質。

## E2. 平台上的整條路徑（替身）

| 項目 | 內容 |
|---|---|
| 日期 | 2026-12-18 |
| 目的 | 確認在平台上跑得通：框架的 schema 驗證與 origin 核對、輸入疊加、發佈、MCP 讀回、`okf.check` |
| 資料 | `samples/sample-01.pptx`、`samples/sample-02.pptx` |
| 方法 | `KMP_PROJECT=pipeline-smoke-a2 uv run python samples/pipeline/measure.py --standin smoke …`，再 `run.py query`，再 `run.py clean`。替身：每個元素一筆事實、全部一個主題、每筆事實一個重點 |
| 誰量的 | 實作的子代理 |

結果（實測，數字只反映替身，不代表真實 model）：

| 項目 | 結果 |
|---|---|
| 頁單元、事實 | 19、229 |
| 群 | 1（229 個成員） |
| 知識 | summary 1、point 229、conflict 0。丟棄 0 |
| 失敗的處理單位 | 0 |
| 呼叫（含 Densify） | 24 次。提示字數最大 12,562，中位數 1,074，90 百分位 9,712 |
| 分群的呼叫 | 擬主題 1、合併 0、歸類 1、重問 0 |
| 綜合的呼叫 | 每批 2、summary 1、重問 0（229 筆事實切成 2 批） |
| OKF | 7 檔、1 張主題頁、違規 0 |
| MCP | `list`、`read`、`traverse`、`search` 都回 `ok` |
| 發佈 | `okf-knowledge`、`naive-rag` 各一版 |

發現並修正的問題：第一次跑時，每段知識的來源註腳列出整個群的 19 頁。原因：知識的 support 含群的 relation，框架沿 support 算位置。修正：support 只放引用的事實，群以 `payload.topic` 表示（D203）。修正後每段的註腳只到它引用的頁。

## E3. 真實模型：第一次嘗試沒有連上

| 項目 | 內容 |
|---|---|
| 日期 | 2026-12-18 |
| 結果 | **沒有實跑**。模型閘道連不上：兩次連線檢查各在 15 秒、20 秒逾時（可能需要 VPN）。依規定不繞路 |
| OCR | 沒有設定 `KMP_OCR_URL`。實跑時只能跑 PPTX 樣本 |

後續：同一天稍後閘道連上，主 session 照下面的步驟實跑。結果見 E5、E6。

重跑步驟：

```bash
set -a; . ~/.config/kmp/gateway.env; set +a
uv run python samples/pipeline/measure.py first samples/sample-01.pptx samples/sample-02.pptx
uv run python samples/pipeline/run.py query
uv run python samples/pipeline/measure.py add samples/sample-03.pptx
```

`measure.py` 印出並寫到 `out/pipeline-<標籤>.json` 的欄位：

| 要記錄的 | 欄位 |
|---|---|
| 事實數 | `facts` |
| 群數、各群的 label 與成員數 | `groups` |
| 知識筆數（各種類） | `insights` |
| 被丟棄的陳述數與原因 | `rejected` |
| LLM 呼叫數與重問數 | `model_calls`、`calls.total`、`calls.sent` |
| 提示字數（最大值與分布） | `calls.prompt_chars` |
| 閘道回報的 token 數 | `calls.tokens`（命中快取的呼叫沒有送出，不計） |
| 各階段時間 | `seconds` |
| OKF 的檔數與頁數、違規 | `okf` |
| 一張主題頁的全文 | `topic_page` |
| 加入第三份文件後舊事實留在原群的比例 | `stability.kept_in_same_group` |
| 重新呼叫的次數 | 第二次的 `calls.sent` |

示範 project 名稱 `pipeline-demo`。實跑後保留，不要 `clean`。

## E4. 上下文長度的推估

| 項目 | 數字 | 標記 |
|---|---|---|
| 一次呼叫的提示上限 | 40,000 字（`prompt_chars`） | 設定值 |
| 預設 model 的上下文 | 約 200k token | 來自 model 名稱，沒有量過 |
| 中文一字的 token 數 | 約 1 | 推估 |
| 歸類時主題清單到上限的主題數 | 約 600（(40,000 − 12,000 − 約 400 字的提示詞) ÷ 每個主題約 40 字） | 推估 |
| 一群一批能裝的事實 | 約 200 筆（12,000 ÷ 每筆約 60 字） | 推估。E2 的替身事實較短，229 筆切成 2 批 |

限制：真實文件的事實長度、主題名稱的長度都還沒有量過。

後續：E5 實測了 3 份合成樣本。最長的提示 11,262 字，最多的 prompt token 6,796，都遠低於上限。

## E5. 真實模型第一次實跑：sample-01、sample-02

| 項目 | 內容 |
|---|---|
| 日期 | 2026-12-18 |
| 目的 | 用真實 model 跑整條預設 pipeline，記錄分群、知識、呼叫量與 OKF 成品 |
| 環境 | 開發用筆電上的容器。model 經內部的模型閘道。沒有 OCR 服務 |
| 資料 | `samples/sample-01.pptx`、`samples/sample-02.pptx`（合成投影片）。project `pipeline-demo` |
| 方法 | `uv run python samples/pipeline/measure.py first samples/sample-01.pptx samples/sample-02.pptx`。設定是 `run.py` 的預設值：`batch_chars` 12,000 字、`prompt_chars` 40,000 字 |
| 誰量的 | 主 session。量測一次，沒有複驗 |

發佈的成品（實測）：`okf-knowledge`、`rag-knowledge`、`naive-rag` 各一版，版本 `2026-12-18.1`。失敗的處理單位 0。

各階段時間（實測）：

| 階段 | 秒 |
|---|---|
| Extract | 0.5 |
| Densify | 70.1 |
| Cluster | 33.4 |
| Synthesize | 191.8 |
| Compose | 0.3 |
| 合計 | 365.4 |

單元與群（實測）：頁單元 19，原子事實 181。181 筆全部歸群，共 9 群。

| 群 | 成員數 |
|---|---|
| 洩漏機制與異常處理流程 | 46 |
| 驗證與成效追蹤 | 31 |
| 備忘與資料說明 | 28 |
| 改善行動與進度追蹤 | 25 |
| 根因分析 | 18 |
| 事件時間軸 | 17 |
| 缺陷分析 | 10 |
| 縮寫與術語 | 4 |
| 案件基本資料 | 2 |

知識（實測）：summary 8、point 119、conflict 4。9 群只有 8 段 summary。原因可能是下表第 4 條：被擋下的是「驗證與成效追蹤」的 summary。該頁確實沒有「摘要」段。

被擋下的陳述（實測 4 條，分類是人工判斷）：

| # | 群 | 陳述（紀錄裡的開頭） | 原因 | 分類 |
|---|---|---|---|---|
| 1 | 改善行動與進度追蹤 | 文件 B 第 10 頁 #5 為 LT-24107 #07 rework 後 C | 含引用的事實裡沒有的數字 5 | 沒有判定。5 可能是編號。沒有人核對原事實 |
| 2 | 洩漏機制與異常處理流程 | 「腔體 B」與「腔體上蓋」在 O-ring 更換前後狀態中所顯示的元件。 | conflict 要引用兩筆以上、出處（來源、頁）不同 | 擋對了。內容是描述，不是衝突 |
| 3 | 洩漏機制與異常處理流程 | 本次洩漏路徑的說明。 | 同上 | 擋對了。內容是描述，不是衝突 |
| 4 | 驗證與成效追蹤 | 本主題透過 PM 後洩漏率、缺陷數、良率、均勻度與蝕刻速率等指標的改善，以及文獻 | 含引用的事實裡沒有的代號 PM | 擋得偏嚴。PM 出現在群裡其他事實（例如「PM 後 leak rate 為 1.2」），只是不在這句引用的事實裡 |

警告（實測，只知道種類，json 沒有筆數）：

| 階段 | 出現的警告 |
|---|---|
| Densify | `fact_rejected`、`input_unaccounted` |
| Cluster | 無 |
| Synthesize | `input_unaccounted`、`insight_rejected` |
| Compose | 無 |

model 呼叫（實測）：

| 項目 | 數字 |
|---|---|
| 呼叫 | 37 次，全部送出（沒有命中快取） |
| Cluster | 擬主題 1、合併 0、歸類 1、重問 0。181 個單元都是新問 |
| Synthesize | 9 群。每批 9、summary 0、重問 7 |
| Densify | 沒有回報次數。由 37 − 2 − 16 推算是 19 次，等於頁單元數（推估） |
| 提示字數 | 最大 11,262（Cluster）、中位數 1,381、p90 3,407 |
| Synthesize 的提示字數 | 最大 3,493、中位數 2,478 |
| prompt token | 最大 6,796、合計 54,415 |
| completion token | 合計 53,193 |

提示字數的累積分布（實測，37 次）：

| 小於 | 2,000 | 5,000 | 10,000 | 20,000 | 40,000 |
|---|---|---|---|---|---|
| 次數 | 26 | 35 | 35 | 37 | 37 |

對照上限（實測）：

- 最長的提示 11,262 字。`prompt_chars` 是 40,000 字。沒有 `prompt_too_long`。
- 181 筆事實在 Cluster 只用一批（擬主題 1、歸類 1）。所以單元合計沒有超過 `batch_chars` 12,000 字。
- 沒有 `unit_clipped`、`summary_skipped`。沒有任何一次呼叫被字數上限擋下。

OKF（實測）：`okf-knowledge` 14 檔，其中 9 張主題頁。`okf.check` 違規 0。

事前推估與實際的對照：

| 項目 | 實跑前的推估 | 第一次（實測） | 加入 sample-03 後（實測，E6） |
|---|---|---|---|
| 群 | 10–16 | 9 | 18 |
| 知識 | 50–100 筆 | 131 筆 | 203 筆 |
| OKF | 多 12–18 個 `.md` | 14 檔、9 頁 | 24 檔、18 頁 |

知識比推估多。原因可能是 point 大多一筆事實一句（見下面的品質觀察）。

### 主題頁的摘錄

`topics/topic/驗證與成效追蹤.md` 的開頭（實測輸出，`sources` 只留第一筆）：

```text
---
type: "topic"
title: "驗證與成效追蹤"
sources: [{"id": "v_24519164878f-p9", "resource": "kmp:source/v_24519164878f", "title": "v_24519164878f，slide 9"}, …共 6 筆]
generated: {"by": "core.compose.okf_any/0.2.0"}
x-kmp-key: "驗證與成效追蹤"
x-kmp-part: "topics"
---

# 驗證與成效追蹤

| 欄位 | 值 |
|---|---|
| title | 驗證與成效追蹤 |
| review | none |
| members | 31 |
| description | PM 後 leak rate、缺陷數、良率、ER 與均勻度等指標改善，以及文獻與歷史機臺趨勢對照。 |

## 段落

### 重點（模型綜合，未經審核）

    # 重點（模型綜合，未經審核）

    EX-08（O-ring age 1 個月）作為 reference。

出處：[^v_24519164878f-p9]

### 重點（模型綜合，未經審核）

    # 重點（模型綜合，未經審核）

    EX-05 / EX-06 的 O-ring 已使用 3 / 4.5 個月，leak rate 為 1.4 / 2.9 mTorr/10 min，尚在 spec 內。

出處：[^v_24519164878f-p4]
```

這一頁列 58 筆：26 段 point、1 段 conflict、31 筆依據。內文列前 50 筆，其餘在 CSV 附件。

已知現象：`core.compose.okf_any` 把每段知識的標題顯示兩次。`###` 標題之下的文字框又以 `#` 開頭重複同一個標題。這一輪沒有改。

### 品質觀察（人工觀察）

主 session 讀了主題頁「驗證與成效追蹤」一頁。下面是對這一頁的觀察，不是量測。

- point 大多把單筆事實原樣重述。例如三段 point 只是圖例說明：「圖例 ■ 代表 < 2.5（OK）」。
- 全部的數字：119 段 point 對 181 筆事實，接近一對一。這一頁是 26 段 point 對 31 筆事實。
- 結論：Synthesize 目前做到有根據、可追溯，沒有做到濃縮。
- 可能的原因：
  - 提示要求每筆事實都要交代。
  - 數字核對嚴格，模型可能因此傾向照抄。
- 可能的改善方向：
  - 允許把不重要的事實列為沒用到。
  - 限制每群 point 的數量。
  - 要求一段 point 至少合併兩筆事實。

這些改善是下一輪的候選，還沒有做。

整理本紀錄時另看到一點（人工觀察，同一頁）：同一組資料有兩筆事實。例如 EX-06 的 leak rate 有表格列的一筆，也有「趨勢為 W41=2.6…」的一筆。Densify 可能把同一張表寫成兩種事實。

限制：

- 只量一次，沒有複驗。同樣的輸入再跑一次，群與知識可能不同。
- 只有 2 份合成投影片。沒有 PDF。
- 分群品質沒有評分。這份語料沒有標準答案。

## E6. 加入第三份文件：sample-03

| 項目 | 內容 |
|---|---|
| 日期 | 2026-12-18 |
| 目的 | 確認加入文件時舊的群沿用、只問新的單元，並記錄重新呼叫的次數 |
| 環境 | 同 E5 |
| 資料 | E5 的 project，加入 `samples/sample-03.pptx` |
| 方法 | `uv run python samples/pipeline/measure.py add samples/sample-03.pptx` |
| 誰量的 | 主 session。量測一次，沒有複驗 |

sample-03 是測試各種版面的合成樣本。所以新的群名是「大表格」「方格勾選」「散點圖」這類版面名稱。這反映樣本的內容，不是分群的問題。

結果（實測）：

| 項目 | 數字 |
|---|---|
| 各階段時間 | Extract 3.9、Densify 16.4、Cluster 16.5、Synthesize 95.1、Compose 0.6，合計 177.3 秒 |
| 頁單元、事實 | 31、251（新增 12 頁、70 筆） |
| Cluster | 沿用 181 個單元、新問 70 個。擬主題 1、合併 0、歸類 1、重問 0 |
| 歸群的單元 | 247。有 4 筆事實沒有歸群（E5 是 0 筆） |
| 舊單元留在原群的比例 | 1.0（181 筆）。原有 9 群的成員數都沒變 |
| 群 | 18（新增 9 群） |
| 知識 | summary 17、point 182、conflict 4，共 203 |
| Synthesize | 18 群。每批 18、summary 0、重問 8 |
| 呼叫 | 40 次，實際送出 27 次。其餘 13 次命中快取 |
| 提示字數 | 最大 5,057（Cluster）、中位數 914.5、p90 3,570 |
| Synthesize 的提示字數 | 最大 3,713、中位數 1,640 |
| prompt token（只算送出的） | 最大 4,501、合計 31,753 |
| completion token（只算送出的） | 合計 21,220 |
| OKF | 24 檔、18 頁。違規 0 |
| 成品版本 | `okf-knowledge`、`rag-knowledge`、`naive-rag` 都是 `2026-12-18.2` |

命中快取的 13 次可能來自原有 9 群：成員沒變，提示也沒變。Densify 的次數由 40 − 2 − 26 推算是 12，等於新增的頁數（推估）。

新增的 9 群：

| 群 | 成員數 |
|---|---|
| 大表格 | 33 |
| 膜厚管制 | 7 |
| 方格勾選 | 5 |
| 表格樣式 | 5 |
| 散點圖 | 4 |
| 畫布與遮蓋 | 4 |
| 表格來源 | 3 |
| 風險標記 | 3 |
| 標記結果 | 2 |

提示字數的累積分布（實測，40 次）：

| 小於 | 2,000 | 5,000 | 10,000 | 20,000 | 40,000 |
|---|---|---|---|---|---|
| 次數 | 28 | 39 | 40 | 40 | 40 |

被擋下的陳述（實測 6 條）：E5 的 4 條再出現一次，另外新增 2 條。

| 群 | 陳述 | 原因 | 分類 |
|---|---|---|---|
| 方格勾選 | 方格勾選主題提供的判定選項種類，不同出處說法不同。 | conflict 要引用兩筆以上、出處不同 | 依規則擋下。是否真的說法不同，沒有人核對 |
| 表格來源 | 機臺 XLSX-37 的膜厚中心量測值在不同出處間不一致。 | 同上 | 依規則擋下。是否真的不一致，沒有人核對 |

18 群有 17 段 summary。缺的可能仍是「驗證與成效追蹤」（E5 第 4 條）。

警告的種類與 E5 相同：Densify 有 `fact_rejected`、`input_unaccounted`。Synthesize 有 `input_unaccounted`、`insight_rejected`。json 沒有筆數。

人工觀察（整理本紀錄時讀了 `topics/topic/大表格.md`）：33 個成員裡，30 列表格各成一段 point，一段一列。這與 E5 的觀察相同：point 沒有濃縮。

限制：

- 只量一次，沒有複驗。
- 只加入一份文件。舊群的穩定度只在這一次確認。

## 還沒量的東西

- PDF：沒有設定 OCR 服務，沒有跑。
- 更大的語料：目前只有 3 份合成投影片、251 筆事實。
- 分群品質的指標：BCubed 要有標準答案的語料。真實 model 的分群還沒有評分。
- 跨批的衝突：E5、E6 每群都只有一批，沒有測到跨批的情況。
- 重跑的一致性：同樣的輸入跑兩次，群與知識是否相同。
