## Why

> 2026-12-24 加註：取用紀錄還沒實作。MCP server 不留紀錄。實作現況以 `docs/artifact/artifact-management.md` 第 6 節為準。


需求方於 2026-12-09 要求新增一個容器，原話：「要增加一個container 類似access layer位置 但專門記錄access狀況 以供access用量與未來分析」（D174）。後續三個問題的回覆：與現有 audit 的分工，原話：「那不用了 只要記錄就好可能未來可以在這裡做一個cache」；是否記錄查詢內容，原話：「要」；存在哪裡，原話：「RDB」。

現況：access layer 每次 `query`、`trace` 同步寫一筆 `control.audit`（principal、access_project、on_behalf_of、操作、status、回傳的 item_id）。`control.audit` 目前只有 access layer 寫；control plane 的管理操作（grant、成員異動）程式中沒有寫 audit。沒有回傳筆數、大小、耗時，也沒有查詢內容。

> 2026-12-10（D178）：artifact 改為若干成品部件（`part`）的組合（已確認、未實作）。取用紀錄原本記「格式」，改記解析到的部件名與型別；一次查多個部件時，回傳項目的 id 帶 artifact 與部件。這兩點是依 D178 的待確認點 Q7 寫成的**提案，待需求方確認**（`docs/archive/composite-artifact-impact.md` 第 2.5 節）；D174、D175 第（1）–（5）項的既有狀態不變。

規劃者對「那不用了」的解讀（需求方 2026-12-09 回覆「都沒問題」，已確認）：不要兩套並行的紀錄。取用只記一份，記在新容器；access layer 不再寫 `control.audit`。這一版只做記錄，不做統計或分析功能。

## What Changes

- 新增**取用紀錄**容器，與 access layer 並列：PostgreSQL 中另立的 schema `access_log`，一張只追加的表 `access_log.records`（D175 第（1）（2）項，已確認）。
- Access layer 每次呼叫（`query`，日後 `access-four-formats` 的 `query.<op>`、`discover`；`trace`）寫一筆取用紀錄，含被拒、錯誤、逾時。欄位見 design 2：誰、代表誰、哪個調取 project、哪個 artifact 與版本、成品部件與其型別（原為「格式」，D178）與操作、請求本身（查詢文字與條件值）、結果狀態、回傳項目的 id、筆數、大小、耗時（原列的機密等級分布已移除，D177）。
- **不記錄回傳的內容本身**（D175 第（5）項，已確認）。
- Access layer 不再寫 `control.audit`；`control.audit` 表保留，留給 control plane 自身的管理操作（D18）。
- 紀錄寫不進去時，該次取用失敗、不回傳（與現在的 audit 相同；D175 第（4）項，已確認）。
- **BREAKING**（測試介面）：driver 的 `access_audit()` 改讀取用紀錄；欄位為原有欄位的超集，既有斷言不變。

## Capabilities

### New Capabilities
- `access-records`: 取用紀錄容器的位置、每筆的欄位、寫入時機與失敗時的行為、不記錄的項目。

### Modified Capabilities
（無：`platform-slice` 與 `acceptance-harness` 對 audit 的要求是「每次呼叫都有含 item_id 的紀錄」「被拒的呼叫留有紀錄」，本 change 換了存放位置、加了欄位，要求本身不變；兩份 spec 中的「audit」自此即指取用紀錄。）

## Impact

- `packages/kmp-platform`：新增 `access_log.py`（DDL 與 `record()`）；`access.py` 的 `query`、`trace` 改呼叫它、計時並算大小；`control.py` 的 `audit()` 不再被 access 呼叫；`driver.py` 的 `access_audit` 改讀 `access_log.records`。
- `deploy/compose.yaml`：不變（同一個 PostgreSQL）。另立帳號屬部署設定，這一版不做。
- `tests/acceptance/`：測試 1 以 `access_audit()` 找 agent 讀過的項目、測試 2 檢查被拒的紀錄，兩者讀的欄位都保留，斷言不需改。`fake.py` 的 `access_audit` 不變。
- `spec/A1-contract-and-interfaces.md` 7.3 第 6 點「每次呼叫都寫入 audit」改為寫取用紀錄並列出欄位。實作時另行修改，本 change 不動。
- `docs/data-model/data-model.md` 第 9 節：`audit` 一列註明 access layer 不再寫入；新增 `access_log.records`。實作時另行修改，本 change 不動。
- `docs/architecture/`：容器圖加上取用紀錄容器。由負責架構圖者修改，本 change 不動。
- `access-four-formats`：把關第 10 步與 Audit requirement 已加註改寫取用紀錄；它的 `query.<op>`、`discover` 落地時沿用本 change 的 `record()`。
- `design-notes.html`：D174、D175。
- 不在範圍內：統計、分析、報表與讀取介面；cache；讀取權限與保留期限（仍待需求方決定，D175 第（6）項）；另立資料庫帳號。
