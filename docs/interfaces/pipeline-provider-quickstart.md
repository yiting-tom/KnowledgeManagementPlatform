# Pipeline 提供者快速上手：從範本到成品被 MCP 查到

| | |
|---|---|
| 狀態 | 可執行（2026-12-10）。註冊、呼叫、Dagster 已實作；grant、發佈把關、取用紀錄、撤回還沒有 |
| 讀者 | pipeline 提供者：要把自己的 pipeline 階段架成服務、交給平台排程的團隊 |
| 程式 | [`packages/kmp-service`](../../packages/kmp-service/README.md)（範本）、`packages/kmp-platform/src/kmp_platform/services.py`（註冊與呼叫）、`packages/kmp-dagster`（Dagster）、[`samples/graphrag/e2e_service.py`](../../samples/graphrag/e2e_service.py)（示範） |
| 設計 | `openspec/changes/host-plugin-services/`、`openspec/changes/run-on-dagster/` |

```text
提供者的服務（kmp_service 範本）        平台
  GET  /manifest  ◀──── 註冊（python -m kmp_dagster register）、每 60 秒的健康檢查（sensor kmp_health）
  POST /run       ◀──── Dagster 的 asset（一個 plugin × 一個處理單位）→ pipeline.run_unit → 驗證回應 → 提交紀錄
                         Compose 完成 → artifact.publish_parts → artifact.build → 四種型別的部件 → artifact.release → kmp_platform.mcp_server
```

## 1. 一個指令看完整條路

```text
docker compose -f deploy/compose.yaml up -d          # PostgreSQL、MinIO、Milvus（已在跑就略過）
uv sync                                              # 會裝上 Dagster
uv run python samples/graphrag/e2e_service.py        # 約 15 秒
uv run python samples/graphrag/e2e_service.py clean  # 刪掉示範的資料
```

腳本依序做這幾件事：

1. 以範本啟動三個服務：GraphRAG（`samples/graphrag/service`，埠 8091）、OKF（`service_okf`，8092）、AAS（`service_aas`，8093）。每個服務是另一個行程。
2. 建 data project `graphrag-svc-demo`，把三個服務註冊給它。
3. 上傳 `sample-01.pptx`、`sample-02.pptx`。
4. 評估 Dagster 的觸發用 sensor，執行它請求的 asset，直到沒有請求。
5. 發佈並 release 五份成品：`graphrag-svc-demo/graphrag`（5 個部件）、`okf`（4 個）、`aas`（4 個）、`naive-rag`（1 個）、`hybrid-rag`（2 個）。
6. 以 MCP 客戶端啟動 `kmp_platform.mcp_server`，GraphRAG、OKF、AAS 三份成品各查一輪。

Naive RAG 與 Hybrid Search RAG 的三種查法（`keyword`、`vector`、`hybrid`）要另外執行 `uv run python samples/graphrag/rag.py service --fake`。說明見 [`naive-and-hybrid-rag-artifacts.md`](naive-and-hybrid-rag-artifacts.md)。

結束時停掉三個服務、移除註冊。成品與 data project 留著，`clean` 才刪。

要在 Dagster 介面上看結果時，改用 `keep`：

1. 照第 2.3 節設定 `DAGSTER_HOME`、`KMP_PLUGINS`、`KMP_DAGSTER_PROJECTS=graphrag-svc-demo`，啟動 `dagster dev`。
2. 執行 `uv run python samples/graphrag/e2e_service.py keep`。執行紀錄寫進 `DAGSTER_HOME` 的 instance。三個服務與註冊在腳本結束後留著。
3. 在介面上按 Reload definitions。Lineage 頁出現三個服務型 Compose 的 asset，Runs 頁有 10 次執行。

要停掉時，`kill` 腳本印出的三個 pid，再對每個服務執行 `python -m kmp_dagster remove <名稱>`。註冊留著時，`tests/test_services.py` 的 `test_service_dagster_publish_mcp` 會失敗（`name_taken`），因為它要註冊同名的服務。介面各頁的意義見 `slides-developer.html` 的「Dagster」一節。

實際輸出（節錄，2026-12-10，三個服務都註冊時的一次執行）：

```text
[1] 服務已啟動：http://127.0.0.1:8091（python -m kmp_service samples/graphrag/service）
[1] 服務已啟動：http://127.0.0.1:8092（python -m kmp_service samples/graphrag/service_okf）
[1] 服務已啟動：http://127.0.0.1:8093（python -m kmp_service samples/graphrag/service_aas）
[2] 已註冊 graphrag.compose.graphrag：版本 0.1.0+0472781c4f78、階段 compose、處理單位 project、output_types 5 種、project graphrag-svc-demo、狀態 up
[2] 已註冊 graphrag.compose.okf：版本 0.1.0+0339a19242ce、階段 compose、處理單位 project、output_types 5 種、project graphrag-svc-demo、狀態 up
[2] 已註冊 graphrag.compose.aas：版本 0.1.0+94593c4ba3b6、階段 compose、處理單位 project、output_types 5 種、project graphrag-svc-demo、狀態 up
[3] 已上傳 sample-01.pptx、sample-02.pptx
[4] Dagster materialize（asset、分割 <project>/<處理單位>、狀態）：
  extract/core_extract_pptx          graphrag-svc-demo/v_c32f94331c99         ok     outputs=85
  extract/core_extract_pptx          graphrag-svc-demo/v_fafbc261e08f         ok     outputs=253
  extract/core_extract_blocks        graphrag-svc-demo/v_c32f94331c99         ok     outputs=4
  extract/core_extract_blocks        graphrag-svc-demo/v_fafbc261e08f         ok     outputs=40
  densify/core_densify_basic         graphrag-svc-demo/v_c32f94331c99         ok     outputs=9
  densify/core_densify_basic         graphrag-svc-demo/v_fafbc261e08f         ok     outputs=10
  compose/core_compose_chunks        graphrag-svc-demo/p_cd6b2b572ce7         ok     outputs=19
  compose/graphrag_compose_aas       graphrag-svc-demo/p_cd6b2b572ce7         ok     outputs=214
  compose/graphrag_compose_graphrag  graphrag-svc-demo/p_cd6b2b572ce7         ok     outputs=103
  compose/graphrag_compose_okf       graphrag-svc-demo/p_cd6b2b572ce7         ok     outputs=169
    共 10 次執行，2.7 秒
[5] 已發佈並 release graphrag-svc-demo/okf@2026-12-10.1：
    bundle       files       29 筆  composer graphrag.compose.okf
    links        graph      104 筆  composer graphrag.compose.okf
    search       retrieval   18 筆  composer graphrag.compose.okf
    catalog      rdb         18 筆  composer graphrag.compose.okf
[5] 已發佈並 release graphrag-svc-demo/aas@2026-12-10.1：
    structure    graph      159 筆  composer graphrag.compose.aas
    properties   rdb         30 筆  composer graphrag.compose.aas
    documents    files        6 筆  composer graphrag.compose.aas
    descriptions retrieval   19 筆  composer graphrag.compose.aas
[5] 已發佈並 release graphrag-svc-demo/graphrag@2026-12-10.1：
    entities     graph       61 筆  composer graphrag.compose.graphrag
    attributes   rdb         28 筆  composer graphrag.compose.graphrag
    passages     retrieval   19 筆  composer core.compose.chunks
    communities  retrieval   12 筆  composer graphrag.compose.graphrag
    sources      files        2 筆  composer graphrag.compose.graphrag
[6] 經 MCP 查詢（kmp_platform.mcp_server，stdio）：

>>> search {"artifact": "graphrag-svc-demo/graphrag", "part": "communities", "text": "O-ring 更換週期", "top_k": 3}
{"status": "ok"}
  {"item_id": "p_cd6b2b572ce7/a-cccfe09b", "score": 3.3757…, "content": {"key": "community:v_fafbc261e08f/p1", "part": "communities",
   "refs": [{"key": "alarm:ALM-2031", "part": "entities"}, {"key": "lot:LT-24107", "part": "entities"}, …
```

三個 `graphrag_compose_*` 的紀錄（103、169、214 筆）由服務產生，平台驗證後提交。每筆的 `producer.plugin_version` 是 `0.1.0+<建置識別碼>`。

## 2. 自己做一次

### 2.1 寫 plugin

複製 [`packages/kmp-service/example/`](../../packages/kmp-service/example/)，改三個檔：

| 檔案 | 要寫的內容 |
|---|---|
| `manifest.yaml` | 名稱（全平台唯一，不能與內建 plugin 相同）、版本、階段、`input_types`、`output_types`、`unit_of_work` |
| `__init__.py` | `run(ctx, inputs, prev, cfg)`，回傳 `StageResult(outputs=[Draft(type, payload, support)])` |
| `defaults.yaml` | 選填：設定的預設值 |

GraphRAG 服務就是這樣做的：`samples/graphrag/service/manifest.yaml` 是自己的 manifest，`__init__.py` 與 `defaults.yaml` 指向 `plugins/compose_graphrag` 的同一份程式。

你的 plugin 是 Compose 時，部件怎麼設計、`refs` 怎麼寫、發佈前平台檢查什麼，見 [`compose-guide-graphrag.md`](compose-guide-graphrag.md)。協定與註冊的完整規則見 [`plugin-service-onboarding.md`](plugin-service-onboarding.md)。

### 2.2 啟動服務

```text
uv run python -m kmp_service samples/graphrag/service --port 8091
```

```text
$ curl -s http://127.0.0.1:8091/manifest
{"manifest": {"name": "graphrag.compose.graphrag", "version": "0.1.0", "stage": "compose", …}, "defaults": {…}, "build": "c6fa794c7c1c"}
```

### 2.3 開 Dagster、建 project、註冊

```text
export DAGSTER_HOME=$HOME/.kmp-dagster && mkdir -p $DAGSTER_HOME && cp deploy/dagster/dagster.yaml $DAGSTER_HOME/
export KMP_PLUGINS=extract_pptx,extract_blocks,densify_basic,compose_chunks   # 要裝的內建 plugin；不設時裝全部（要 gateway）
export KMP_DAGSTER_PROJECTS=my-project                                        # sensor 只看這些 project；不設時看全部
uv run dagster dev -m kmp_dagster.definitions -p 3000                         # 介面：http://127.0.0.1:3000
```

另開一個終端機（同樣的環境變數）：

```text
uv run python -c "
from kmp_platform import control, pipeline, storage
control.init(); storage.create_project(control.create_data_project('my-project', catalog_listed=False))"
uv run python -m kmp_dagster register http://127.0.0.1:8091 --project my-project --timeout 60
```

```text
已註冊 graphrag.compose.graphrag
重新載入 kmp_dagster.definitions：SUCCESS
```

註冊後 Dagster 重新載入定義，介面的 Assets 頁多出 `compose/graphrag_compose_graphrag`。以 GraphQL 查到的 asset 清單：

```text
['acquire/core_acquire_upload', 'compose/core_compose_chunks', 'compose/graphrag_compose_graphrag',
 'densify/core_densify_basic', 'extract/core_extract_blocks', 'extract/core_extract_pptx']
```

`python -m kmp_dagster remove graphrag.compose.graphrag` 之後再查，`compose/graphrag_compose_graphrag` 就不見了。

### 2.4 上傳、讓 sensor 跑

```text
uv run python -c "
from kmp_platform import control, pipeline
control.init()
for s in ['sample-01.pptx', 'sample-02.pptx']: pipeline.upload('my-project', 'samples/' + s, classification='C', owner='me')"
uv run dagster sensor start kmp_trigger -m kmp_dagster.definitions
uv run dagster sensor start kmp_health -m kmp_dagster.definitions
```

也可以在介面的 Automation 頁打開這兩個 sensor。`kmp_trigger` 每 30 秒問平台哪些（plugin, 處理單位）可以執行，一格一個執行。以下是 project 名為 `graphrag-svc-demo` 時實際的執行紀錄：

```text
SUCCESS extract/core_extract_pptx          graphrag-svc-demo/v_448b589b176d
SUCCESS extract/core_extract_pptx          graphrag-svc-demo/v_5aa11b0fcbc1
SUCCESS extract/core_extract_blocks        graphrag-svc-demo/v_448b589b176d
…
SUCCESS compose/core_compose_chunks        graphrag-svc-demo/p_cd6b2b572ce7
SUCCESS compose/graphrag_compose_graphrag  graphrag-svc-demo/p_cd6b2b572ce7
```

停掉服務後，`kmp_health` 的紀錄（介面上 sensor 的 tick）：

```text
SKIPPED 不在線或需重新註冊：graphrag.compose.graphrag: down
```

服務不在線時 `kmp_trigger` 不送它的執行。服務回來、健康檢查看到 `up` 之後，沒提交的單位自動再送一次。

### 2.5 發佈、做加工版本、release、用 MCP 查

這三步目前沒有指令，由 Python 呼叫（部件清單沿用示範的 `PARTS`）：

```text
uv run python -c "
from kmp_platform import artifact, control
from samples.graphrag.e2e_service import PARTS
control.init()
artifact.publish_parts('my-project', 'my-project/graphrag', PARTS)
version = artifact.build('my-project/graphrag')
artifact.release('my-project/graphrag', version, by='my-project'); print(version)"
```

`publish_parts` 只存內容版本。`build` 從它做出加工版本，回傳 `<內容版本>-b<N>`，例如 `2026-12-25.1-b1`（D235）。取用方還讀不到。`release` 選擇取用方讀哪個加工版本。release 之前要檢查內容時，用 `artifact.parts('my-project/graphrag', published=True)` 取得最新完成的加工版本與部件位置，用 `artifact.notes('my-project/graphrag')` 讀它的說明與警告。圖部件沒有節點時，`publish_parts` 照常發佈並顯示警告（D277）。要退回舊版時，以舊的版本再呼叫一次 `release`（D236）。

有設定 `KMP_EMBED_URL` 時，`build` 為平台的 `rag_chunks` 部件建 dense 向量，並記下 model（D237）。`build` 失敗時再執行一次就好，不用重新發佈，寫完的部件會沿用。MCP `search` 不給 `mode` 時，對有向量的部件用 `vector`，對沒有向量的部件用 `keyword`。`mode=hybrid` 也只用於有向量的部件。查詢時 embedding 服務不能用，平台改用 `keyword` 回答，並在 `mode_reason` 寫原因（D264）。

MCP 客戶端的設定與工具見 [`graphrag-end-to-end.md`](graphrag-end-to-end.md) 第 2 節。

## 3. 平台怎麼對待服務的回應

服務的回應是信任邊界。平台在提交之前做這些檢查，不合格的一律不提交：

| 情況 | 該單位 |
|---|---|
| 連不上（連線被拒、連線逾時、502、504、其他的 503） | 不提交，維持待處理，服務標為 `down`。服務恢復在線後自動重送。同一份輸入滿 3 次後不再自動重送，要由人重跑，仍是待處理。補完之前不能發佈受影響的成品（D253） |
| 太慢：超過註冊的 `--timeout`（預設 600 秒） | 不提交，維持待處理，服務仍是 `up`。10 分鐘後重送，第 2 次之後等 60 分鐘，滿 3 次後由人重跑。同樣擋住發佈（D255、D256）。請加快服務，或用較大的 `--timeout` 重新註冊 |
| 服務使用的 model 或 OCR 斷線（範本回 503，`error` 是 `ServiceUnavailable`） | 和太慢相同（D255） |
| plugin 丟出例外（500） | 失敗，code 是例外的類別 |
| 其他狀態碼（含轉址，平台不跟隨） | 失敗，code `unexpected_status` |
| 本文不是 JSON，或形狀不對 | 失敗，code `bad_response` |
| 回應超過 64 MB | 失敗，code `response_too_large` |
| 回報的版本或建置與註冊的不同 | 失敗，code `build_mismatch`。立刻做一次健康檢查 |
| 輸出引用的 blob 名稱與內容的雜湊不符 | 失敗，code `blob_name_mismatch` |
| 輸出的 type 不在 manifest 的 `output_types` | 那一筆不提交，code `undeclared_output_type` |
| `support` 的 `within` 超出上游的範圍 | 那一筆依據移除，code `within_out_of_range` |

之後照內建 plugin 的規則驗證：出處、共用 type 的 schema、`origin`。

註冊時也會檢查：manifest 的形狀、與 `install_plugin` 相同的檢查（設定、階段內部 type、循環）、名稱不能與內建 plugin 相同、`.` 換成 `_` 後不能與其他 plugin 相同、其他 project 已註冊同名時拒絕（`name_taken`）、`GET /manifest` 回轉址時拒絕、位址是平台自己的端點時拒絕。

## 4. 目前的限制

- **沒有權限把關**：MCP server 直接讀登記與儲存。grant、取用紀錄、review 過濾、撤回都還沒有。
- **服務沒有身分驗證，也沒有加密**。平台無法確認回應真的來自註冊的服務。
- **發佈不在 Dagster 裡**：照 `run-on-dagster` 的設計，發佈維持人工觸發。沒有指令，要用 Python 呼叫 `artifact.publish_parts`、`artifact.build` 與 `artifact.release`。
- **只有 `document` 與 `project` 兩種處理單位**。
- **別的 project 要用你的服務**：預設不送。對方以 `set_profile(<project>, {<服務名稱>: {enabled: true}})` 啟用。啟用後要關掉時，要從設定中刪掉這一項，不能寫 `enabled: false`（非選用的 plugin 不能關閉）。
- **註冊沒有權限檢查**：control plane 沒有「負責人」，任何能執行指令的人都能註冊。
- **Dagster 的執行數**：一格一個執行，`dagster dev` 之下每個執行另起一個行程。啟動成本還沒量。服務型的執行在等待回應期間佔 `max_concurrent_runs`（預設 2）的一格。一個太慢的單位最多占用一格 3 × `--timeout`（D256）。
- **同一格可能同時執行兩次**：執行中上游又提交新的輸出時，sensor 會以新的 run key 再送一次。提交時沒有加鎖（`run-on-dagster` tasks 3.8，待決定）。
- **服務內部的 model 呼叫平台看不到**：沒有紀錄、計量、快取。`producer.model` 是服務自己填的。
