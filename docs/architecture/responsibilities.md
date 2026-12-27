# 平台與 pipeline 提供者的責任分界

| | |
|---|---|
| 狀態 | 初稿（2026-12-09），待團隊審閱；同日依提案修訂後的內容更新；同日依 D177（平台不處理機密等級）移除等級上限的兩列；2026-12-10 依 D178（成品是部件的組合）加「服務型 composer 輸出的部件標籤與引用」一列 |
| 依據 | 變更 `host-plugin-services`、`run-on-dagster`（部分實作）、`define-artifact-formats`（只有部件發佈的最小版本）；`design-notes.html` D156–D167、D177、D178；`design-notes.html` 第 12 節「D178 的待確認點」 |
| 範圍 | 服務型 plugin。內建 plugin（`plugins/` 下的）由平台團隊負責，不在本表 |
| 相關文件 | 各事項背後的風險見 [threat-model.md](threat-model.md)，表中以 T 編號指向 |

## 1. 三個角色

- **平台團隊**：維護平台、Dagster、範本與協定。
- **pipeline 提供者**：用範本架起服務並註冊的一方（D156）。
- **內容所屬 project 的負責人**：其內容被送進服務的 data project 的負責人。服務只在註冊它的 project 執行時，與 pipeline 提供者是同一人；其他 project 啟用這個服務時（D158）就不同。

control plane 目前沒有「負責人」欄位，後兩個角色在系統裡都只是設定與註冊紀錄上的 `by`（見第 3 節）。

## 2. 責任表

「負責」：要做這件事並對結果負責。「被告知」：應該知道結果，但不負責做。「無」：不涉入。

最後一欄寫的平台機制都出自提案，**全部尚未實作**；標「已實作」的才是現行程式的行為。

| 事項 | 平台團隊 | pipeline 提供者 | 內容所屬 project 的負責人 | 平台靠什麼知道或強制 |
|---|---|---|---|---|
| 服務的可用性 | 被告知 | 負責 | 被告知 | 健康檢查 sensor 每 60 秒呼叫 `check_service`，結果只寫在 sensor 紀錄（run-on-dagster design 第 5 點）；`POST /run` 連不上時代理也把服務設為 `down`（host-plugin-services design 第 6 節）；不在線時不觸發、恢復後補跑（run-on-dagster design 第 4 點）。沒有告警 |
| 服務的容量 | 無 | 負責 | 無 | 只能靠約定。平台只有註冊時的 `timeout`（host-plugin-services design 第 7 節），沒有對單一服務的同時呼叫數上限（proposal 不在範圍內）。T18 |
| 服務內的資料去向與保存 | 無 | 負責 | 被告知 | 只能靠約定（design「D157 的後果」第 3 項）。T5、T19 |
| 服務內 model 的選用、費用與核准 | 無 | 負責 | 被告知 | 只能靠約定。Manifest 的 `models` 只是宣告，回應的 `models` 是自填，平台不核對（design 第 4 節、D157）。T4、T6 |
| 輸出符合契約 | 負責 | 被告知 | 無 | 平台在提交前檢查出處、交代、`core/` type 的 schema、`origin`（`pipeline._execute`，內建 plugin 已實作）；對服務型 plugin 另檢查 version 與 build、輸出的 type 須在 manifest 的 `output_types` 內、`within` 須在上游範圍內、回應不超過 64 MB、只存被輸出引用的 blob 並重算雜湊（design 第 1、2、3、6、11 節）。T9–T12 |
| 輸出內容的正確性 | 無 | 負責 | 負責 | 平台不判斷內容對錯；warning 經審核疊加層送審（A1 3.5、第 4 節）。內容所屬 project 的負責人以審核把關。T8 |
| 版本與建置的變更 | 被告知 | 負責 | 被告知 | 每次回應與每次健康檢查比對 version 與 build；回應不符時該單位記為失敗（`build_mismatch`）並立刻健康檢查；只有版本或建置不同時自動更新註冊並重跑，版本以外的 manifest 或預設設定（`defaults`）不同時標為 `changed`、需重新註冊（design 第 3、6、9 節）。Build 是否誠實只能靠約定（T7）。重跑會產生新的 rev，內容所屬 project 沒有被通知的機制 |
| 註冊資訊的正確性 | 負責 | 負責 | 被告知 | Manifest 由 `register_service` 檢查（design 第 8 節第 2 步）；名稱全平台唯一；url 不得是平台自己的端點、`GET /manifest` 回 3xx 即拒絕（T15）。註冊者是否為該 project 的負責人、url 是否指向其他內部服務、`by` 只能靠約定（T14、T15） |
| 在註冊的 project 啟用 | 無 | 負責 | 負責 | 註冊即預設啟用（D158）；可由該 project 的設定關閉 |
| 在其他 project 啟用與停用 | 無 | 被告知 | 負責 | `set_profile` 的設定版本記下 `by` 與時間（D122，已實作；design 第 8 節）。已有其他 project 啟用時，服務改 url 的重新註冊被拒（`consent_required`；原有的「調高上限」依 D177 取消）；移除時一併刪除各 project 設定中的這個名稱（T16）。誰可以改設定不檢查，只能靠約定。pipeline 提供者被誰啟用，平台沒有告知的機制 |
| 決定自己的內容可以送進哪個服務 | 無 | 被告知 | 負責（規劃者建議，待決） | D177 之後沒有等級上限（原本的「機密等級上限的設定」「機密等級上限的遵守」兩列已移除；解讀，待確認）。平台只依該 project 是否啟用這個服務決定送不送（D158 的啟用部分，待確認），不看內容。由誰把關待需求方決定；規劃者建議由內容所屬 project 的 pipeline 提供者在啟用服務時決定，並把服務的環境、model 選擇、資料保存一併納入考量（待決：`design-notes.html` 第 12 節「D177 後續：送往服務與外部 model 的把關」）。T17 |
| 事故通報與處理 | 負責 | 負責 | 負責 | 只能靠約定，沒有通報管道。平台能採取的動作是 `remove_service`，或由各 project 以設定關閉 |
| 服務下線時已產出內容的處置 | 負責 | 被告知 | 被告知 | `remove_service` 在同一個交易內讓該服務在所有 project 的輸出不再是現行輸出、下游隨之重算（`storage.retire`），並從各 project 的設定刪除這個名稱（design 第 8 節）。已發佈的 artifact version 不可變，要等該 project 重新發佈才不含這些內容。服務只是停掉而沒有移除時，舊輸出仍是現行輸出 |
| 範本與協定的維護與相容性 | 負責 | 被告知 | 無 | 協定沒有版本欄位，平台無法判斷服務用的是哪一版範本；擁有者改過範本（design 第 5 節允許）平台也看不出來。相容性只能靠約定 |
| 健康檢查與監控 | 負責 | 被告知 | 被告知 | `check_service` 與健康檢查 sensor（design 第 9 節；run-on-dagster design 第 5 點）。服務內部的監控由擁有者自理 |
| 斷線或太慢而未提交的單位的重跑 | 負責 | 無 | 無 | 自動：連不上時代理把服務設為 `down`，下一次健康檢查連得上時 `up_since` 改變，sensor 立刻再觸發（host-plugin-services design 第 6 節、run-on-dagster design 第 4 點）。所以服務被輸入弄垮後立刻重啟也接得起來。服務太慢、服務使用的 model 斷線、內建 plugin 的 LLM、OCR、embedding 斷線時，sensor 等 10 分鐘與 60 分鐘再觸發（D255、D256）。同一單位以同一指紋滿 3 次後，由人在 Dagster 介面重跑。單位仍是待處理，補完之前不能發佈（D253、T18） |
| 失敗單位的重跑 | 負責 | 負責 | 被告知 | Plugin 的例外、服務有回應但回應無效（無法解析、超過大小上限、blob 名稱不符、其他非 200）記為失敗，同樣輸入不自動重跑（host-plugin-services design 第 6 節）；要等擁有者修好並換建置（輸入指紋改變後自動重跑），或由人在 Dagster 介面重跑。誰去按重跑只能靠約定 |
| 服務型 composer 回報的依據是否完整 | 無 | 負責 | 被告知 | 平台只檢查 support 在輸入內、不為空（出處不變量，已實作），不檢查是否完整；每筆 artifact 資料的 `lineage_ids` 由 support 推得，撤回依它生效（define-artifact-formats design 第 4、5 節）。內建 plugin 由平台團隊負責。T23 |
| 服務型 composer 輸出的部件標籤與引用 | 無 | 負責 | 被告知 | 一份成品由若干部件組成，部件之間可以引用；發佈時平台檢查每個引用指到的部件在同一份成品的本次宣告中、且有這個鍵，不合格整次不上架（D178 第 (3) 點，已確認。最小版本已實作，見 `artifact.publish_parts`）。紀錄怎麼對到部件（`part` 標籤）與引用的表示法（`refs`）是草案（composite-artifact-impact Q6、Q8）。平台只檢查鍵存在，不檢查引用是否正確；一筆懸空的引用會讓整份成品（若 Q5 保留跨成品同一快照，是整個 project）這次不換版，pipeline 提供者要依拒絕訊息修正後由 pipeline 提供者再發佈。T25、T26 |

## 3. 沒有人負責或無法指派的缺口

1. **沒有負責人欄位。** control plane 不知道誰是 data project 的負責人，註冊、啟用的設定都無法檢查權限，只記 `by`（design Open Questions 第 2 項；D158 的代價）。表中所有「pipeline 提供者」「內容所屬 project 的負責人」的責任，平台都無法對應到一個帳號。
2. **註冊指令由誰執行未定。** 指令需要平台資料庫的連線；由平台團隊代為執行時，「註冊資訊的正確性」中平台那一格才有人做（threat-model 第 5 節第 4 項）。
3. **身分驗證與傳輸加密沒有負責方。** 提案列為不在範圍內，平台與 pipeline 提供者都沒有被指派（T1–T3）。
4. **告警沒有接收者。** 健康檢查只寫 sensor 紀錄，沒有通知 pipeline 提供者或內容所屬 project 的負責人；他們能否看 Dagster 介面也未確認（threat-model 第 5 節第 5 項）。
5. **跨 project 的協議沒有地方記錄。** 其他 project 啟用某個服務時，pipeline 提供者不會知道，雙方對容量、資料保存、費用的約定在系統裡沒有對應的紀錄。提案已讓已啟用的 project 不會被換掉位址（T16），但服務換了建置、或被移除時，已啟用的 project 不會被告知。
6. **費用無法依 project 分攤。** 服務內的 model 呼叫平台不計量（D157），其他 project 啟用後由誰付費，平台沒有資料可以依據。
7. **長期不在線的服務沒有處置規則。** 服務停掉而沒有移除時，舊輸出一直是現行輸出，新文件一直待處理；何時由誰移除沒有規定。
8. **pipeline 提供者離開或 project 解散時無人接手。** 沒有負責人欄位，就無法找出受影響的服務並轉移。
9. **跨 project 執行容量的分配。** 所有 project 共用 Dagster 的同時執行數（`max_concurrent_runs: 2`），一個慢服務會佔住其他 project 的名額，這個分配沒有負責方（T18）。
