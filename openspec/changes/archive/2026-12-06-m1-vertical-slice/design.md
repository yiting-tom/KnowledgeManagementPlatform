## Context

- 現有：`kmp-sdk`（A1 0.5-draft 的宣告）、驗收測試框架、fake。平台本體尚未有任何程式碼。
- M1 的範圍依 design-notes 10.4：B1–B5、C2、D1、E1、E4 的最小版本，其餘可為最簡實作。
- D75 規定設計階段不做選型。需求方於 2026-12-06 指定 LiteLLM（D110），並提出 Dagster、PostgreSQL、Milvus、MinIO 作為候選。
- 可用的 LiteLLM 位於內部網路，經 VPN 連線；目前列出的 model 有具視覺能力的對話 model，沒有 embedding model。
- Model 只能在 `<HOST_C>`、`<OCR_HOST>`、`<MODEL_HOST>` 上執行；開發機只跑平台與儲存。

## Goals / Non-Goals

**Goals:**

- 測試 1 在真實系統上通過，命中率量得到檢索品質。
- M1 寫下的結構（id、指紋、lineage、依 project 分開的儲存、access layer 是唯一讀取路徑）在 M2、M3 不必重寫。

**Non-Goals:**

- 行程隔離、Keycloak、HTTP binding、審核介面、撤回、版本鎖定與回退、agent memory、tools、peers、conformance suite。
- 部署到 k8s。

## Decisions

### 1. 單一行程，以 Python 函式呼叫

M1 的平台是一個 Python 套件，driver 直接呼叫各模組的公開函式。架構圖的七種行程在 M2 切開（測試 8 需要）。

- 模組之間只經各自 `__init__.py` 匯出的函式互相呼叫，不共用資料庫連線以外的狀態，之後切成行程時邊界已在。
- Plugin 與 agent 在同一個行程內執行，`ctx` 是真的物件而非轉送用的 SDK。**M1 不提供隔離的保證**，README 須寫明。
- 替代方案：一開始就以 HTTP 服務切開。捨棄，因為測試 1 不需要，且會把第 4 週的預警點往後推。

### 2. 選型與引入的時點

| 元件 | 用途 | 何時引入 | 理由 |
|---|---|---|---|
| LiteLLM | Model gateway（D110） | M1 | Extract 讀圖與問答都要呼叫 model |
| PostgreSQL | Control plane、record、審核疊加層、audit、gateway 紀錄 | M1 | Id、指紋、lineage 的查詢與唯一性約束一開始就要對；之後換儲存要重寫每個模組 |
| MinIO | 來源檔的不可變副本、asset | M1 | 來源檔必須逐位元保存；bucket 是現成的 project 邊界 |
| Milvus | Chunk set 的 serving store | M1 | 內建 BM25 全文檢索與中文斷詞，沒有 embedding model 也能用；之後加上向量欄位即成為混合檢索 |
| Dagster | 決定何時、以什麼順序執行與重試（D112） | M2 | Dagster 不持有資料與 lineage，所以可以晚接；M1 先把它要呼叫的兩個函式寫對 |

Dagster 的角色已決定（D112–D115）。M1 的 `pipeline` 模組因此只提供兩個函式，沒有「從頭跑到尾」的流程：

- `pending(project)`：依 D113，列出上游 reviewed view 已變化、尚未處理的（階段, 處理單位）。判斷依據是框架記錄的輸入指紋，不是 Dagster 的紀錄。
- `run_unit(project, stage, unit)`：執行一個處理單位的一個階段並原子提交。

Driver 的 `run_pipeline` 在 M1 是一個迴圈：反覆取 `pending` 並呼叫 `run_unit`，直到沒有待處理的項目。M2 接上 Dagster 時，由 sensor 呼叫 `pending`、由 asset 呼叫 `run_unit`，迴圈移除，兩個函式不變。`run_unit` 不得把內容寫進回傳值或 log，只回報 id 與計數。

### 3. 依 project 分開的儲存（D73、D106）

| 儲存 | 資料管理 project | 調取 project | Control plane |
|---|---|---|---|
| PostgreSQL | 每個 project 一個 schema（`dp_<id>`） | M1 無 | schema `control` |
| MinIO | 每個 project 一個 bucket | M1 無 | — |
| Milvus | 每個 artifact version 一個 collection，名稱含 project id | — | — |

Schema 是邏輯上的分隔，同一個資料庫帳號讀得到全部。M2 的測試 3 只檢查「位置不混放」，schema 足夠；若審閱時要求憑證層級的分隔，改為每個 project 一個資料庫與一個角色，影響只在 `storage` 模組。這一點列為 Open Question。

### 4. Pipeline 與 plugin

- `storage` 存 record 為 A1 第 1 節的 JSON，另把 `id`、`type`、`stage`、指紋、來源版本拆成欄位以供查詢。
- 階段的順序：Acquire（框架內建的手動上傳）→ Extract → Densify → Cluster → Synthesize → Compose。各階段由上游的變化觸發（第 2 點），Compose 產生的 chunk 要等明確的發佈動作才對外。
- Plugin：
  - `plugins/extract_pptx`：python-pptx 讀原生文字與表格（每段、每列一個節點）；圖片以 `ctx.blob.put` 存成 asset，再以 `ctx.model.call` 請視覺 model 描述，描述成為節點。Locator 到頁。
  - `plugins/densify_basic`：把同一頁的節點合併成帶標題脈絡的單元，不呼叫 model。
  - Cluster 與 Synthesize 不建立 plugin：沒有 plugin 認領時框架原樣通過。
  - `plugins/compose_chunks`：單元即 chunk，`support` 指回單元。
- 審核狀態一律為 `auto-passed`。
- 測試框架自有的 `alt_extract` 與 `extract_pptx` 的差異在於後者會讀圖。

### 5. Access layer 與檢索

- 發佈時把 chunk 與隨附的 lineage（D109）寫入該 version 的 Milvus collection；`current` 指標存在 PostgreSQL。
- `query` 的 `{"text", "top_k"}` 以 Milvus 的 BM25 全文檢索執行。
- `trace` 只讀 collection 中隨版本發佈的 lineage。
- 每次呼叫先在 PostgreSQL 查成員資格與 grant，再讀 Milvus，最後寫 audit。
- 升級路徑：LiteLLM 上有 embedding model 時，在 collection 加向量欄位，`query` 改為混合檢索。Compose 的輸出不變。

### 6. Agent runtime 與問答 agent

- `agent_runtime` 提供 `AgentContext`：`knowledge` 轉給 access layer 並累積已讀集合；`model` 轉給 gateway；`emit` 檢查通道與引用、加註 classification。`memory`、`tools`、`peers` 丟出 `NotImplementedError`。
- `agents/qa`：以問題查詢 `top_k` 筆，把內容以資料的形式交給 model 並要求標出依據的項目編號，引用 model 選出的項目；model 未選出任何項目時引用排名最前的一筆。

### 7. Gateway

- `gateway.call(project, model, messages)` 以 OpenAI 相容的 HTTP 送往 LiteLLM，位址與 key 取自 `KMP_GATEWAY_URL`、`KMP_GATEWAY_KEY`，並在 PostgreSQL 記一筆 `{project, model}`。
- Model 名稱取自 manifest；專案層的 `cfg` 可覆寫，使同一個 plugin 可換 model 而不改程式碼。
- M1 全平台共用一把 key。每個 project 一把 virtual key 與內容紀錄的分開存放（D107）在 M2。

### 8. 題目改寫與門檻

- 20 題計分題逐題改寫：換同義詞、換問法、不沿用原文的連續片語。圖片承載的 10 題維持只記錄。
- Fake 的字元重疊檢索因此不再全數命中；自我檢驗對 fake 使用較低的門檻（實測後定），九種缺陷仍須各使對應的測試失敗。
- 真實系統的門檻在 M1 完成時依實測調整一次，寫回 `hit_rate()` 的預設值並記入決策日誌。

## Risks / Trade-offs

- [BM25 對改寫後的題目命中率不足 0.8] → 先量。不足時的順序：調整 Densify 的單元大小 → 請需求方在內部主機上部署 embedding model 並改為混合檢索。
- [LiteLLM 的 model 名稱或可用性變動] → Model 名稱可由 `cfg` 覆寫；gateway 的錯誤原樣回報為該處理單位失敗。
- [M1 沒有隔離，被誤認為已具備邊界保證] → README 與 driver 的未實作方法都標明里程碑；測試 8 在 M1 不會通過。
- [Milvus 在開發機占用資源偏高] → 使用 standalone 模式；真的不可行時以 Milvus Lite 代替，介面相同。
- [合成樣本經 LiteLLM 送到 model，model 服務是否保留內容未確認] → 只送合成資料；真實資料上線前須先回答 design-notes 第 12 節的該項。

## Migration Plan

沒有既有系統。`deploy/compose.yaml` 啟動三個儲存；`uv sync` 安裝；以環境變數提供 gateway 的位址與 key。回復方式為 `docker compose down -v`。

## Open Questions

1. 公司的 k8s 環境是否允許每個步驟一個 pod 並依 project 給憑證（D115）。不影響 M1。
2. PostgreSQL 以 schema 分隔是否符合 D73 的本意，或須每個 project 一個資料庫與角色。
3. LiteLLM 的 key 由誰核發；M2 需要可建立 virtual key 的權限。
4. 是否在內部主機上部署 embedding model，以及由誰加入 LiteLLM 的設定。
5. Extract 與問答各用哪一個 model。
