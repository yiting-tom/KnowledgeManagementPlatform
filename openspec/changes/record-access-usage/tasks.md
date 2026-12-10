開工前須由需求方確認 D174 的解讀與 D175 的建議；確認結果不同時先改 design 再做。（需求方 2026-12-09 回覆「都沒問題」：D174 的解讀與 D175 第（1）–（5）項已確認，可以開工；第（6）項讀取權限與保留期限仍待決，不在本 change 範圍。）檢驗用 `deploy/compose.yaml` 的儲存與 `samples/sample-01.pptx`，沿用 `tests/test_platform.py` 的 `stores` 做法，不跑端到端問答。

## 1. 容器與寫入

- [ ] 1.1 新增 `kmp_platform/access_log.py`：`init()` 建 `access_log` schema 與 `records` 表（design 2 的欄位）；`record(**fields)` 同步 insert。`control.init()` 之後呼叫它。檢驗：重複執行 `init()` 不報錯
- [ ] 1.2 `access.query`、`access.trace` 改呼叫 `access_log.record`，計時、算回應位元組數，不再呼叫 `control.audit`；`resolved` 記部件名與型別（`define-artifact-formats` 的部件實作前，`<project>/chunks` 記為部件 `chunks`、`retrieval`）〔待確認：D178 的 Q7、Q18〕。檢驗：一次成功查詢後 `records` 多一列、各欄如 spec 的「成功的查詢」，`control.audit` 沒有新增；沒有 grant 時如「被拒的呼叫」；紀錄中不含任何 `content`
- [ ] 1.3 寫入失敗即取用失敗。檢驗：monkeypatch `access_log.record` 丟出例外時 `query` 丟出例外
- [ ] 1.4 `driver.access_audit` 改讀 `access_log.records`（回傳原有的 principal、access_project、on_behalf_of、operation、status、items）。檢驗：`tests/acceptance` 的測試 2 在實際系統上照常通過
- [ ] 1.5 多部件的 `items`（design 2）：`resolved` 不只一項時 `items` 記 `[{artifact, part, item_id}…]`。依賴 `access-four-formats` 1.1（多部件的 `search`）。檢驗：spec 的「一次查多個部件」〔待確認：Q7〕

## 2. 規格與紀錄

- [ ] 2.1 `spec/A1-contract-and-interfaces.md` 7.3 第 6 點、`docs/data-model/data-model.md` 第 9 節依本 change 更新；`design-notes.html` D174、D175 的狀態
- [ ] 2.2 全部單元測試通過；`openspec validate --all --strict` 通過
