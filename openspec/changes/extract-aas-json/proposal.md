## Why

使用者有 AAS（Asset Administration Shell）的 JSON 檔。general pipeline 不收 `json`，所以 agent 查不到資產的屬性與單位。需求方在 2026-12-30 決定只做 AAS 的 JSON，其他 JSON 不做，檔案不超過 100 MB（D289）。

## What Changes

- 新增 Extract plugin `core.extract.aas`，認領 `json`。它讀 AAS metamodel V3，不呼叫 model，不連線，只用標準函式庫。
- 每個 SubmodelElement 是元素表的一列。`idShort` 相同的 submodel 共用一張表。名稱、定義、單位去重後寫進 `semantics` 表。
- 元素表太大時依內容分成數張，所以 100 MB 的檔不會超過 PostgreSQL 一筆 jsonb 的上限。一份檔的 AAS 加 submodel 不能超過 20,000 個。
- `core.synthesize.topics` 找跨批衝突時不列出全部的配對，所以記憶體不隨事實數的平方增加。輸出不變。
- 不是 AAS 的 JSON、V2 的結構、Value-only 的寫法都拒收，代碼固定，說明寫下一步。
- 預設 pipeline 裝這個 plugin，支援的副檔名由 16 種變成 17 種。
- 新增合成樣本 `samples/aas/` 與產生程式 `samples/gen_aas.py`。

不改現有的資料格式，不改平台核心。

## Capabilities

### New Capabilities

- `extract-aas`：AAS 的 JSON 怎麼變成共用層的紀錄，接受與拒收什麼，上限是什麼。

### Modified Capabilities

無。`pipeline-input-formats` 還在 `general-pipeline-formats` 這個 change，副檔名的清單在那裡更新。

## Impact

- 新目錄 `plugins/extract_aas/`。改 `plugins/synthesize_topics/` 找配對的程式。`samples/pipeline/run.py` 的 `PLUGINS` 多一項。
- 沒有新的套件。
- 原本副檔名是 `json` 的檔得到 `rejected_format`。現在它會上傳，不是 AAS 時狀態是 `failed`。
