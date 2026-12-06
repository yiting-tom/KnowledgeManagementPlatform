## Why

驗收測試框架已完成，但九個測試目前只在記憶體內的假系統上通過。M1（D96）要求測試 1「回答可引用到頁」在真實系統上通過：上傳一份 pptx，跑完六個階段，發佈 chunk set，問答 agent 的回答引用到正確的頁。M1 在最長的依賴鏈上，是 10 週期程的預警點。

## What Changes

- 新增 `packages/kmp-platform`（import 名稱 `kmp_platform`），只實作測試 1 需要的最小版本：control（project、成員、grant、audit）、storage、pipeline、artifact、access、agent_runtime、gateway。
- 新增三個 plugin（`plugins/extract_pptx`、`densify_basic`、`compose_chunks`）與問答 agent `agents/qa`，都只依賴 `kmp-sdk`。
- 新增真實系統的 driver `kmp_platform.driver:make`，實作測試 1 用到的 12 個 Driver 方法；其餘方法丟出 `NotImplementedError`，留給 M2、M3。
- 第一次選型（D75 之後）：model 呼叫經 LiteLLM（D110）；PostgreSQL 存 control plane、record 與 audit；MinIO 存來源檔與 asset；Milvus 作為 chunk set 的 serving store。Dagster 延到 M2 引入。
- 新增 `deploy/compose.yaml`，在開發機啟動 PostgreSQL、MinIO、Milvus。
- 改寫題目檔：題目不得與原文逐字相近，使測試 1 量得到檢索品質；依實際結果調整一次命中率門檻。

M1 **不做**：行程隔離（plugin 與 agent 邊界代理）、Keycloak、審核介面、撤回、版本鎖定、agent memory、依 project 分開的 gateway key。這些屬於 M2、M3，M1 的做法不得妨礙之後補上。

## Capabilities

### New Capabilities

- `platform-slice`：平台的端到端最小切片，從上傳到問答，以及它使用的儲存與 model gateway。

### Modified Capabilities

- `acceptance-harness`：題目檔新增「題目須為改寫」的要求。

## Impact

- 新增程式碼：`packages/kmp-platform`、`plugins/*`、`agents/qa`、`deploy/compose.yaml`。
- 新增相依套件：`psycopg`、`minio`、`pymilvus`、`httpx`、`python-pptx`（plugin）。
- 執行環境：開發機需要 Docker；需要可連到 LiteLLM 的網路與一把 key（由環境變數提供，不寫入檔案）。
- `tests/acceptance/data/questions.json` 與 fake 的自我檢驗門檻會變動。
- 測試內容（合成的樣本）會送到 LiteLLM 後面的 model。
