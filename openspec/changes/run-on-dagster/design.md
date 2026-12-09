## Context

D112–D115 已決定：Dagster 只負責排程，record、lineage 與「是否需要執行」由平台決定（D112）；每個階段各自由上游的變化觸發（D113）；每個階段一個 asset、以處理單位分割（D114）；一份通用定義，plugin 在步驟內載入（D115）。平台現有 `plan(project)`（每個 plugin × 處理單位的狀態）、`run_units`（同時執行並依序提交）與 `driver.run_pipeline`（以迴圈代替排程）。Dagster 的用法依 2026-12 的官方文件（1.13，支援 Python 3.11–3.14）確認：`DynamicPartitionsDefinition`、`SensorResult(run_requests, dynamic_partitions_requests)`、`RunRequest(partition_key, run_key)`、`dagster.yaml` 的 `concurrency.runs.max_concurrent_runs`。

## Goals / Non-Goals

**Goals:**
- 在筆電上以 `dagster dev` 驅動現有平台，介面上看得到「階段 × 處理單位」的狀態，能只重跑一格。
- 產出與 `driver.run_pipeline` 相同。
- 之後搬到 k8s（每個步驟一個 pod）時，定義不必重寫。

**Non-Goals:**
- k8s、pod 隔離、依 project 給憑證；gateway 端跨行程的呼叫上限。
- 強制重跑、試跑、人工審核經由 Dagster。
- 以 group 為處理單位（等 Cluster 有 plugin）。
- 取代 `driver.run_pipeline`：測試與 conformance 腳本仍用它。

## Decisions

1. **個別 plugin 不成為 Dagster 的節點（D155）。** 選項：(a) 一個步驟跑完一個階段對一個單位的所有 plugin；(b) 每個 plugin 一個 asset；(c) 步驟內以動態輸出展開成子步驟。選 (a)。(b) 之下安裝 plugin 會改變 Dagster 的定義，違反 D115；(c) 的子步驟各自啟動行程，而同階段的 plugin 多半是幾秒的程式，且順序已由平台依類型推導，交給 Dagster 是重複。代價：介面上看不到單一 plugin 的耗時與狀態，只在 metadata 看到每個 plugin 的狀態與筆數。

2. **分割鍵是 `<project>/<處理單位>`，所有階段共用一個動態分割。** 以 project 為單位的 plugin（目前只有 `compose_chunks`）的處理單位是平台既有的 `p_<key>`，它也是一個分割鍵，所以不需要第二套分割，也不需要分割之間的對應。代價：表中會有空格（例如文件在 Compose 沒有內容、`p_<key>` 在 Extract 沒有內容），空格不會被觸發。不用多維分割：Dagster 的多維分割最多兩維且動態維度有限制，而 project 與文件都會增加。分隔字元由實作時以測試確認 Dagster 接受；不接受 `/` 時改用其他不會出現在 project 名稱中的字元。

3. **新的平台入口只有兩個，都建立在 `plan` 上。**
   - `pending_stages(project) -> [(stage, unit, token)]`：`plan` 中狀態為 `pending` 的項目依（階段, 單位）分組，`token` 是這些項目輸入指紋的雜湊。只列 `pending`，不列 `wait`：`wait` 的項目會在同一次 `run_stage` 內跟著跑完。
   - `run_stage(project, stage, unit) -> [{plugin, status, outputs, checks}]`：重複「取 `plan` 中這個階段、這個單位狀態為 `pending` 的項目 → `run_units`」直到沒有，與 `driver.run_pipeline` 的迴圈相同，只是範圍縮到一格。
   `plan` 每次計算整個 project；文件數量大時是成本所在，留 `ponytail:` 註記，等量到再改成只算一個單位。

4. **以 run key 去重，不查詢進行中的執行。** sensor 每次都回報所有 `pending` 的項目，run key 為 `<stage>:<分割鍵>:<token>`。執行中、或已經以同樣輸入跑過的項目，Dagster 不會再建立執行。plugin 失敗時平台已記下「以這份輸入失敗」，`plan` 的狀態是 `failed` 而不是 `pending`，所以不會再被回報。代價：執行因平台本身的錯誤（儲存連不上、行程被殺）而沒有提交時，token 不變，不會自動再觸發，要從介面手動重跑。這與「不自動重試」一致，但這類錯誤其實適合重試；等實際遇到再加。

5. **失敗的判定在 asset 內。** `run_stage` 回傳後，若有非選用的 plugin 狀態不是 ok，asset 先記 metadata 再丟出 `dg.Failure`（描述只含 plugin 名稱與處理單位）。平台本身的例外包成只含例外類別的 `dg.Failure`，原始訊息不進 Dagster（見 6）。

6. **不外流內容靠三件事。** metadata 只由 `run_stage` 的回傳值組成（它本來就只有 id 與筆數）；例外只取類別名稱；平台與 plugin 目前不寫標準輸出（`ctx.log` 是空實作）。以一個測試掃描 Dagster instance 的事件紀錄確認。之後 `ctx.log` 有實作時，它的去處不得是 Dagster 的執行紀錄。

7. **同時執行數。** `dagster dev` 之下每個執行是一個行程，各有自己的 `KMP_WORKERS` 上限，所以總量是「同時執行數 × `KMP_WORKERS`」。repo 內附 `deploy/dagster/dagster.yaml`，`max_concurrent_runs: 2`；README 說明兩個數字的關係。跨行程的精確上限屬於 gateway（不在範圍內）。

8. **行程啟動時載入 plugin。** `kmp_dagster` 模組載入時呼叫 `driver.make()`（檢查 gateway 設定、初始化 control、安裝 `plugins/` 下的 plugin），與驗收測試相同；每個執行的行程都會重新載入模組，所以新 plugin 在下一次執行生效。

9. **Acquire 是外部 asset。** 上傳由平台的 API 進行，不是 Dagster 的工作；以 `AssetSpec` 呈現，讓關係圖完整。分割由 Extract 的 sensor 在第一次看到文件時登記。

## Risks / Trade-offs

- [每個處理單位每個階段啟動一個行程，文件多而每份很快時，啟動成本佔比高] → 本機先量；之後可改為一次執行帶多個分割。
- [`plan` 每個 sensor 週期對每個 project 算一次] → sensor 間隔預設 30 秒；註記上限。
- [Dagster 建議每個 asset 的分割不超過 100,000 個] → 文件數接近時要改分割方式（例如依 project 分開定義）；取得 pilot 的資料量後再看，列入 D114 的待檢驗。
- [執行紀錄成為內容的儲存] → 第 6 點的測試；README 註明不要把標準輸出導入 Dagster。
- [Dagster 的相依套件多，`uv.lock` 變大] → 只有 `kmp-dagster` 相依它，平台與 plugin 不受影響。

## Migration Plan

新增的套件與入口，不改既有行為。不用時不啟動即可；移除時刪掉 `packages/kmp-dagster` 與 `deploy/dagster/`。

## Open Questions

- 平台本身的錯誤是否自動重試（第 4 點）。
- 公司的 k8s 是否允許每個步驟一個 pod 並依 project 給憑證（D115，沿用）。
