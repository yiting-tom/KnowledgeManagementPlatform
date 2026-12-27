## Why

> 2026-12-24 加註：本提案的任務清單沒有隨實作更新。服務的註冊與移除已實作（`kmp_platform/services.py`，測試在 `tests/test_services.py`）。各項任務是否完成還沒有逐項核對。


需求方於 2026-12-09 改了 plugin 的交付方式（D156）：「我希望的是每個人可以host自己的plugin service然後把他們的服務註冊在平台上 然後平台的dagster能夠控制call這些service並monitor與管理」、「每個data project owner能夠使用我們的template起一個服務 然後註冊到我們平台上讓我們的dagster 管理」。目前 plugin 只能是 `plugins/` 下的目錄，由平台載入到行程內執行（D115）。這個 change 做平台與服務之間的部分：服務範本、協定、註冊與啟用、健康檢查、版本與建置識別碼、逾時與錯誤。Dagster 那一側（每個 plugin 一個節點、註冊後重新載入定義）在 `run-on-dagster`。

需求方同日決定服務內部怎麼用 model 與 OCR 平台不管（D157）：「我們就不管他怎麼使用哪些模型和方法 我們只負責call跟monitor」。所以這個 change 沒有憑證，服務的 model 與 OCR 呼叫也不經平台 gateway。

## What Changes

- 新增套件 `packages/kmp-service`（服務範本）：`python -m kmp_service <plugin 目錄>` 把一個用現有 SDK 寫的 plugin 包成 HTTP 服務。Plugin 的程式與行程內的 plugin 相同，不需要修改。只相依 `kmp-sdk` 與 `pyyaml`，HTTP 用標準函式庫。
- 協定只有兩個端點：`GET /manifest`（manifest、預設設定、建置識別碼；也當健康檢查）與 `POST /run`（一次執行一個處理單位：請求為 `run()` 的三個參數加上可讀的 blob，回應為 `StageResult` 加上版本、建置識別碼、實際用到的 model 與新存的 blob）。服務不回呼平台。
- 平台新增服務的註冊表（`control.services`）與 `pipeline.register_service`、`check_service`、`remove_service`。註冊時用與 `install_plugin` 相同的檢查；註冊後服務型 plugin 與內建 plugin 一樣排序、規劃、提交，差別只在執行時改送 `POST /run`。
- 內容流向（D158，待需求方確認）：服務預設只對註冊它的 data project 啟用；其他 project 要由自己的設定明確啟用。原本「服務註冊時標明可收的最高機密等級、超過的不送出」已移除（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant）；內容送不送到某個服務只看該 project 是否啟用，規劃者建議由資料負責人在為 project 啟用服務時決定（待需求方確認）。
- 名稱與重新註冊：名稱全平台唯一；其他 project 已啟用時，換位址的重新註冊被拒；移除時一併從各 project 的設定刪除這個名稱。
- 建置識別碼：服務不改版本號就換程式時，建置識別碼改變，平台把它併入 plugin 版本（`<version>+<build>`），所以這個 plugin 的所有處理單位重新變成待處理，`producer.plugin_version` 也記下實際的建置。
- 逾時與錯誤：plugin 的例外、服務有回應但回應無效、版本或建置不符都記為該單位失敗（後者在註冊更新後重新待處理）；服務連不上時不提交，該單位維持待處理，平台把服務標為不在線，恢復後由 Dagster 再觸發一次，同一單位連不上滿 3 次後由人重跑。逾時與服務使用的 model 斷線比照辦理（D255、D256）。單位不記為失敗，補完之前不能發佈受影響的成品（D253）。
- 平台端對服務的檢查：輸出的 type 須在 manifest 宣告內；`within` 須落在上游範圍內；回應有大小上限；只存被輸出引用的 blob；註冊位址不跟隨轉址、不得是平台自己的端點。
- 內建 plugin（`plugins/` 下的）維持在平台行程內執行、經平台 gateway，不受影響（D160，需求方 2026-12-09 回覆「都沒問題」，已確認）。

## Capabilities

### New Capabilities
- `plugin-services`: 服務範本、平台與服務之間的協定、註冊與啟用、健康檢查、版本與建置識別碼、逾時與錯誤的處理。

### Modified Capabilities
（無：內建 plugin 的載入、規劃與提交不變。）

## Impact

- 新增 `packages/kmp-service`，加入 workspace。
- `packages/kmp-platform`：新增 `services.py`（註冊表、代理 `run`、健康檢查）；`control.py` 加一張表；`pipeline.py` 在 `_execute` 接受服務回報的 model、對服務型 plugin 檢查輸出 type 與 `within`，在 `plan` 依 project 決定服務的預設啟用、把連不上而未提交的單位當作待處理；`driver.make()` 載入已註冊的服務。
- `spec/A1-contract-and-interfaces.md` 第 5 節：說明服務型 plugin 的協定與它與 5.2 handle 表的差異（D157 的後果）。另有兩處敘述會過時，要一併修正：5.2「Plugin **不得**」段的「上述限制由環境強制」與 1.5 第 3 點「`producer.model`……由 gateway 回報，plugin 不得自填」對服務型 plugin 不成立。D176（拿掉 plugin 隔離行程）之後，對內建 plugin 也要改：5.2「Plugin **不得**」段的「執行環境以 project 為界隔離，上述限制由環境強制，不靠自律 [D74]」改為由平台團隊審核；5.2「Plugin **可**使用隔離環境內的暫存空間」與「實作上 plugin 在隔離的行程中執行……隔離邊界在行程」改寫；第 10 節變更紀錄中 10.2 第 11 項（隔離邊界在行程）與 10.5 第 5 項（隔離環境內的暫存空間）標註已被 D176 取代。
- `docs/architecture/README.md`：第 2 節容器表的「Plugin 隔離行程」（D176 後整個容器拿掉）（「沒有任何憑證，也沒有網路」「對外只能經 handle 回呼 Pipeline 服務」）與「Model gateway」（「所有 model 呼叫的唯一通道」），以及 4.3 節的「Model 與 OCR 都只經 gateway」，對服務型 plugin 都不成立，要註明並指向 `threat-model.md`。
- `README.md`：如何用範本啟動服務與註冊。
- `design-notes.html`：D156–D161；D69、D73、D74、D101、D122 加註受影響；D176 拿掉 plugin 隔離行程，D74、D86、D105、D115、D126、D160 已加註。
- 不在範圍內：非同步的長時間呼叫（先以加長逾時處理）；服務端的身分驗證與傳輸加密；對單一服務的同時呼叫數上限；data project 負責人的權限檢查（control plane 目前沒有「負責人」）；服務內部的 model 呼叫的紀錄、快取與核准（D157）。
