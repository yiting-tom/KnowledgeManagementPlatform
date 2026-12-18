# 實驗紀錄：預設 pipeline（主題分群、主題綜合、知識 Compose）

本檔記可引用的數據。每一筆寫明日期、目的、環境、資料、方法、結果、誰量的、限制。新的實驗加在最後。設計與契約見 [`../interfaces/default-pipeline.md`](../interfaces/default-pipeline.md)。決策見根目錄 `design-notes.html` 的 D197–D204。

標記：

- **實測**：在平台或程式上實際跑出的數字。
- **推估**：由實測數字計算或由規則算出的數字，沒有實際跑過。

共同的環境：開發用筆電上的容器（PostgreSQL、MinIO、Milvus 各一個，`deploy/compose.yaml`）。平台程式在同一台筆電上執行。沒有 embedding 服務，檢索只用 BM25。沒有 OCR 服務（`KMP_OCR_URL` 沒有設定）。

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

## E3. 真實模型：沒有實跑

| 項目 | 內容 |
|---|---|
| 日期 | 2026-12-18 |
| 結果 | **沒有實跑**。模型閘道連不上：兩次連線檢查各在 15 秒、20 秒逾時（可能需要 VPN）。依規定不繞路 |
| OCR | 沒有設定 `KMP_OCR_URL`。實跑時只能跑 PPTX 樣本 |

閘道連得上之後的重跑步驟：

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
