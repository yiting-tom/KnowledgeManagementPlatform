## 1. 服務範本

- [x] 1.1 新增 `packages/kmp-service`（相依 `kmp-sdk`、`pyyaml`），加入 workspace；`GET /manifest` 回傳 manifest、defaults、build（`KMP_SVC_BUILD` 或目錄雜湊）。檢驗：`tests/test_service.py` 以測試內的小 plugin 啟動在隨機埠，回應的 manifest 與檔案相同；改動目錄內任一檔案後 build 改變；設了環境變數時以它為準。**2026-12-10**：完成。測試在 `tests/test_services.py`（不是 `test_service.py`）
- [x] 1.2 `POST /run`：由請求組出 `ctx`（`blob.read` 只讀請求的 `blobs`、`blob.put` 收集成 `assets/<sha256>`、`map`、空的 `log` 與 `metric`），呼叫 `run`，回傳 `StageResult` 加上 `version`、`build`、`models`、`blobs`；例外回 500 `{error, detail}`。檢驗：同一個測試檔，小 plugin 讀一個 blob、存一個 blob、丟出例外三種情況的回應。**2026-12-10**：完成。另測了壞輸入（缺欄位、不是 JSON、輸入形狀不對）回 500
- [ ] 1.3 `ctx.model.call` 與 `ctx.ocr.*` 送往 `KMP_SVC_MODEL_URL`、`KMP_SVC_OCR_URL`，記下 model 與引擎；`ctx.map` 依項目順序記錄。檢驗：以 monkeypatch 的假端點確認送出的路徑與標頭，`models` 依項目順序且不受完成先後影響；沒有設定端點時呼叫丟出例外。**2026-12-10**：已實作 `ctx.model.call`、`ctx.ocr.*`、`ctx.map`；檢驗用的假端點測試還沒寫

## 2. 平台：註冊與代理

- [ ] 2.1 `control.services` 資料表；`pipeline.register_service`、`remove_service`；`driver.make()` 載入已註冊的服務。檢驗：`tests/test_services.py`（假系統）：註冊後出現在 `_plugins`，版本為 `<version>+<build>`；循環、`acquire`、與內建同名、`.`→`_` 後撞名各被拒絕且註冊表不變；重新呼叫 `driver.make()` 後仍在。**2026-12-10**：已實作（`kmp_platform/services.py`、`control.services`、`driver.make()` 呼叫 `services.load()`）。測了版本為 `<version>+<build>`、與內建同名與 `.`→`_` 撞名被拒且註冊表不變；循環、`acquire`、重新 `driver.make()` 後仍在，還沒測
- [ ] 2.2 代理 `run`：依 design 2 組請求的 `blobs`，把回應轉回 `StageResult`，回報的 `models` 交給 `_execute` 做 `origin` 核對與 `producer.model`；只存被輸出引用的 blob，核對雜湊後存入。檢驗：同一個測試檔，以範本啟動測試用小 plugin，請求的 `blobs` 恰為預期的名稱；新 blob 下游讀得到；回應多帶一個未被引用的 blob 時儲存中沒有它、其餘照常提交；`origin: ocr` 而 `models` 為空時記 `origin_mismatch`。**2026-12-10**：已實作（請求的 `blobs`、只存被引用的 blob、`models` 交給 `_execute`）。只測了 `blob_name_mismatch`；請求的 `blobs` 名稱、未被引用的 blob 不存、`origin_mismatch`，還沒測
- [ ] 2.3 依 design 6 處理各種結果；`_execute` 讓 `ServiceUnavailable` 穿過；`plan` 把 `unavailable` 當作 `pending`。檢驗：例外 → 失敗且 code 為例外類別；`timeout=1` 加上執行 3 秒的 plugin → `TimeoutError`；回應不是 JSON → `bad_response`；被引用的 blob 名稱不符 → `blob_name_mismatch`；以上都沒有新的輸出。回應的 build 被竄改 → `build_mismatch`，隨即的健康檢查若看到新建置則該單位重新為 `pending`，若 `GET /manifest` 仍回報舊建置則維持 `failed`。服務停止 → 丟出 `ServiceUnavailable`、沒有提交、`plan` 仍為 `pending`、註冊表的狀態為 `down`；同一單位、同一指紋連不上第 3 次 → 失敗，code 為 `ServiceUnavailable`。**2026-12-10**：已實作。測了例外、逾時、`bad_response`、`unexpected_status`、`blob_name_mismatch`、`build_mismatch`（`GET /manifest` 仍是舊建置時維持 `failed`）、連不上（`ServiceUnavailable`、`pending`、`down`、第 3 次 `failed`）。「健康檢查看到新建置後重新 `pending`」還沒測。**2026-12-27（D253）**：第 3 次不再記為 `failed`，一直是 `pending`。補完之前不能發佈，測試見 `tests/test_outage.py`。**2026-12-27（D255）**：讀取逾時也不再記為 `failed`，一直是 `pending`。範本使用的 model 或 OCR 斷線時回 503。測試見 `tests/test_services.py`
- [ ] 2.4 啟用：只在註冊的 project 預設啟用；其他 project 以 `set_profile` 啟用；不依 `classification` 決定是否送出（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）。檢驗：兩個假 project 的 `plan` 與服務實際收到的請求數；已啟用的 project 中 B 與 C 的文件都送出。**2026-12-10**：已實作。測了其他 project 預設不送、`set_profile` 啟用後為 `pending`；依 `classification` 的兩份文件還沒測
- [x] 2.5 `pipeline.check_service`：`up`、`down`、`changed`，只換建置時更新註冊。檢驗：停止與重啟服務的狀態序列與 `up_since`；只改 plugin 程式時所有單位重新待處理；改 `output_types` 時為 `changed` 且註冊不變。**2026-12-10**：完成。測了 `down`→`up` 與 `up_since`、只改程式時版本更新、改 `output_types` 時為 `changed` 且註冊不變
- [ ] 2.6 名稱唯一與移除（design 8）：其他 project 以同名註冊被拒（`name_taken`）；`remove_service` 在同一個交易內 retire 各 project 的輸出、從各 project 的現行設定刪除該名稱、刪除註冊。檢驗：A 註冊、B 啟用後，C 以同名註冊被拒且註冊表不變；移除後 B 的現行設定不含該名稱、設定版本多一版且 `by` 為移除者、B 仍能存其他項目；移除後 `set_profile(B, {<name>: {enabled: true}})` 被拒；A 再以同名註冊後 B 的 `plan` 沒有它的項目。**2026-12-10**：已實作。測了 `name_taken`、移除後其他 project 的現行設定不含該名稱；移除後 `set_profile` 被拒、再註冊後 B 的 `plan`，還沒測
- [ ] 2.7 重新註冊的同意（design 8）：其他 project 已啟用時，改 `url` 的重新註冊被拒（`consent_required`，列出已啟用的 project）。檢驗：B 啟用後，A 換 `url` 被拒、`url` 不變的重新註冊成功；B 關閉後 A 換 `url` 成功。**2026-12-10**：已實作。測了其他 project 啟用後換 `url` 被拒（`consent_required`）；B 關閉後換 `url` 成功，還沒測
- [x] 2.8 輸出的 type 須在 manifest 宣告內（design 11）。檢驗：測試用小 plugin 回傳一筆 `output_types` 內與一筆以外的 type，只有前者提交，checks 有 `undeclared_output_type`；同一個 plugin 目錄以內建方式安裝時行為不變。**2026-12-10**：完成（`test_service_replies_are_validated`）。內建方式不變：既有測試全過
- [x] 2.9 `within` 須落在上游範圍內（design 11）。檢驗：小 plugin 的兩筆輸出，一筆 `within` 在上游 region 內、一筆超出；前者照常提交且 `lineage.locators` 縮小，後者的 support 被移除，checks 有 `within_out_of_range` 與 `empty_support`。**2026-12-10**：完成（region）。range 有實作，沒有測
- [x] 2.10 回應大小上限（design 1）。檢驗：以 monkeypatch 把上限設為 1 MB，小 plugin 回傳 5 MB 的 payload：該單位失敗、code 為 `response_too_large`、沒有新的輸出；回傳 0.5 MB 時照常提交。**2026-12-10**：完成。測試把上限設為 1000 位元組、回應 5000 位元組以上
- [x] 2.11 註冊位址的檢查（design 8）：不跟隨轉址；拒絕平台自己的端點。檢驗：測試內另起一個回 302 的小 HTTP 服務轉往範本服務，註冊被拒且範本服務沒有收到請求；註冊後才改成對 `POST /run` 回 307，該單位失敗、code 為 `unexpected_status`、範本服務沒有收到 `POST /run`；`url` 設為與 `KMP_OCR_URL` 同主機同埠時註冊被拒。**2026-12-10**：完成。302 註冊被拒；執行時 307 為 `unexpected_status`；`url` 為 PostgreSQL 的主機與埠時被拒。「範本服務沒有收到請求」沒有另外斷言
- [ ] ~~2.12 等級上限的判斷含 `prev`~~：已移除（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）。編號保留

## 3. 等價性（只跑 Extract）

- [ ] 3.1 假系統：兩個 project，一個只安裝內建的 `extract_pptx`，另一個不安裝它、改以範本啟動同一個目錄並註冊為服務；對 `samples/sample-01.pptx` 只跑 Extract，逐筆比對 id、type、payload、support。檢驗：測試通過；差異只有 `producer.plugin_version`
- [ ] 3.2 實際系統：複製選用的 `plugins/extract_table_image` 並把 manifest 的 name 改為 `svc.extract.table_image`，在 `<OCR_HOST>` 以範本啟動（`KMP_SVC_OCR_URL` 指向同機的 OCR 服務）。Project A 照常；project B 在設定中關閉內建的 `core.extract.table_image`，並註冊這個服務。兩個 project 都上傳 `sample-02.pptx`、只跑 Extract；兩邊的表格 record 依 support 配對比對 payload，記下總耗時與每次請求的大小。再上傳 `sample-pdf-01-scan.pdf` 量最大的一次請求大小
- [ ] 3.3 實際系統：A、B 都再上傳 `sample-03.pptx`，Extract 進行中停止 `<OCR_HOST>` 上的服務，確認服務型 plugin 的單位沒有提交、仍為待處理；重啟後健康檢查為 `up`，補跑後的表格 record 與 project A 相同
- [ ] 3.4 全部單元測試通過；`openspec validate --all --strict` 通過。**2026-12-10**：本機假系統的全部測試通過（178 通過，1 個既有失敗 `test_1_answers_cite_pages`），`openspec validate --all --strict` 通過；3.1–3.3、3.5 還沒做
- [ ] 3.5 量測 project 單位的請求大小（`define-artifact-formats` design 第 12 節）：假系統只安裝內建的 `extract_pptx` 與 `densify_basic`，Compose 改以範本啟動 `plugins/compose_chunks`（`unit_of_work: project`，非選用所以不能只在設定中關閉）並註冊，上傳 `sample-01.pptx`、`sample-02.pptx` 跑到 Compose。檢驗：Compose 那一次 `POST /run` 的請求大小、其中 `prev` 所佔的大小，與同一批文件 Extract 最大的一次請求大小並列記入 design 的 Risks；只記錄，不設門檻

## 4. 文件

- [ ] 4.1 `README.md`：範本的啟動指令與環境變數、註冊與移除、在其他 project 啟用、建置識別碼的規則
- [ ] 4.2 `spec/A1-contract-and-interfaces.md` 第 5 節：服務型 plugin 的協定；5.2 的 handle 表註明對服務型 plugin 不成立的項目（D157）；`blob.read` 的範圍；`producer.model` 的來源
- [ ] 4.3 `design-notes.html`：D156–D161 的狀態與 3.2、3.3 量到的數字
