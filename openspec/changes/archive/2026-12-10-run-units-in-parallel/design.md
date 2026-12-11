## Context

Pipeline 沒有「從頭跑到尾」的流程 [D113]：`plan()`／`pending()` 列出待處理的（plugin, 處理單位），`run_unit()` 執行一個並原子提交。M1 由 `driver.run_pipeline` 以迴圈一輪一輪呼叫：每輪取最上游階段中狀態為 `pending` 的項目，一個接一個執行，跑完再重新 `plan()`。M2 改由 Dagster 呼叫同樣兩個函式 [D112–D115]。

處理單位目前只有 document 與 project 兩種（`plan()` 的 ponytail 註記）。`sample-02` 是一份文件，所以 Extract 的每個 plugin 只有一個單位；單位之間能同時執行的，只有同一輪中彼此沒有 type 關係的 plugin（例如 OCR 與圖片分類），以及多份文件。

資料庫連線：`config.pg()` 以 `@cache` 回傳行程內唯一一條 psycopg 連線（autocommit）。`storage.commit` 用 `with pg().transaction()`。psycopg 的連線本身有鎖，單一語句可以跨執行緒，但交易屬於連線：一個執行緒在提交時，別的執行緒在同一條連線上的語句（例如 gateway 的快取寫入）會落進那個交易。MinIO 用戶端（urllib3 的連線池）可跨執行緒共用。OCR 服務（`deploy/ocr/server.py`）是 `ThreadingHTTPServer`，但辨識以鎖一次一張。

## 量測（改動前，`sample-02`，只跑 Extract）

`tests/conformance/extract_timing.py`，全新 project（快取是空的），逐一呼叫 `run_unit`：牆鐘 291 秒，11 輪。

| 輪 | 執行的 plugin | 秒 | 對外呼叫 |
|---|---|---|---|
| 1 | render | 7.1 | — |
| 2 | pptx | 0.6 | — |
| 3 | ocr、figure_type | 46.5 | OCR 29 次 38.5 秒；視覺 model 19 次 7.9 秒 |
| 4 | table_image | 10.1 | 表格辨識 3 次 10.0 秒 |
| 5 | marks | 69.9 | model 30 次 69.3 秒（每頁一次加重問） |
| 6 | highlight | 23.7 | model 12 次 |
| 7 | figure | 93.0 | 視覺 model 33 次 |
| 8 | page | 37.4 | model 10 次 |
| 9–11 | figure、highlight、page 因 `before` 互讀再跑一次 | 0.5 | 全部命中快取 |

結論：(1) 對外呼叫的時間（約 280 秒）幾乎等於牆鐘時間，框架本身（plan、儲存）合計不到 10 秒；(2) 一份文件時每輪幾乎只有一個 plugin，只有第 3 輪有兩個沒有相依的 plugin 可以重疊（最多省 7.9 秒）；(3) 時間在 plugin 內部逐張、逐頁的循序呼叫：figure 33 次、marks 30 次、OCR 29 次，彼此獨立。

### 改動後（2026-12-08，`<OCR_HOST>` 無其他使用者）

`extract_timing 1 4 1 4`，各為全新 project：逐一 231.6、240.9 秒；並行度 4 為 226.3、226.4 秒（約 −4%，全部來自第 3 輪 ocr 與 figure_type 重疊：44.6／44.8 → 39.5／38.6 秒）。四次都在同一 project 以另一種方式、全部吃快取重跑，record 與 checks **逐筆相同**。

`ctx.map` 版的 figure_type、ocr（只用於量測，放在暫存目錄）：figure_type 19 次呼叫 5.8 → 2.7 秒；ocr 一次 41.1 秒（與原本相同，OCR 服務一次辨識一張）、另一次 11.4 秒（差異未查明；這段期間 OCR 服務在 00:01 UTC 被重啟、`server.py` 有更新）。同一段期間 `/table` 對部分圖片回 400，table_image 失敗，所以變體的整體牆鐘時間不可與上面比較。

## Goals / Non-Goals

**Goals:**
- 不改變輸出的前提下降低 Extract 的牆鐘時間：同一份輸入、相同的 model 回覆，平行與逐一執行的 record 與 checks 逐筆相同、順序相同。
- 並行度可設定、有上限，不壓垮 gateway 與 `<OCR_HOST>` 的 OCR 服務。
- 一個單位失敗不讓其他單位的結果遺失；錯誤指出是哪個單位。
- `run_unit` 維持可單獨呼叫（M2 的 Dagster 用它）。

**Non-Goals:**
- 不改既有 plugin（它們採用 `ctx.map` 由各自的負責人做）。
- 不做 Dagster、不做跨行程的總量限制（屬於 gateway，M2）。
- 不改 `plan()` 的輪次語意。

## Decisions

寫入 `design-notes.html` 的 D151。

### 1. 兩層都做：處理單位層執行，plugin 內部只提供機制
選項：(a) 只在 driver／pipeline 層同時執行多個處理單位；(b) 只在 plugin 內部同時處理多張圖片；(a)+(b)。
量測顯示時間幾乎都在 plugin 內部逐張等待 model 與 OCR 回覆，框架本身（plan、讀寫儲存）只佔幾秒；而 `sample-02` 一份文件，(a) 只能讓同一輪沒有相依的 plugin 重疊。所以 (a) 對多份文件有效、對單一文件有限，真正的槓桿在 (b)。採 (a)+(b)：(a) 這次就生效；(b) 以 `ctx.map` 提供機制，由框架決定並行度，plugin 不自己開執行緒（自己開的執行緒框架看不到，無法限制總量，也無法保證 `producer.model` 與輸出順序）。

### 2. 單位層：同一輪同時執行，依 plan 的順序提交
選項：(i) 保留輪次，同一輪的項目以執行緒池同時執行，依 `plan()` 的順序逐一提交；(ii) 動態排程：任一單位提交後立刻重新 `plan()`，把新變成 `pending` 的項目送進池子，不等整輪結束。
採 (i)。理由：輸出要逐筆相同。`storage.records` 依提交順序（`seq`）回傳，下游讀到的輸入順序、`lineage.inputs` 的順序都由它決定；(ii) 的提交順序取決於誰先跑完，輸入順序就會變。(i) 的提交順序與逐一執行完全一樣，同一輪的項目在逐一執行時本來就互不影響（同一輪的 `pending` 之間沒有 type 相符或 `before` 的關係，否則下游會是 `wait`；document 單位的輸入只讀自己的單位）。代價是每輪等最慢的項目；(ii) 留到 M2 由 Dagster 的 asset 相依處理，屆時下游讀輸入時依 plugin 的執行順序排序即可不依賴提交順序。

`run_units(project, todo)` 先把所有項目送進池子，再依 todo 的順序取結果、在呼叫的執行緒提交。提交仍是 `run_unit` 的同一段程式（抽成 `_commit`）。`run_unit` 不變。

### 3. 失敗
Plugin 的例外本來就在 `_execute` 裡轉成該單位的 failed 與 check（target 為單位），不影響其他單位。框架本身的錯誤（儲存、網路）以前會直接中斷迴圈；平行時先把其餘單位提交完，再丟出第一個錯誤，並以 `add_note` 註明（plugin, 處理單位）。不把框架錯誤記成單位失敗：那樣會寫入輸入指紋，`plan()` 會當成「同樣的輸入已失敗」而不再重試。

### 4. 資料庫連線每個執行緒一條
選項：共用一條連線加全域鎖；連線池（psycopg_pool，需新增套件）；每個執行緒一條（`threading.local`）。採最後者：不加套件，交易不會混到別的執行緒的語句。執行緒池在行程內共用、不隨每輪重建，所以連線數有上限：主執行緒 1 條，加上兩個池（處理單位、`ctx.map`）各 `KMP_WORKERS` 條。

### 5. `ctx.map(fn, items)`
回傳依 `items` 的順序；任一項的例外照常丟出（plugin 沒攔下時，整個單位失敗，與逐一時相同）。`fn` 內的 model 與 OCR 呼叫記在該項自己的清單，結束後依項目順序併入，所以 `producer.model`（最後一次呼叫的 model）不受完成先後影響。`fn` 內再呼叫 `ctx.map` 時逐一執行，免得池子的執行緒都在等彼此而卡住。用另一個執行緒池（`kmp-map`），與處理單位的池分開，同樣是避免互等。

`fn` 只回傳值、不改共用狀態（例如往外層的 `checks` append），這是使用規則而不是框架能檢查的事，寫在 SDK 的註解與 A1。

### 6. 並行度：一個設定 `KMP_WORKERS`，同時也是對外呼叫的上限
選項：處理單位數與 `ctx.map` 的項目數各一個設定；或一個設定，並另以號誌限制「同時對外的呼叫數」。採一個設定：處理單位的池、`ctx.map` 的池、以及包住 `gateway.call`、`gateway.ocr`、`gateway.table` 的號誌都用它。號誌是真正的保護：不論呼叫來自哪一層、巢狀多深，同一行程同時送往 gateway 與 OCR 服務的請求都不超過它（命中快取的呼叫也佔一個名額，只是很快放掉）。號誌放在 pipeline 的 context 而不是 gateway：gateway 是別人的檔案，而且平台自己的 embedding 呼叫不需要經過它。預設值 4：OCR 服務一次只辨識一張（伺服器端的鎖），送更多只是排隊；視覺 model 由 vLLM 批次處理，4 個同時進行可以重疊而不至於拖慢其他使用者。平行的實測數字取得後再調整（見回報）。

### 7. 快取的並發
同一 project 內兩個單位同時送出完全相同的請求（例如兩份文件含同一張圖）時，兩者都沒命中快取、都送出。結果相同（temperature 0），只是多花一次；逐一執行時第二次會命中。可接受，未處理。

## Risks / Trade-offs

- [輸出順序依賴提交順序] → 決策 2 保證提交順序不變；`tests/test_parallel.py` 與 `extract_timing` 以同一 project、全部吃快取的重跑逐筆比對。
- [model 回覆本身不逐字重現] → 不同 project（不吃快取）之間的差異來自 model，不是平行化；量測腳本分開列出。
- [其他 session 同時使用 gateway 與 OCR 服務] → 實測的牆鐘時間有雜訊；逐一與平行交錯執行各兩次。
- [`tests/test_sdk.py` 檢查 context 的 handle 清單與 A1 一致] → 新增 `map` 後需同步 A1 第 5.2 節與該測試（由主 session 合併）。
- [`plugin` 在 `fn` 內改共用狀態] → 規則寫在 SDK 與 A1；之後採用 `ctx.map` 的 plugin 各自的單元測試要以假的 `ctx.map` 逐一執行，與真的同時執行結果相同。

## Migration Plan

不需要遷移：資料格式不變。`KMP_WORKERS=1` 即回到一次一個（處理單位、項目、對外呼叫都是一個）。
