## Context

D112–D114 已決定：Dagster 只負責排程，record、lineage 與「是否需要執行」由平台決定（D112）；每個階段各自由上游的變化觸發（D113）；以處理單位分割（D114）。D115 的「一份通用定義、plugin 在步驟內載入」由 D156、D159 修正：plugin 可以是各 data project 負責人 host 的服務，Dagster 上每個 plugin 一個節點，註冊後重新載入定義。D155（個別 plugin 不成為節點）被 D159 取代。

平台現有 `plan(project)`（每個（plugin, 處理單位）的狀態：`ok`、`pending`、`wait`、`failed`、`dead`）、`run_unit(project, plugin, unit)`（執行一格並原子提交）、`run_units` 與 `driver.run_pipeline`（以迴圈代替排程）。`host-plugin-services` 讓已註冊的服務成為 `_plugins` 中的一員（`run` 為代理），並提供 `check_service`；在那之前本 change 只有內建 plugin。

Dagster 的用法依 2026-12 的官方文件（1.13）確認：`DynamicPartitionsDefinition`；`SensorResult(run_requests, dynamic_partitions_requests)`；`RunRequest(run_key, partition_key, asset_selection)`，其中 run key「確保所有 sensor 評估之間每個 run key 只建立一次執行」；每次 sensor 評估的分割增減建議不超過 25K；asset key 的每一段只能是英數與底線；`dagster.yaml` 的 `concurrency.runs.max_concurrent_runs`；`DagsterGraphQLClient.reload_repository_location(name)`「重新載入 code location 內的所有 repository」（`shutdown_repository_location` 已標為 2.0 移除）。官方文件沒有寫明 reload 是否重新匯入 Python 模組、重新產生 `Definitions`，社群討論有「reload 只更新介面上的資訊」的說法；這點在 tasks 2.6 以測試確認後才算成立。

## Goals / Non-Goals

**Goals:**
- 在筆電上以 `dagster dev` 驅動平台，介面上看得到「plugin × 處理單位」的狀態，能只重跑一格。
- 註冊一個服務後不改程式、不重新部署，它就出現在介面上並被呼叫；服務不在線時介面上看得到。
- 產出與 `driver.run_pipeline` 相同。

**Non-Goals:**
- k8s、pod 隔離（D176 後內建 plugin 的隔離不再是目標）；gateway 端跨行程的呼叫上限；對單一服務的並行上限。
- 強制重跑、試跑、人工審核經由 Dagster。
- 以 group 為處理單位（等 Cluster 有 plugin）。
- 取代 `driver.run_pipeline`：測試與 conformance 腳本仍用它。

## Decisions

1. **每個 plugin 一個 asset（D159，待需求方確認）。** 選項：(a) 每個階段一個 asset，步驟內跑完該階段的 plugin（D155）；(b) 每個 plugin 一個 asset；(c) 每個階段一個 asset，步驟內以動態輸出展開成子步驟。選 (b)：需求方要 Dagster「call 這些 service 並 monitor 與管理」，(a) 之下服務不是 Dagster 看得到的東西，失敗、耗時、重跑都只能在 metadata 裡找；(c) 的子步驟在 asset 的狀態表上仍看不到。平台的單位本來就是（plugin, 處理單位）——`plan` 的鍵、`run_unit` 的參數、`runs` 表的主鍵都是——所以 (b) 不需要新的平台入口來執行，直接用 `run_unit`。代價：(i) 註冊或移除服務會改變 Dagster 的定義，要重新載入（第 6 點）；(ii) 執行數變多：Extract 目前有 11 個 plugin，一份 pptx 約 10 個會執行（`formats` 排除 PDF 的解析），就是約 10 次執行、10 次行程啟動（第 7 點與 Risks）。

   asset key 為 `[<階段>, <plugin 名稱的 . 換成 _>]`（例：`["extract", "core_extract_pdf"]`），因為 asset key 只允許英數與底線；換成底線後撞名的服務在註冊時就被拒絕（`host-plugin-services`）。上下游：同階段依平台的 `_deps`；階段內沒有同階段上游的 plugin，以最近一個有 plugin 的上游階段的所有 plugin 為上游；Extract 的上游為 Acquire。這只用於畫圖，觸發完全由 sensor 依 `plan` 決定。

2. **分割鍵是 `<project>/<處理單位>`，所有 asset 共用一個動態分割（沿用）。** 以 project 為單位的 plugin（目前只有 `compose_chunks`）的處理單位是平台既有的 `p_<key>`，它也是一個分割鍵，不需要第二套分割。代價：表中有空格（文件在 Compose 沒有內容、`p_<key>` 在 Extract 沒有內容；服務只在啟用它的 project 有內容），空格不會被觸發。不用多維分割：最多兩維且動態維度有限制，而 project 與文件都會增加。分隔字元由實作時以測試確認 Dagster 接受；不接受 `/` 時改用其他不會出現在 project 名稱中的字元。

3. **平台只加兩個薄入口。**
   - `control.data_projects() -> [name]`。
   - `pipeline.pending_runs(project) -> [(plugin, unit, token)]`：`plan` 中狀態為 `pending` 的項目，`token` 是該項目的輸入指紋（`_input_fp`，`plan` 判斷 `pending` 時已經算出）。只列 `pending`，不列 `wait`：`wait` 的項目在上游提交後會變成 `pending`，由下一次 sensor 觸發。
   執行一格就是既有的 `run_unit`。原本為「一個階段 × 一個處理單位」設計的 `run_stage` 不再需要。`plan` 每次計算整個 project；文件數量大時是成本所在，留 `ponytail:` 註記，等量到再改成只算需要的部分。

4. **一個 sensor，以 run key 去重，不查詢進行中的執行（沿用去重的做法）。** 選項：每個階段一個 sensor（原設計）、每個 plugin 一個、全部一個。選全部一個：每個 `RunRequest` 本來就以 `asset_selection` 指定 asset，多個 sensor 只會讓每個都各算一次 `plan`。sensor 每次對所有 data project 取 `pending_runs`，登記尚未存在的分割，對每一項回報 `RunRequest(asset_selection=[key], partition_key, run_key)`：
   - run key 為 `<asset>:<分割鍵>:<token>:<這個單位上一次執行的時間>`，沒有執行過時沒有最後一段（D256，2026-12-27 改。之前服務型 plugin 加的是 `up_since`）。只用 token 不夠：移除來源後，輸入可能和更早的一次相同（D254）。
   - 服務型 plugin 的服務狀態不是 `up` 時不回報。

   執行中、或已經以同樣輸入跑過的項目，Dagster 不會再建立執行。plugin 失敗時平台已記下「以這份輸入失敗」，`plan` 的狀態是 `failed`，不會再被回報。服務型 plugin 的各種結果如何接回來（處理方式在 `host-plugin-services` design 第 6 節）：
   - 服務有回應但回應無效（無法解析、超過大小上限、blob 名稱不符、其他非 200）：平台記為失敗，與 plugin 失敗相同，不再被回報；換建置後 token 改變才再觸發。
   - 版本或建置不符：平台記為失敗並立刻做一次健康檢查；建置真的換了時註冊表更新、token 改變，下一次 sensor 以新的 run key 回報。
   - 連不上：平台不提交，token 不變，並把服務的狀態設為 `down`，所以從下一次 sensor 起不再回報它的項目。下一次健康檢查連得上時狀態變回 `up`、`up_since` 改變，sensor 立刻重新觸發每個未提交的單位，不必人一格一格重跑。服務一直在線時也一樣：狀態由代理設為 `down`，不依賴健康檢查剛好在服務停止的那段時間執行。
   - 服務太慢、服務使用的 model 斷線（D255），以及內建 plugin 的 LLM、OCR、embedding 斷線超過約 5 分鐘（D247）：平台沒有「恢復」的訊號。sensor 在第 1 次之後等 10 分鐘、第 2 次之後等 60 分鐘再回報（`services.RETRY_AFTER`、`pipeline.retry_at`，D256）。
   - 不會無限重試：同一個執行結果只有一個 run key。同一單位以同一指紋斷線或太慢滿 3 次後不再被回報，由人在介面重跑。單位仍是待處理，不記為失敗（D253）。

   換建置時 token 本身就變了。代價：平台本身的錯誤（儲存連不上、行程被殺）而沒有提交時，token 不變，不會自動再觸發，要從介面手動重跑；與「不自動重試」一致，等實際遇到再加。

5. **健康檢查是一個 sensor（監控）。** 每 60 秒對每個已註冊的服務呼叫 `check_service`，不發起任何執行；有服務不是 `up` 時回傳 `SkipReason`，內容只列服務名稱與狀態，所以在 Dagster 介面的 sensor 紀錄上就看得到哪些服務不在線、哪些 manifest 變了需要重新註冊。選項：(a) sensor；(b) 由平台另起排程；(c) Dagster 的 asset check。選 (a)：不需要另一個常駐的程式；(c) 綁在 asset 的物化上，服務不在線時正好沒有物化可以掛。代價：sensor 的紀錄不是告警，沒有人看就不會被發現；告警等之後有監控平台再接。

6. **註冊後重新載入定義。** 定義在模組載入時由 `driver.make()` 產生（安裝 `plugins/` 下的 plugin、從註冊表載入服務），再對 `_plugins` 逐一產生 asset。`python -m kmp_dagster register <url> --project … [--timeout …]` 與 `remove <name>` 先呼叫平台的 `register_service`、`remove_service`，成功後以 `DagsterGraphQLClient.reload_repository_location` 重新載入 code location。只換建置不需要重新載入：asset 不變，變的是 token。代價：註冊之後、重新載入之前，平台已經知道服務但 Dagster 還沒有它的 asset，這段時間不會被觸發；重新載入失敗時指令回報失敗，服務留在註冊表，可以再執行一次重新載入。
   每個 Dagster 執行的行程啟動時也會重新產生定義，可能比 code location 新（中間有註冊）；被移除的服務的 asset 若仍有執行排在佇列中，該執行因找不到 plugin 而失敗。可接受：移除是少見的人工操作。

7. **失敗的判定在 asset 內。** `run_unit` 回傳後，狀態不是 `ok` 時 asset 先記 metadata 再丟出 `dg.Failure`（描述只含 plugin 名稱、處理單位與 check 的 code）。選用的 plugin 失敗也標為失敗：每個 plugin 已是自己的節點，介面上應如實顯示；它不擋下游是平台 `plan` 的規則，與 Dagster 的狀態無關。`ServiceUnavailable` 包成描述只含服務名稱與原因的 `dg.Failure`；平台本身的其他例外只取例外類別。原始訊息不進 Dagster（見 8）。

8. **不外流內容靠三件事（沿用）。** metadata 只由 `run_unit` 的回傳值組成（只有 plugin、階段、處理單位、狀態與筆數）；例外只取類別名稱或平台定義的原因；平台與 plugin 不寫標準輸出（`ctx.log` 是空實作）。服務端的日誌在服務負責人那邊，不進 Dagster。以一個測試掃描 Dagster instance 的事件紀錄確認。

9. **同時執行數（沿用）。** `dagster dev` 之下每個執行是一個行程，各有自己的 `KMP_WORKERS` 上限，所以內建 plugin 對外呼叫的總量是「同時執行數 × `KMP_WORKERS`」。repo 內附 `deploy/dagster/dagster.yaml`，`max_concurrent_runs: 2`；README 說明兩個數字的關係。

   服務型 plugin 的執行**佔全平台 `max_concurrent_runs` 的一格**：每次執行是一個行程，在 `POST /run` 回應之前一直佔著，最長為服務註冊的 `timeout`（預設 600 秒），另加行程啟動的時間。服務內的並行由負責人決定，與這一格無關。後果：
   - 預設只有 2 格，所有 project、所有 plugin 共用。兩個慢的或掛住（接受連線但不回應）的服務型執行就使全平台的其他執行——包含其他 project 的內建 plugin——排隊最久 10 分鐘；佇列中同一個掛住的服務的後續執行每個都再等滿逾時，直到健康檢查（`GET /manifest` 逾時 5 秒，每 60 秒）把它標為 `down`、觸發 sensor 不再回報為止。已在佇列中的仍會執行。
   - 逾時的單位維持待處理，最多自動執行 3 次（D255、D256）。所以一個太慢的單位最多占用一格 3 × `timeout`，預設 30 分鐘。N 個單位都太慢時，占滿 2 格的時間約 N × 3 × `timeout` ÷ 2。兩次之間隔 10 分鐘與 60 分鐘，其他執行可以排進來。
   - 一個 project 啟用的服務會拖慢與它無關的 project（threat-model T18、responsibilities 第 3 節第 9 項）。

   是否對服務型執行另設上限，**待需求方確認**，本 change 不加機制。選項：(a) 不另設，維持共用 2 格，只在 README 寫明上述後果；(b) 以 Dagster 依標籤的同時執行數限制（`tag_concurrency_limits`，設定的寫法實作時以官方文件確認），sensor 為服務型執行加上標籤，讓它們合計最多佔 `max_concurrent_runs - 1` 格，保留至少一格給內建 plugin；可再加「每個服務最多 1 格」；(c) 調高 `max_concurrent_runs`，但內建 plugin 對外呼叫的總量隨之增加（上一段）。建議 (b)：只是設定檔與一個標籤，不改平台；(a) 在第二個 project 的服務上線後就不夠，(c) 解決的是另一個問題。

10. **Acquire 是外部 asset（沿用）。** 上傳由平台的 API 進行；以 `AssetSpec` 呈現。分割由 sensor 在第一次看到文件時登記。

## Risks / Trade-offs

- [每個 plugin × 處理單位啟動一個行程；Extract 的 plugin 多半只需幾秒，啟動成本可能比執行還大] → tasks 3.6 量每次執行的啟動耗時與總耗時，與 `driver.run_pipeline` 比較；太大時改用 Dagster 的行程內執行器或一次執行帶多個分割，屆時再決定。
- [`plan` 每個 sensor 週期對每個 project 算一次] → sensor 間隔預設 30 秒；註記上限。Sensor 的評估時間有上限（數值依部署設定，實作時確認），project 多時要量。
- [Dagster 建議每個 asset 的分割不超過 100,000 個] → 文件數接近時要改分割方式；併入 D114 的待檢驗。
- [reload 是否重新產生定義沒有官方文件明說] → tasks 2.6 先以測試確認；不成立時改為重新啟動 code location 的行程，並在 README 寫明。
- [執行紀錄成為內容的儲存] → 第 8 點的測試；README 註明不要把標準輸出導入 Dagster。
- [Dagster 的相依套件多，`uv.lock` 變大] → 只有 `kmp-dagster` 相依它，平台與 plugin 不受影響。
- [同一格可能並行執行兩次（2026-12-09 架構審查；讀程式的推論，**未實測**）] run key 含輸入指紋；一格執行中時上游提交新的輸出，`pending_runs` 會以新的指紋、新的 run key 再請求一次，同一個（plugin, 處理單位）就有兩次執行同時進行。`storage.commit` 先把該格的舊輸出設為非現行再插入新輸出，在 PostgreSQL 預設的 read committed 下，後提交的交易看不到先提交的交易剛插入的列，兩組輸出可能都成為現行。→ 建議：`commit` 開頭以（project, plugin, 處理單位）取 transaction-level advisory lock，並重新比對輸入指紋，與 `runs` 中已提交的不同時放棄這次提交（tasks 3.8）。待需求方決定，見 `design-notes.html` 第 12 節「架構審查（2026-12-09）」 第 9 項。
- [Dagster 的執行狀態與平台的 `runs` 表會分歧（2026-12-09 架構審查）] 平台本身的錯誤而沒有提交時 Dagster 記為失敗、`plan` 仍為 `pending`；由人在介面上重跑成功後，Dagster 舊的失敗紀錄仍在。→ 建議明定「正確的狀態以平台的 `plan()` 為準，Dagster 只是排程與呈現」，並寫進 README（第 10 項）。
- [誰觸發發佈未定義（2026-12-09 架構審查）] 本 change 沒有發佈；`define-artifact-formats` 的 Risks 寫「發佈由 Dagster 安排在 pipeline 空閒時」，與 D113「發佈是 project 的明確動作」不一致。→ 建議發佈維持人工觸發，本 change 不排發佈；待需求方決定（第 10 項）。

## Migration Plan

新增的套件與入口，不改既有行為。不用時不啟動即可；移除時刪掉 `packages/kmp-dagster` 與 `deploy/dagster/`。

## Open Questions

- D159（每個 plugin 一個節點）待需求方確認；不採用時回到 D155 的做法，服務只出現在 metadata。
- 平台本身的錯誤是否自動重試（第 4 點）。
- 是否對服務型執行另設同時執行數上限（第 9 點，待需求方確認；建議以標籤限制）。
- 執行數變多之後，單機的 `dagster dev` 是否撐得住 pilot 的文件量（第 1 點的代價）。
- 同一格並行兩次時的防護（Risks；建議 `commit` 取 advisory lock 並重比指紋），以及正確狀態以 `plan()` 為準、發佈維持人工觸發：見 `design-notes.html` 第 12 節「架構審查（2026-12-09）」 第 9、10 項。
- 告警：健康檢查與失敗只記在 Dagster 的 sensor 紀錄與執行狀態，沒有接收者（第 5 點）；見同一節第 12 項。
