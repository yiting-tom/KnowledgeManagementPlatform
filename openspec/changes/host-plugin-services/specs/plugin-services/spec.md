## ADDED Requirements

### Requirement: 服務範本
`kmp-service` SHALL 能以 `python -m kmp_service <plugin 目錄>` 把一個符合 A1 第 5 節的 plugin 目錄啟動成 HTTP 服務，plugin 的程式 MUST NOT 需要修改。範本 SHALL 提供 `GET /manifest` 與 `POST /run` 兩個端點，SHALL 只相依 `kmp-sdk` 與 `pyyaml`，MUST NOT 相依 `kmp-platform`。範本的 `ctx.blob.read` SHALL 只能讀請求 `blobs` 中的名稱；`ctx.blob.put` SHALL 以 `assets/<sha256>` 命名並放進回應；`ctx.model.call` 與 `ctx.ocr.*` SHALL 送往環境變數指定的端點，並記下用到的 model 與引擎。

#### Scenario: 同一個 plugin 目錄在兩種方式下的輸出相同
- **WHEN** 同一份合成樣本、同一個 plugin 目錄，一次以內建 plugin 在行程內執行，一次以範本啟動成服務並註冊後執行
- **THEN** 兩次提交的 record 的 id、type、payload、support 相同，只有 `producer.plugin_version` 多了建置後綴

#### Scenario: 讀取請求以外的 blob
- **WHEN** 服務內的 plugin 以不在請求 `blobs` 中的名稱呼叫 `ctx.blob.read`
- **THEN** 該次呼叫丟出 `PermissionError`，回應為 500，`error` 為 `PermissionError`

### Requirement: 平台與服務之間的協定
`GET /manifest` SHALL 回傳 `manifest`、`defaults`、`build`。`POST /run` 的請求 SHALL 只含 `inputs`、`prev`、`cfg`、`blobs`；成功的回應 SHALL 含 `version`、`build`、`StageResult` 的五個欄位、`models` 與 `blobs`；plugin 丟出例外時 SHALL 回 500 與 `{error, detail}`。請求 MUST NOT 含憑證，服務 MUST NOT 需要連回平台。平台送出的 `blobs` SHALL 是輸入中每筆來源 record 的副本，以及每筆輸入 payload 的 `asset` 所指的檔案。平台 SHALL 只存回應 `blobs` 中被本次輸出 payload 的 `asset` 引用的檔案，MUST NOT 存未被引用的；被引用的檔案名稱與內容的 sha256 不符時，平台 MUST NOT 提交這次的輸出，SHALL 把該單位記為失敗（`blob_name_mismatch`）。

#### Scenario: 請求帶齊 plugin 需要的 blob
- **WHEN** 平台對一份 pptx 的處理單位呼叫一個讀 `core/source@1` 與 `core/node.page_image@0` 的服務
- **THEN** 請求的 `blobs` 恰好含該來源的副本與每張頁面影像的 `asset`

#### Scenario: 服務新存的 blob
- **WHEN** 回應的 `blobs` 有一個名稱與內容的 sha256 相符的檔案，且某筆輸出的 payload 以該名稱為 `asset`
- **THEN** 平台把它存進該 project 的儲存，下游的 plugin 讀得到

#### Scenario: 未被引用的 blob
- **WHEN** 回應的 `blobs` 除了被輸出引用的檔案，另有一個名稱與 sha256 相符、但沒有任何輸出 payload 引用的檔案
- **THEN** 該檔案沒有存進儲存，被引用的檔案與輸出照常提交

#### Scenario: blob 名稱與內容不符
- **WHEN** 回應的 `blobs` 中有一個被輸出引用、名稱與內容的 sha256 不符的檔案
- **THEN** 這次的輸出都不提交，該單位記為失敗，check 的 code 為 `blob_name_mismatch`

### Requirement: 註冊與啟用
`pipeline.register_service` SHALL 取得服務的 manifest，並以與 `install_plugin` 相同的檢查驗證；另 SHALL 拒絕 `stage` 為 `acquire`、名稱與內建 plugin 相同、名稱的 `.` 換成 `_` 後與其他 plugin 相同的註冊。平台呼叫服務（註冊、健康檢查、`POST /run`）時 MUST NOT 跟隨 HTTP 轉址；`GET /manifest` 回 3xx 時 SHALL 拒絕註冊；`url` 的主機（解析後的位址）與埠和平台自己的端點（gateway、OCR、embedding、PostgreSQL、MinIO、Milvus、Dagster 的介面）相同時 SHALL 拒絕註冊。名稱 SHALL 全平台唯一：其他 project 以已註冊的名稱註冊時 SHALL 拒絕（`name_taken`）。同一個 project 以同一個名稱再註冊為更新；已有其他 project 啟用該服務時，改變 `url` 的更新 SHALL 被拒絕（`consent_required`）。服務型 plugin SHALL 只在註冊它的 data project 預設啟用；其他 project SHALL 由自己的設定明確啟用後才執行。平台 MUST NOT 依 record 的 `classification` 決定是否送出（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）；已啟用的 project 的處理單位一律送出，`classification` 只隨 record 帶出。`pipeline.remove_service` SHALL 在同一個交易內使該服務在所有 project 的輸出不再是現行輸出、把該名稱從每個 project 的現行設定中刪除（存成新的設定版本）、並刪除註冊；移除之後、同名服務重新註冊之前，含該名稱的設定 SHALL 被拒絕。

#### Scenario: 註冊時檢查 manifest
- **WHEN** 註冊一個 manifest 使同階段的 type 相符關係形成循環的服務
- **THEN** 註冊被拒絕，註冊表與 `_plugins` 都不變

#### Scenario: 註冊位址轉址
- **WHEN** 註冊的 `url` 對 `GET /manifest` 回 302，轉往另一個會回傳合法 manifest 的位址
- **THEN** 註冊被拒絕，轉往的位址沒有收到任何請求

#### Scenario: 註冊位址是平台自己的端點
- **WHEN** 註冊的 `url` 與 `KMP_OCR_URL` 是同一個主機與埠
- **THEN** 註冊被拒絕，註冊表不變

#### Scenario: 其他 project 以同名註冊
- **WHEN** project A 已註冊名稱為 `x.extract.demo` 的服務，project C 以同一個名稱註冊另一個位址
- **THEN** 註冊被拒絕，code 為 `name_taken`，A 的註冊不變

#### Scenario: 已被其他 project 啟用後換位址
- **WHEN** project B 已啟用 A 的服務，A 以同一個名稱重新註冊，換了 `url`
- **THEN** 重新註冊被拒絕，code 為 `consent_required`，錯誤列出 B；註冊表不變。B 沒有啟用時同樣的更新照常進行

#### Scenario: 移除後其他 project 的設定
- **WHEN** project B 已以設定啟用 A 的服務，之後該服務被移除
- **THEN** B 的現行設定不再含該名稱，B 仍能存其他項目的設定；移除之後以 `set_profile` 寫入該名稱被拒絕；同名服務再註冊後，B 的 `plan` 中沒有它的項目，直到 B 再次啟用

#### Scenario: 其他 project 預設不送
- **WHEN** project A 註冊了一個服務，project B 有待處理的文件且沒有在設定中啟用它
- **THEN** `plan(B)` 中沒有這個 plugin 的項目，服務沒有收到 B 的任何請求

#### Scenario: 其他 project 明確啟用
- **WHEN** project B 以 `set_profile(B, {<name>: {enabled: true}}, by=…)` 啟用該服務
- **THEN** B 的文件出現在這個 plugin 的待處理項目中，設定的版本紀錄有這次修改

#### Scenario: 不依等級決定是否送出
- **WHEN** project A 註冊並啟用一個服務，A 的處理單位中有 `classification` 為 `B` 與 `C` 的文件
- **THEN** 兩份文件的處理單位都送給服務，沒有任何單位因 `classification` 記為失敗

### Requirement: 版本與建置識別碼
平台 SHALL 把服務型 plugin 的版本記為 `<manifest.version>+<build>`，作為輸入指紋與 `producer.plugin_version` 的一部分。每次 `POST /run` 的回應中 `version` 或 `build` 與註冊的不同時，平台 MUST NOT 提交這次的輸出，SHALL 把該單位以這次的輸入指紋記為失敗（`build_mismatch`），並立刻執行一次健康檢查。

#### Scenario: 不改版本號就換程式
- **WHEN** 一個服務的所有處理單位都已完成，負責人改了 plugin 的程式但沒改 manifest 的版本，重新啟動服務後健康檢查執行一次
- **THEN** 註冊表的建置更新，這個 plugin 的所有處理單位重新變為待處理；重跑後的 record 的 `producer.plugin_version` 帶新的建置

#### Scenario: 呼叫中途換了建置
- **WHEN** 服務在平台載入註冊內容之後、回應之前換了建置
- **THEN** 這次的輸出不提交，該單位記為失敗（`build_mismatch`）；隨即的健康檢查更新了註冊的建置，該單位在 `plan` 中重新變為 `pending`

#### Scenario: 回報的建置與 manifest 一直不一致
- **WHEN** 服務的 `GET /manifest` 回報註冊時的建置，`POST /run` 卻一直回報另一個建置
- **THEN** 該單位記為失敗（`build_mismatch`），註冊不變，之後 `plan` 中仍為 `failed`，平台不再自動送出

### Requirement: 健康檢查
`pipeline.check_service(name)` SHALL 以 `GET /manifest` 判定服務狀態：連不上或非 200 為 `down`；版本以外的 manifest 或預設設定與註冊的不同為 `changed`，需重新註冊；只有版本或建置不同時 SHALL 更新註冊並為 `up`；其餘為 `up`。由其他狀態變為 `up` 時 SHALL 記下時間。

#### Scenario: 服務停止後恢復
- **WHEN** 服務停止後執行健康檢查，再啟動服務後再執行一次
- **THEN** 狀態依序為 `down`、`up`，且 `up_since` 為第二次檢查的時間

#### Scenario: manifest 的 type 變了
- **WHEN** 服務重新啟動後 `output_types` 與註冊時不同
- **THEN** 狀態為 `changed`，註冊的 manifest 不變

### Requirement: 斷線補完之前不發佈
會影響一個成品內容的處理單位，因服務斷線而沒有完成時，平台 MUST NOT 發佈該成品（D253）。選用的 plugin 斷線時 SHALL 同樣拒絕。斷線的單位已補跑成功、下游單位還沒用補好的內容重做時，SHALL 同樣拒絕。錯誤 SHALL 寫出服務名稱、單位數、檔名與補跑的方法。已發佈的版本 MUST NOT 改變。下列單位 MUST NOT 擋住發佈：來源已被取代或移除、等待取代舊版的新版、plugin 已停用或移除、因必要的 plugin 失敗而不會執行、不影響該成品。

#### Scenario: 上游斷線時發佈
- **WHEN** 一份新文件的 Densify 因服務斷線沒有完成，而 Compose 還有上一次的輸出，此時發佈
- **THEN** 發佈被拒絕，錯誤寫出服務、1 個單位與檔名，沒有新的內容版本

#### Scenario: 補跑成功而 Compose 還沒重做
- **WHEN** 上述單位補跑成功，Compose 還沒重跑，此時發佈
- **THEN** 發佈被拒絕；Compose 重跑後發佈成功，內容含新文件

#### Scenario: 等待中的新版斷線
- **WHEN** 一份文件的新版斷線，舊版仍有效，此時發佈
- **THEN** 發佈成功，內容是舊版，同時上傳的其他文件也在內

#### Scenario: 每次都使服務中斷的文件被取代
- **WHEN** 一份文件每次都使服務中斷，之後上傳修好的檔取代它，新版處理成功
- **THEN** 舊檔停用，它的斷線紀錄不再擋住發佈

#### Scenario: 每次都使服務中斷的文件被移除
- **WHEN** 一份全新的文件每次都使服務中斷，資料提供者以 `pipeline.remove` 移除它，pipeline 再跑完
- **THEN** 發佈成功，內容有其他文件，沒有它

### Requirement: 移除一份來源
`pipeline.remove(project, source)` SHALL 停用一份來源，使它的內容不再進入新的內容版本（D254）。它 MUST NOT 刪除檔案的副本與處理結果，MUST NOT 改變已發佈與 release 的版本。要發佈的內容仍含已移除的來源時，平台 SHALL 拒絕發佈，直到下游重做。只有一份文件最後上傳的那一版 SHALL 能移除。移除等待取代舊版的新版時，舊版 SHALL 維持有效。來源已被取代、已移除、不存在，或有新版時，SHALL 拒絕並說明原因，MUST NOT 改變任何東西。`pipeline.restore` SHALL 能還原已移除的來源。整份文件都已移除，而且已經有另一份同名的來源時，`restore` SHALL 拒絕。

#### Scenario: 移除一份有效的來源
- **WHEN** 兩份文件都已發佈，移除其中一份後立刻發佈
- **THEN** 發佈被拒絕。下游重做後發佈成功，內容只有另一份。先前的內容版本不變

#### Scenario: 移除等待中的新版
- **WHEN** 新版處理失敗，舊版仍有效，移除新版
- **THEN** 舊版維持有效，沒有單位需要重做，之後上傳的檔可以取代舊版

#### Scenario: 移除有新版在等待的舊版
- **WHEN** 移除的來源有新版在等待
- **THEN** 移除被拒絕，訊息說明先移除新版

#### Scenario: 移除後還原
- **WHEN** 移除 project 唯一的來源並跑完 pipeline，之後還原它並再跑完
- **THEN** 第一次發佈的內容是空的，第二次發佈的內容和移除前相同

#### Scenario: 移除與切換同時發生
- **WHEN** 平台判斷新版可以取代舊版之後、停用舊版之前，新版被移除
- **THEN** 舊版維持有效

### Requirement: 逾時與錯誤
服務回 500 並帶 `error` 時，平台 SHALL 把該單位記為失敗，check 的 code 為服務回報的例外類別。超過註冊的 `timeout` 時，平台 MUST NOT 提交，MUST NOT 改變服務的狀態，SHALL 丟出 `ServiceUnavailable`，原因寫明服務太慢，該單位在 `plan` 中 SHALL 仍為 `pending`，並和斷線一樣擋住發佈（D255）。服務回 503 且本文的 `error` 為 `ServiceUnavailable` 時，平台 SHALL 視為服務使用的 model 或 OCR 斷線，處理方式相同，錯誤 MUST NOT 含服務寫的文字。服務有回應但回應無效時——502、503、504 以外的非 200（含 3xx）、本文完整但無法解析、超過平台的回應大小上限——平台 MUST NOT 提交這次的輸出，SHALL 把該單位記為失敗，code 依序為 `unexpected_status`、`bad_response`、`response_too_large`；讀到大小上限時 SHALL 停止讀取。連不上（連線被拒、連線逾時、回應讀完之前連線中斷、502、504、其他的 503）時，平台 MUST NOT 提交，SHALL 把服務的狀態設為 `down`，SHALL 丟出只含服務名稱與原因的 `ServiceUnavailable`，該單位在 `plan` 中 SHALL 仍為 `pending`。不論連不上幾次，平台 MUST NOT 把該單位改記為失敗，SHALL 累計同一個輸入指紋連續連不上的次數（D253）。

#### Scenario: plugin 丟出例外
- **WHEN** 服務內的 plugin 對一份文件丟出 `ValueError`
- **THEN** 該單位記為失敗，code 為 `ValueError`；以同樣輸入不再出現在待處理項目中

#### Scenario: 逾時
- **WHEN** 服務的 `timeout` 為 1 秒，plugin 對一份文件執行 3 秒
- **THEN** 沒有提交，該單位仍為 `pending`，服務的狀態仍為 `up`，發佈被拒絕，錯誤寫明太慢與調高 `timeout` 的方法

#### Scenario: 服務使用的 model 斷線
- **WHEN** 以範本啟動的服務呼叫 `ctx.model.call`，而 model 服務連不上、逾時、回 429 或 5xx
- **THEN** 範本回 503，`error` 為 `ServiceUnavailable`。該單位仍為 `pending`，服務的狀態仍為 `up`

#### Scenario: 服務使用的 model 拒絕請求
- **WHEN** 同樣的呼叫，model 服務回 400
- **THEN** 範本回 500，該單位記為失敗

#### Scenario: 服務不在線
- **WHEN** 服務已停止，平台執行它的一個處理單位
- **THEN** 丟出 `ServiceUnavailable`，沒有任何提交，該單位在 `plan` 中仍為 `pending`，註冊表中服務的狀態為 `down`

#### Scenario: 連不上滿 3 次
- **WHEN** 同一個處理單位、同樣的輸入，平台執行它時連續 3 次連不上服務（每次之間服務都恢復在線）
- **THEN** 每一次都沒有提交、仍為 `pending`，次數為 3；服務恢復後執行該單位時正常提交

#### Scenario: 之前的規則留下的失敗
- **WHEN** 資料庫裡有一個單位以同樣的輸入記為失敗，code 為 `ServiceUnavailable`
- **THEN** 該單位在 `plan` 中為 `pending`

#### Scenario: 回應無法解析
- **WHEN** 服務以 200 回應，本文完整但不是 JSON
- **THEN** 沒有提交任何輸出，該單位記為失敗，code 為 `bad_response`；服務的狀態不變

#### Scenario: 回應超過大小上限
- **WHEN** 平台的回應大小上限設為 1 MB，服務回傳 5 MB 的回應
- **THEN** 平台讀到 1 MB 即停止，沒有提交任何輸出，該單位記為失敗，code 為 `response_too_large`

#### Scenario: 執行時轉址
- **WHEN** 已註冊的服務之後對 `POST /run` 回 307，轉往另一個位址
- **THEN** 平台沒有跟隨，轉往的位址沒有收到請求；該單位記為失敗，code 為 `unexpected_status`

### Requirement: 服務型 plugin 輸出的額外檢查
對服務型 plugin，平台 SHALL 在提交前另做兩項檢查：Draft 的 type 不在 manifest 的 `output_types` 中時，該筆 MUST NOT 提交，SHALL 記 error `undeclared_output_type`，其餘輸出照常；support 的 `within` 的 region 不在該上游 record 的 locator 的 region 內、或 range 不在其 range 內時，該筆 support SHALL 被移除並記 warning `within_out_of_range`，移除後沒有 support 的輸出依既有規則不提交（`empty_support`）。

#### Scenario: 輸出 manifest 沒有宣告的 type
- **WHEN** 服務的 manifest 只宣告 `x/demo@0`，回應中有一筆 `x/demo@0` 與一筆 `x/other@0`
- **THEN** 只有 `x/demo@0` 那筆被提交，checks 有一筆 code 為 `undeclared_output_type` 的 error

#### Scenario: within 超出上游範圍
- **WHEN** 一筆輸出只有一個 support，其 `within` 的 region 超出該上游 record 的 region
- **THEN** 該 support 被移除，checks 有 `within_out_of_range` 的 warning 與 `empty_support` 的 error，這筆輸出沒有提交

### Requirement: 內建 plugin 不受影響
`plugins/` 下的 plugin SHALL 仍在平台行程內執行，其 model 與 OCR 呼叫 SHALL 仍經平台 gateway。

#### Scenario: 混用兩種 plugin
- **WHEN** Extract 階段同時有內建 plugin 與一個服務型 plugin，後者讀前者的輸出
- **THEN** 執行順序依 type 推導，服務型 plugin 收到的 `inputs` 含內建 plugin 的現行輸出；內建 plugin 的呼叫仍記在 gateway 的紀錄中
