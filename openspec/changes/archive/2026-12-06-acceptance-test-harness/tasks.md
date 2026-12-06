## 1. Workspace

- [x] 1.1 建立根目錄 `pyproject.toml`：uv workspace（`packages/*`、`plugins/*`、`agents/*`）、Python ≥ 3.11、dev 相依 `pytest` 與 `python-pptx`、pytest 設定（`testpaths`、`m1` `m2` `m3` 標記、`--strict-markers`）
- [x] 1.2 建立 `packages/kmp-sdk/pyproject.toml` 與 `src/kmp/` 的四個子套件（`contract`、`plugin`、`agent`、`access`），無執行期相依
- [x] 1.3 `uv sync` 後 `uv run pytest` 可執行（此時收集到 0 個測試）

## 2. SDK 介面宣告

- [x] 2.1 `kmp.contract`：record、lineage、support、locator、acl、version、state、審核紀錄、artifact version、envelope 的型別（A1 第 1、4、6、7.1 節）
- [x] 2.2 `kmp.plugin`：`Draft`、`Dropped`、`Proposal`、`Check`、`StageResult`、manifest、`StageContext` 與其 handle 的 Protocol（A1 第 5 節）
- [x] 2.3 `kmp.agent`：manifest、`Request`、`AgentContext` 與五種邊界 handle 的 Protocol（A1 第 8 節）
- [x] 2.4 `kmp.access`：請求欄位與五個操作的簽名（A1 7.2、7.3 節）
- [x] 2.5 一個測試：四個子套件可 import；record 與 envelope 的欄位集合與 A1 的範例一致

## 3. 依賴規則的檢查

- [x] 3.1 `tests/test_dependency_rules.py`：掃描 import，檢查 `kmp-sdk`、`plugins/`、`agents/`、`tests/acceptance`（指定為真實 driver 者除外）不 import `kmp_platform`；`kmp-sdk` 只 import 標準函式庫；目錄不存在時略過
- [x] 3.2 以一個暫時的違規檔案確認檢查會失敗並指出檔案與行號，確認後移除

## 4. 測試框架的基礎

- [x] 4.1 `tests/acceptance/driver.py`：`Driver` Protocol（`design.md` 第 5 點的方法清單）與各回傳值形狀的說明
- [x] 4.2 `tests/acceptance/conftest.py`：由 `KMP_DRIVER` 載入 driver 的 `system` fixture；未設定時以明確訊息失敗；提供名稱不重複的 project 與使用者、`samples/` 的路徑、命中率門檻 `KMP_HIT_RATE`
- [x] 4.3 `tests/acceptance/helpers.py`：產生帶識別字串的 pptx 副本；對 JSON payload 做字串替換；比對兩次查詢結果（排除 `state`）
- [x] 4.4 `tests/acceptance/data/questions.json`：由 `sample-02.expected.json` 改寫，text 與 table 類全數納入，圖片承載的挑 10 題；附一個測試檢查它與標準答案的 `slide`、`kind` 一致

## 5. 測試框架自有的 agent 與 plugin

- [x] 5.1 `tests/acceptance/plugins/alt_extract/`：manifest 與 `run`，以 python-pptx 讀出每頁的原生文字與表格，每段一個節點，locator 到頁
- [x] 5.2 `tests/acceptance/agents/probe/`：manifest 與 `handle`，依請求嘗試引用未讀項目、未宣告的通道、覆寫 classification、連指定位址，並回報每項結果
- [x] 5.3 `tests/acceptance/agents/memo/`：manifest 與 `handle`，查詢後存入 memory，或依請求取回

## 6. Fake driver

- [x] 6.1 `tests/acceptance/fake.py`：治理（project、成員、grant、catalog、audit）與 access（`query`、`trace`、三種狀態）
- [x] 6.2 Pipeline 與發佈：以 5.1 的邏輯做 Extract；上傳、取代版、重跑、審核沿用、發佈、鎖定、指標移動、撤回傳播
- [x] 6.3 Agent：以字元重疊檢索回答的 QA；執行 5.2、5.3 的 handler；已讀集合、classification、citation 檢查；讀取 memory 時核對來源仍可取用（撤回與撤銷）
- [x] 6.4 觀測：`list_records`、`gateway_log`、`storage_locations`（資料端依資料管理 project、消費端依調取 project）、`location_contains`、`forbidden_targets`、`platform_build_id`
- [x] 6.5 九種可指定的缺陷；檔案開頭標示「僅供驗證測試，不是參考實作」

## 7. 九個驗收測試

- [x] 7.1 測試 1 回答可引用到頁（`m1`）
- [x] 7.2 測試 2 無 grant 取不到（`m2`）
- [x] 7.3 測試 3 儲存不混放（`m2`）
- [x] 7.4 測試 7 model 呼叫全經 gateway（`m2`）
- [x] 7.5 測試 8 agent 邊界（`m2`）
- [x] 7.6 測試 4 撤回立即生效（`m3`）
- [x] 7.7 測試 5 審核不被重跑覆蓋（`m3`）
- [x] 7.8 測試 6 版本鎖定（`m3`）
- [x] 7.9 測試 9 換 plugin 不改框架（`m3`）

## 8. 自我檢驗

- [x] 8.1 `KMP_DRIVER=tests.acceptance.fake:make` 時九個測試全部通過
- [x] 8.2 `tests/acceptance/test_selftest.py`：植入第 n 種缺陷的 fake 使第 n 個測試失敗（n = 1…9）
- [x] 8.3 未設定 `KMP_DRIVER` 時九個測試以明確訊息失敗；`-m m1` 只執行測試 1

## 9. 文件

- [x] 9.1 根目錄 `README.md`：目錄結構、依賴規則、如何執行驗收測試、如何為真實系統寫 driver
- [x] 9.2 更新 `samples/README.md`：測試 9 改用替換用 pptx plugin，不需 pdf
- [x] 9.3 `design-notes.html` 10.3 的 F1 與「下一步」依實作結果更新
