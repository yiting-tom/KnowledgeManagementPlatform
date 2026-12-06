## 1. 環境

- [x] 1.1 `deploy/compose.yaml`：PostgreSQL、MinIO、Milvus standalone；README 寫明啟動與清除方式
- [x] 1.2 建立 `packages/kmp-platform`（import 名稱 `kmp_platform`），加入 workspace 與相依套件
- [x] 1.3 設定讀取：儲存的位址、`KMP_GATEWAY_URL`、`KMP_GATEWAY_KEY`；缺少時以指出變數名稱的訊息失敗
- [x] 1.4 依賴規則：`tests/test_dependency_rules.py` 涵蓋 `packages/kmp-platform`（不得 import `tests`）

## 2. Control 與 storage

- [x] 2.1 `control`：使用者、資料管理 project、調取 project、成員、grant、audit 的資料表與函式
- [x] 2.2 `storage`：建立資料管理 project 時建立其 schema 與 bucket；record 的寫入與依 stage 查詢
- [x] 2.3 `storage`：來源檔的不可變副本與 asset 的 `read` / `put`
- [x] 2.4 Id 與指紋依 A1 第 1.1、1.2 節計算，附單元測試

## 3. Gateway

- [x] 3.1 `gateway.call`：OpenAI 相容的 HTTP 呼叫，記錄 `{project, model}`
- [x] 3.2 拒絕 manifest 未宣告的 model
- [x] 3.3 以實際的 LiteLLM 驗證文字與圖片各一次呼叫

## 4. Pipeline 與 plugin

- [x] 4.1 載入 plugin 套件（`manifest.yaml` 與 `run`），依 `(stage, input_types)` 分派
- [x] 4.2 `run_unit(project, stage, unit)`：建立 `StageContext`、呼叫 plugin、把 `Draft` 補成 record、原子提交並記錄輸入指紋；回傳值與 log 不含內容
- [x] 4.3 Acquire：手動上傳，classification 與 owner 必填
- [x] 4.4 Cluster 與 Synthesize 無 plugin 時原樣通過
- [x] 4.5 `plugins/extract_pptx`：文字、表格、圖片經視覺 model；locator 到頁
- [x] 4.6 `plugins/densify_basic`：同頁節點合併為帶標題脈絡的單元
- [x] 4.7 `plugins/compose_chunks`：單元即 chunk
- [x] 4.8 `pending(project)`：依輸入指紋列出待處理的（階段, 處理單位）；附測試：跑完後為空，上游變動後只列出受影響的單位
- [x] 4.9 Driver 的 `run_pipeline`：反覆取 `pending` 並呼叫 `run_unit` 直到為空，回傳失敗的處理單位

## 5. Artifact 與 access

- [x] 5.1 發佈：建立 artifact version、把 chunk 與 lineage 寫入該版本的 Milvus collection、移動 `current`
- [x] 5.2 `access.query`：查成員資格與 grant、BM25 檢索、組出 envelope、寫 audit
- [x] 5.3 `access.trace`：只讀隨版本發佈的 lineage，寫 audit

## 6. Agent

- [x] 6.1 `agent_runtime`：載入 agent 套件、`AgentContext`（knowledge、model、emit）、已讀集合、classification 加註、引用檢查
- [x] 6.2 `agents/qa`：檢索、請 model 選出依據、帶引用輸出

## 7. Driver 與驗收

- [x] 7.1 `kmp_platform.driver:make`：實作測試 1 用到的 12 個方法；其餘丟出標明里程碑的 `NotImplementedError`
- [x] 7.2 改寫 20 題計分題；調整 fake 自我檢驗的門檻；確認九種缺陷仍各使對應的測試失敗
- [x] 7.3 以 `KMP_DRIVER=kmp_platform.driver:make uv run pytest -m m1` 執行，記錄命中率
- [x] 7.4 命中率不足時依 design.md 的順序處理；定案門檻並寫回 `hit_rate()` 的預設值
- [x] 7.5 更新根目錄 `README.md`（啟動方式、M1 不提供的保證）與 `design-notes.html`（選型的決策、M1 結果）
