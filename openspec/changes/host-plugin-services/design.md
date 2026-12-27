## Context

現在 plugin 是 `plugins/` 下的目錄，`driver.make()` 以 `pipeline.install_plugin` 載入，`_plugins` 存 `名稱 -> (manifest, run, 預設設定)`。`_execute` 為每個（plugin, 處理單位）準備 `inputs`（`_inputs`）、`prev`、`cfg`，組出 `ctx`（`model`、`ocr` 經 gateway；`blob.read` 只能讀本次輸入的來源副本或 asset；`blob.put` 存成 `assets/<sha256>`；`map`；`log`、`metric` 為空實作），呼叫 `run(ctx, inputs, prev, cfg)`，再由框架驗證 payload、核對 `origin`、算出 id、lineage 與 acl 後提交。A1 5.2 已寫明「實作上 plugin 在隔離的行程中執行，SDK 把上述 handle 轉為對框架的呼叫……隔離邊界在行程」，所以把 plugin 放到另一個行程本來就在契約之內；本 change 決定的是那條邊界的形狀。

需求方的方向（D156）：每個 data project 負責人用平台的範本自己 host plugin 服務、註冊到平台，由平台的 Dagster 呼叫、監控與管理。服務內部用什麼 model、OCR、方法，平台不管（D157）。

## Goals / Non-Goals

**Goals:**
- 負責人拿範本就能把一個用現有 SDK 寫的 plugin 包成服務並啟動，plugin 的程式不改。
- 服務型 plugin 與內建 plugin 用同一份契約：同樣排序、規劃、驗證、提交，產出的 record 形狀相同。
- 平台能看出服務是否在線、換了哪個建置，並在逾時、失敗、連不上時給出確定的處理單位狀態。

**Non-Goals:**
- 服務內部的 model 與 OCR 呼叫的紀錄、快取、核准（D157）。
- 非同步的長時間呼叫；服務端的身分驗證與加密；對單一服務的並行上限。
- Dagster 的定義（在 `run-on-dagster`）。
- 把內建 plugin 改成服務（D160）。

## Decisions

### 1. 協定只有兩個端點，服務不回呼平台

```
GET  /manifest  → 200 {"manifest": {...}, "defaults": {...}, "build": "3f2a9c1e0b7d"}
POST /run       ← {"inputs": [Record…], "prev": [Record…], "cfg": {...}, "blobs": {"<名稱>": "<base64>"}}
                → 200 {"version": "0.2.0", "build": "3f2a9c1e0b7d",
                       "outputs": [{"type", "payload", "support"}…], "dropped": [{"input_id", "reason"}…],
                       "proposals": [{"replaces_id", "draft"}…], "checks": [{"level", "code", "target", "detail"?}…],
                       "metrics": {...}, "models": ["rapidocr-3.10.0"], "blobs": {"assets/<sha256>": "<base64>"}}
                → 500 {"error": "<例外類別>", "detail": "<訊息，最多 500 字>"}
```

- `manifest` 即 `manifest.yaml` 的內容（A1 5.1），`defaults` 即 `defaults.yaml`（沒有時為 `{}`）。
- 請求就是 `run(ctx, inputs, prev, cfg)` 的三個參數；回應就是 `StageResult` 的五個欄位（`dataclasses.asdict`）。範本不必另外定義資料形狀，平台也照原樣把它轉回 `Draft`、`Check`。
- 多出的欄位只有：請求的 `blobs`（取代 `ctx.blob.read`）；回應的 `version`、`build`（需求方要求每次呼叫回報）、`models`（取代 gateway 回報的 model，見 4）、`blobs`（取代 `ctx.blob.put`）。
- 不傳 project 名稱、處理單位 id、憑證、請求 id：`run()` 本來就拿不到這些，範本也用不到。

選項：(a) 服務在執行中回呼平台取 blob、存 blob（每次呼叫發一次性憑證）；(b) 一次請求帶齊、一次回應交回。選 (b)。D157 之後平台不再需要經手服務的 model 呼叫，剩下的回呼只有 blob；而 blob 在請求前就能確定（見 2），回呼只會多出憑證、平台端點與服務連回平台的網路需求。代價：請求的大小與來源檔成正比（`sample-02.pptx` 1.7 MB，base64 後約 2.3 MB）；大型 PDF 是成本所在，留 `ponytail:` 註記，量到再改成分段或回呼。`unit_of_work: project` 的 plugin（例如 `define-artifact-formats` 的 Compose）一次收到整個 project 的 reviewed view 加上 `prev`，請求大小與 project 成正比，目前只量過 document 單位（`define-artifact-formats` design 第 12 節；tasks 3.5 量測）。

平台讀回應時有大小上限（`ponytail:` 平台常數，先定 64 MB，tasks 3.2、3.5 量到實際大小後調整），讀到上限即停止讀取，該單位記為失敗（`response_too_large`，見 6）。不設上限時，一個服務就能使 Dagster 的執行行程或 `driver.run_pipeline` 的行程耗盡記憶體（threat-model T11）。

### 2. 請求帶哪些 blob

平台送出：`inputs` 中每筆 `core/source*` 的來源副本（名稱為該 record 的 id），以及每筆輸入 payload 的 `asset` 所指的檔案（名稱即 `asset` 的值）。現有 plugin 的 `ctx.blob.read` 全部落在這兩種（`extract_pptx`、`extract_render`、`extract_pdf` 讀來源；`extract_ocr`、`extract_figure`、`extract_figure_type`、`extract_table_image`、`extract_page`、`extract_marks` 讀輸入的 `asset`）。服務內 `ctx.blob.read` 讀其他名稱時丟出 `PermissionError`，比行程內（任何 `assets/*`）嚴格；這一點寫進 A1 5.2。

服務新存的 blob 由範本命名為 `assets/<sha256>`，放在回應的 `blobs`。平台**只存被本次輸出 payload 的 `asset` 引用的 blob**，未被引用的丟棄、不存：否則儲存可被任意填充，而這些 blob 不隨任何 record 撤回，A1 5.2「歸屬 project、隨 record 一起撤回」對它們不成立（threat-model T12）。被引用的 blob 由平台重新計算雜湊，名稱不符時這次的輸出全部不提交，該單位記為失敗（`blob_name_mismatch`，見 6）。不回傳媒體類型：儲存只用名稱讀取，payload 本身帶 `media_type`。

### 3. 建置識別碼併入 plugin 版本

範本的建置識別碼：環境變數 `KMP_SVC_BUILD`；沒有設定時為 plugin 目錄內所有檔案（依相對路徑排序）內容雜湊的前 12 碼。只用目錄雜湊會漏掉相依套件的升級，所以留環境變數給以映像檔部署的負責人填入映像的 digest。識別碼只能含英數、`-`、`.`。

平台把服務的 plugin 版本記為 `<manifest.version>+<build>`（semver 的建置後綴）。`_input_fp` 本來就含 `manifest["version"]`，`producer.plugin_version` 本來就取它，所以：

- 換建置 → 這個 plugin 所有處理單位的輸入指紋改變 → 重新待處理；
- 每筆 record 的 `producer.plugin_version` 記下實際產生它的建置，可以追溯；
- 不需要新的欄位或新的契約。

選項：(a) 不管建置，只看版本號；(b) `producer` 加一個 `build` 欄位；(c) 併入版本字串。選 (c)。(a) 之下負責人不改版本號就換程式時，平台以為輸出仍有效，而 record 記的版本是錯的。(b) 要改契約與指紋的算法。代價：同一份輸出在換建置後得到新的 rev（`producer` 改變，A1 1.5 第 2 點），下游會跟著重跑，與行程內 plugin 升版時相同。

每次 `POST /run` 的回應都比對 `version` 與 `build` 是否與這個行程載入的註冊內容相同；不同時這次的輸出不提交、該單位記為失敗（`build_mismatch`），並立刻以健康檢查更新註冊表；建置真的換了時輸入指紋隨之改變，該單位重新待處理，下一次以新的版本規劃（見 6）。

### 4. 服務回報 model（自填，平台不核對）

`_execute` 用「本次呼叫用過的 model」做兩件事：`origin` 為 `ocr`、`model` 時必須有（D133），以及 `producer.model`。D157 之後平台看不到服務的呼叫，所以改由回應的 `models` 提供，範本在 `ctx.model.call` 與 `ctx.ocr.*` 中自動記下，plugin 作者不用處理。這是服務自己說的，平台不核對；A1 的 `producer.model`「由 gateway 回報，plugin 不得自填」對服務型 plugin 不成立。

選項：(a) 回報 `models`；(b) 不回報，服務型 plugin 的 `origin` 核對整個略過。選 (a)：一個欄位就讓既有的核對與 `producer.model` 照常運作；(b) 之下 `producer.model` 永遠是空的。

### 5. 範本

`packages/kmp-service`，啟動方式 `python -m kmp_service <plugin 目錄> --port 8080`。只相依 `kmp-sdk` 與 `pyyaml`，HTTP 用標準函式庫的 `ThreadingHTTPServer`。範本裡的 `ctx`：

| Handle | 範本的行為 |
|---|---|
| `blob.read` / `blob.put` | 見 2 |
| `model.call` | 送往 `KMP_SVC_MODEL_URL` 的 OpenAI 相容端點 `/v1/chat/completions`（有 `KMP_SVC_MODEL_KEY` 時帶上）；回傳文字並記下回報的 model。沒有設定時呼叫即丟出例外 |
| `ocr.read` / `table` / `document` | 送往 `KMP_SVC_OCR_URL` 的 `/ocr`、`/table`、`/document`，形狀與平台現用的 OCR 服務相同；記下引擎 |
| `map` | 執行緒池，上限 `KMP_WORKERS`（預設 4），巢狀呼叫逐一執行，`models` 依項目順序記錄（與 D151 相同） |
| `log` / `metric` | 空實作（與行程內相同） |

`model.call` 與 `ocr.*` 只是預設，讓現有 plugin 不改程式就能跑；負責人要用別的方法時自己改範本，平台不管（D157）。範本不快取、不重試、不檢查 manifest 的 `models`。

`model.call` 與 `ocr.*` 遇到逾時、連不上、429、5xx 時，範本回 503，本文是 `{"error": "ServiceUnavailable", "detail"}`（D255）。`detail` 只有環境變數名稱與原因，沒有網址。其他 4xx、沒有設定位址、plugin 自己的例外仍回 500。判斷規則和 `gateway.py` 相同，範本自己寫一份。

範本不依賴 `kmp-platform`：載入 plugin 的幾行（讀 `manifest.yaml`、匯入 `__init__.py` 的 `run`）與 `ctx.map` 和平台各寫一份。SDK 目前只有介面、沒有行為，不為這兩段搬進 SDK。

### 6. 呼叫結果的處理

| 情況 | 處理單位 | 平台 |
|---|---|---|
| 200 且版本、建置相符 | 照常驗證並提交（ok） | — |
| 500 且有 `error` | 提交為失敗，check 的 `code` 為服務回報的例外類別，`detail` 為訊息 | 與行程內 plugin 丟出例外相同 |
| 太慢：讀取逾時，超過註冊的 `timeout` | **不提交**，記為 `unavailable`，check 帶 `slow: true`，`plan` 仍為 `pending`（D255，2026-12-27 改。之前是提交為失敗） | 不改 `status`。丟出 `ServiceUnavailable`，原因寫「太慢，超過註冊的逾時」 |
| 服務使用的 model 或 OCR 斷線：503 且本文的 `error` 是 `ServiceUnavailable` | 同上，沒有 `slow` | 不改 `status`：服務本身在線，其他單位照常送。原因是平台的固定文字，不採用服務寫的文字 |
| 服務有回應但回應無效：502、503、504 以外的非 200（含 3xx，平台不跟隨轉址，見 8）、本文完整但無法解析、超過大小上限（見 1）、被引用的 blob 名稱不符（見 2） | 這次的輸出不提交，記為失敗，`code` 依序為 `unexpected_status`、`bad_response`、`response_too_large`、`blob_name_mismatch` | — |
| 版本或建置不符 | 這次的輸出不提交，記為失敗（`build_mismatch`），記在這次所用的輸入指紋下 | 立刻呼叫 `check_service`（見 9） |
| 連不上：連線被拒、連線逾時、回應讀完之前連線中斷、502、504、其他的 503 | **不提交**，不動 record；`runs` 中該列記為 `unavailable` 並累計以這個輸入指紋連不上的次數，`plan` 把它當作 `pending`，不論幾次（D253） | 把註冊表的 `status` 設為 `down`；丟出 `ServiceUnavailable`（名稱與原因，不含內容），由呼叫端呈現為執行失敗 |

記為失敗的單位之後以同樣輸入不再自動執行（`plan` 為 `failed`），與內建 plugin 相同；輸入、設定或建置改變（輸入指紋改變）、或由人在 Dagster 重跑時才再執行。各列的理由：

- 例外：plugin 自己的問題，記為失敗才不會反覆送出。
- 太慢：記為失敗會讓成品少了內容而沒有人知道（D255）。負責人加快服務，或用較大的 `timeout` 重新註冊。平台放棄等待時，服務可能還在算，所以再送之前要隔一段時間。
- 服務有回應但回應無效：是這個服務對這份輸入給出的結果，與丟出例外同類。修好後換了建置（沒有設 `KMP_SVC_BUILD` 時目錄雜湊自動改變），指紋改變就會重新待處理。
- 版本或建置不符：失敗記在舊的指紋下，只擋住舊建置。`check_service` 看到新的建置時更新註冊表（見 9），指紋改變，該單位自動重新待處理一次；服務的 `GET /manifest` 與 `POST /run` 一直回報不同的建置時，註冊不變，該單位停在失敗，不會反覆送出。
- 連不上：不是服務對這份輸入的結果，記為失敗會讓服務恢復後仍要人一格一格重跑，所以不提交。代理同時把 `status` 設為 `down`：觸發用的 sensor 立刻不再為這個服務送出新的執行；下一次健康檢查連得上時，狀態由 `down` 變回 `up`、`up_since` 改變，`run-on-dagster` 的 sensor 立刻再觸發每個未提交的單位。所以服務一直在線（健康檢查從沒看到它不在線，例如服務被某份輸入弄垮後由主機立刻重啟）時，這些單位也接得起來。
- 不會無限重試：連不上時，每次再觸發都要先經過「代理看到連不上、健康檢查看到在線」。太慢與服務使用的 model 斷線時，`up_since` 不變，sensor 等 `services.RETRY_AFTER`（10 分鐘、60 分鐘）再觸發（D256）。同一個單位以同一個指紋滿 3 次後，sensor 不再觸發（`services.AUTO_RETRIES`），由人重跑。單位仍是 `pending`，不記為失敗，補完之前不能發佈受影響的成品（D253，2026-12-27 改。之前是第 3 次記為失敗）。會一再重演的是「某份輸入使服務崩潰」（D153 的 pdfium segfault 就是這類），3 次足以與一次性的中斷區分。`ponytail:` 次數是常數，有需要再改成註冊時設定。

`_execute` 目前把所有例外記為失敗，要讓 `ServiceUnavailable` 穿過去；`plan` 目前把指紋相同而狀態不是 `ok` 的列都視為 `failed`，要把 `unavailable` 排除在外。

### 7. 逾時

每個服務註冊時給 `timeout`（秒，預設 600，與 gateway 對外呼叫相同），平台以它作為 `POST /run` 的讀取逾時。長時間的呼叫先由負責人在註冊時加長；非同步（送出後輪詢）列為之後再做，等實際遇到超過 HTTP 連線能撐住的時間再設計。

### 8. 註冊、啟用與移除

註冊表 `control.services`：`name`、`url`、`project`（註冊它的 data project）、`timeout`、`manifest`、`defaults`、`build`、`status`、`up_since`、`by`、`at`。

`pipeline.register_service(url, *, project, timeout=600, by)`：
1. `GET /manifest`；
2. 用 `install_plugin` 的同一組檢查：`profile.validate(manifest, defaults, {})`、`_check_internal`、同階段不得形成循環；另外：`stage` 不得為 `acquire`（上傳由平台進行，服務拿不到 `ctx.source`）、名稱不得與內建 plugin 相同、名稱的 `.` 換成 `_` 後不得與其他 plugin 相同（Dagster 的 asset 名稱只允許英數與底線）、`build` 的字元限制；
   位址的檢查（threat-model T15）：`GET /manifest` 回 3xx 時拒絕註冊——平台呼叫服務時一律不跟隨轉址（註冊、健康檢查、`POST /run` 都是），所以實際送達的位址就是註冊的位址；`url` 的主機（解析後的位址）與埠和平台自己的端點（`KMP_GATEWAY_URL`、`KMP_OCR_URL`、`KMP_EMBED_URL`、PostgreSQL、MinIO、Milvus、Dagster 的介面）相同時拒絕註冊；
3. 寫入註冊表並裝進 `_plugins`，`run` 是一個代理函式：組出 2 的請求、送出、依 6 處理、把回應轉回 `StageResult`。

每個平台行程（`driver.make()`、Dagster 的每次執行）啟動時從註冊表載入所有服務。

**名稱、重新註冊與移除**（規則一律取預設拒絕）：

- 名稱全平台唯一。其他 project 以已註冊的名稱註冊時拒絕（`name_taken`），不論先註冊者是否在線。
- 同一個名稱由同一個 project 再註冊即為更新。但已有其他 project 啟用它時，更新若改了 `url`，拒絕（`consent_required`，列出已啟用的 project 名稱）：那些 project 同意的是原來的位址（threat-model T16）。要改，先由那些 project 關閉，或移除後重新註冊。`url` 不變的更新照常進行。
- `remove_service(name, by)` 在同一個交易內：每個 data project 依 `storage.retire` 讓它的輸出不再是現行輸出（與關閉選用 plugin 相同）；把這個名稱從每個 project 的現行設定中刪除，各存一個新的設定版本（`by` 為移除者，`set_profile` 本來就記錄）；刪除註冊。刪除設定有兩個理由：一是殘留的 `{<name>: {enabled: true}}` 會讓之後同名的新服務（任何 project 都可以再註冊這個名稱）沿用舊的同意；二是 `profile.save` 對設定中任何未安裝的名稱都拒絕整份設定（「未安裝的 plugin」），不刪的話這些 project 在移除之後連其他項目都存不了設定。
- 移除之後、重新註冊之前，設定中寫這個名稱一律被拒（沿用「未安裝的 plugin」）；以 `rollback_profile` 回到含這個名稱的舊版本同樣被拒，要先去掉該項再存。重新註冊後，其他 project 的啟用狀態從預設（不啟用）開始。

啟用（D158，待需求方確認）：服務型 plugin 只在註冊它的 project 預設啟用；其他 project 由自己的設定 `{<name>: {enabled: true}}` 啟用（沿用 `set_profile`，它本來就記錄是誰、何時改的）。在非註冊者的 project，不論是否選用，都可以再關閉。

原本的機密等級上限（D158 中「註冊時標明可收的最高等級、請求中有超過的不送出、記 `classification_above_service`」）已移除（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）：註冊表沒有 `max_classification`，代理不依 record 的 `classification` 決定送不送。內容能不能送到某個服務，現在只由「這個 project 有沒有啟用它」決定；規劃者建議由資料負責人在為 project 啟用服務時決定（解讀，待需求方確認，見 `design-notes.html` 第 12 節「D177 後續：送往服務與外部 model 的把關」）。請求中 record 的 `classification` 欄位照常帶出（暫定保留為資料負責人自填的標籤，平台不解讀；D177 解讀，待確認）。

### 9. 健康檢查

`pipeline.check_service(name)`：`GET /manifest`，逾時 5 秒。
- 連不上或非 200 → `status = down`；
- 回應的 `manifest`（版本除外）與 `defaults` 與註冊的不同 → `status = changed`，要重新註冊才再呼叫（type、階段、設定的形狀可能都變了，不能自動套用）；
- 只有版本或建置不同 → 更新註冊表的版本與建置（處理單位隨之重新待處理，見 3），`status = up`；
- 其餘 → `status = up`；由其他狀態變成 `up` 時記下 `up_since`。

除了健康檢查，代理在 `POST /run` 連不上時也把 `status` 設為 `down`（見 6），所以「代理看到連不上、下一次健康檢查連得上」一定會留下一次由 `down` 變 `up` 的紀錄。

誰、多久呼叫一次由 `run-on-dagster` 決定（一個 Dagster sensor）。平台本身不因 `status` 擋下呼叫：狀態可能過時，以實際呼叫的結果為準（6）。

### 10. 內建 plugin 不變（D160，需求方 2026-12-09 回覆「都沒問題」，已確認）

`plugins/` 下的 plugin 仍由 `install_plugin` 載入、在平台行程內執行、經平台 gateway（快取、紀錄、核准清單照舊）。2026-12-09 需求方同意拿掉 plugin 隔離行程（D176，原話：「好」）：內建 plugin 由平台團隊審核、在平台行程內執行，「無憑證、無網路」不再由環境強制，靠審核；經 gateway 是 `ctx` 的行為，不受影響。兩種 plugin 共用 `run()` 的簽名、manifest 與 `StageResult`；同一個 plugin 目錄可以直接以範本啟動成服務，這也是 tasks 裡的等價性檢驗。

### 11. 服務型 plugin 的輸出另做的兩項檢查

`_execute` 對所有 plugin 照常檢查出處、交代、`core/` type 的 schema 與 `origin`。對服務型 plugin 另加兩項（內建 plugin 不變，見 10）：

- **輸出的 type 須在 manifest 的 `output_types` 內**（threat-model T9）。不在其中的 Draft 不提交，記 error `undeclared_output_type`，其餘輸出照常（與 `payload_schema` 相同的處理）。註冊時的循環檢查與 `_check_internal` 都以 manifest 為準，不檢查實際輸出就等於沒有檢查。
- **support 的 `within` 須落在上游的範圍內**（threat-model T10）：`within` 的 region 須在該上游 record 的 locator 的 region 內、range 須在其 range 內。不符的那一筆 support 移除，記 warning `within_out_of_range`；移除後沒有 support 時照既有規則記 `empty_support`、不提交。這就是 `pipeline._locators` 的 `ponytail:` 註記寫的「plugin 來自不受信任的來源時要加」。

## D157 的後果（照寫，不補機制）

- 服務內的 model 與 OCR 呼叫平台看不到：沒有呼叫紀錄、沒有依 project 的計量、沒有快取（D125 的「改提示詞只重送受影響的呼叫」對服務型 plugin 不成立，由服務自己決定）、沒有核准清單（manifest 的 `models` 只是宣告）。
- 追溯只到 plugin 與建置：`producer.plugin_version` 可信到「平台呼叫的是哪個建置」，`producer.model` 是服務自填。
- 內容送進服務之後去了哪裡（哪個 model 服務、是否留存、記在哪些日誌）由服務負責人負責；平台只控制「送給哪個服務、哪些 project」（D158 仍有效的啟用部分；等級上限已移除，D177）。
- 平台的強制重跑（`refresh`，D125）對服務型 plugin 只是重新呼叫一次，服務內是否讀快取平台控制不了。

## Risks / Trade-offs

- [請求內嵌來源檔，大檔的記憶體與傳輸成本] → 先量 `sample-pdf-01-scan.pdf`；註記改成分段的門檻。
- [服務沒有身分驗證，誰能連到服務就能叫它處理內容；平台也無法確認回應來自註冊的服務] → 列為不在範圍內；公司網路與部署方式確定後再定。
- [代理在 `_execute` 的執行緒池內同步等待，慢服務會佔住 `KMP_WORKERS` 的名額] → `driver.run_pipeline` 之下會拖慢同一輪。在 Dagster 之下每次執行只有一個處理單位，但每次服務型執行在等待期間（最長為註冊的 `timeout`，預設 600 秒）佔住全平台 `max_concurrent_runs` 的一格，影響所有 project（`run-on-dagster` design 第 9 點；是否另設上限待需求方確認）。
- [`unit_of_work: project` 的服務型 plugin，請求大小與 project 成正比] → `define-artifact-formats` 的 Compose 是第一個這樣的情況（該 change design 第 12 節）；tasks 3.5 量測，太大時才改成分段或回呼。
- [原列：等級上限以整個請求中最高者判斷，project 單位的服務只要 project 內有一份高於上限的文件，整個單位就不送出] → 因 D177 不再是問題（等級上限已移除）。
- [啟用之後，該 project 的全部內容都會送到服務，平台不再依內容區分] → 同一個 project 內有不該送出的內容時，靠資料負責人不啟用該服務，或把那些內容拆到別的 project／artifact（規劃者建議，待確認，見 `design-notes.html` 第 12 節「D177 後續」兩項）。（2026-12-10 加註：「拆成不同 artifact」作為給不同對象不同範圍的做法，已由 D178 第 (2) 點確認（需求方 2026-12-10，原話：「好 都按照你的建議」：grant 只到 artifact，不同範圍拆成不同 artifact）。但服務收到的是 project 的內容，不是 artifact；拆 artifact 只改變誰拿得到成品，不改變送到服務的範圍，要不送出仍須拆 project，這一半仍待確認。）
- [服務改了 manifest 卻沒改建置（設了固定的 `KMP_SVC_BUILD`）] → 健康檢查比對整份 manifest，標為 `changed`；兩次檢查之間送出的呼叫無法察覺。
- [換建置使下游全部重跑] → 與 plugin 升版相同；負責人只改註解也會觸發。可接受，等實際遇到再看要不要讓服務宣告「輸出不變」。

## Migration Plan

新增的套件、資料表與函式，內建 plugin 的行為不變。不用時不註冊任何服務即可；移除時刪掉 `packages/kmp-service`、`services.py` 與資料表。

## Open Questions

- D158、D159 待需求方確認（D160 已於 2026-12-09 確認，需求方原話：「都沒問題」）。其他待需求方決定的事項（身分驗證與傳輸加密、服務留存內容、服務內混放、D122 的審核、OCR 服務是否開放給服務直接呼叫）集中在 `design-notes.html` 第 12 節。
- 誰算 data project 的「負責人」：control plane 目前沒有這個概念，註冊與啟用只記 `by`，不檢查權限。
- 服務與平台之間的網路：平台能否直接連到各負責人的服務（目前平台與內部主機的服務之間是通的）。
- 第一個服務上線的門檻（2026-12-09 架構審查的建議）：上線前 D158 中「預設只對註冊者啟用、其他 project 明確啟用」的部分已確認；註冊只由平台團隊執行；D122（換部件須平台團隊審核）與「服務可取代選用的內建 plugin」的牴觸一併決定。D158 的等級上限部分已依 D177（平台不再處理機密等級，2026-12-09）從本 change 移除。見 `design-notes.html` 第 12 節「架構審查（2026-12-09）」第 13 項。
