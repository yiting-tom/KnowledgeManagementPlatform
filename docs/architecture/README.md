# 架構圖

| | |
|---|---|
| 狀態 | 初稿（2026-12-06），待團隊審閱 |
| 原始檔 | `architecture.drawio`（五頁，可用 draw.io 開啟修改） |
| 依據 | `design-notes.html`、`spec/A1-contract-and-interfaces.md` 0.4-draft |
| 範圍 | C4 第 1、2 層、資料流圖，以及兩個容器的第 3 層（元件）。其餘容器的元件圖與部署圖，待各組實作與選型後再畫 |

容器的切分依一條原則：**持有不同憑證的程式碼在不同行程中執行**。圖中的容器是邏輯上的行程種類，不代表部署數量或選型。

## 1. 系統情境（C4 第 1 層）

![系統情境](c4-1-context.png)

| 對象 | 與平台的關係 | Skeleton 的狀態 |
|---|---|---|
| 資料管理者 | 上傳、審核、發佈、撤回；核准 grant | 真實 |
| 知識使用者 | 向 agent 提問，取得帶出處的回答 | 真實 |
| Agent 開發團隊 | 以 template 開發並註冊 agent；申請 grant | 真實 |
| Plugin 開發團隊 | 提交 plugin，通過 conformance test 後上線 | 真實 |
| 其他團隊的應用 | 不在平台上執行，經 access layer 取用知識 | 真實（一種 binding） |
| 來源系統 | 文件的來源 | 以手動上傳暫代 |
| Keycloak | 驗證人與 agent 的身分；不負責授權 | 真實 |
| 簽核系統 | Grant 與 ingest 的簽核 | 以平台內指定核准人暫代 |
| HR 系統 | 部門以上的組織與成員 | 以手動維護暫代；內容待確認 |
| Model 服務 | LLM 與 VLM，只經 model gateway 呼叫 | 真實 |

## 2. 容器（C4 第 2 層）

![容器](c4-2-container.png)

橘色的兩個容器執行的是其他團隊的程式碼，沒有任何憑證，也沒有網路。

| 容器 | 職責 | 持有的憑證 | 工作項目 |
|---|---|---|---|
| Control plane | Project、成員、grant、catalog、audit；與 Keycloak、簽核、HR 的整合 | 控制資料庫；簽核與 HR 的連線 | A2 |
| Pipeline 服務 | 上傳、執行各階段、檢查不變量、審核疊加層、發佈、撤回傳播 | 各資料管理 project 儲存的讀寫 | B1、B2、B6、C1、C2 |
| Plugin 隔離行程 | 執行一個 plugin 的 `run()`；對外只能經 handle 回呼 Pipeline 服務 | 無 | B1（執行環境）、B3–B5、B7（plugin） |
| Model gateway | 所有 model 呼叫的唯一通道；計量；紀錄 | Model 服務 | A3 |
| Access layer | 唯一的 PEP；每次請求查成員與 grant；Query、Trace | Serving store 的唯讀 | D1 |
| Agent 邊界代理 | Template 的平台端：代 agent 程式碼執行五種邊界上的動作，維護已讀集合，加註 classification 與出處 | 該 agent 的 Keycloak client 身分；agent memory | E1、E2、E3 |
| Agent 程式碼 | Team 撰寫的 `handle()`；只能經 `ctx` 呼叫邊界代理 | 無 | E4 與其他團隊 |

| 儲存 | 內容 | 分隔單位 | 誰可寫 | 誰可讀 |
|---|---|---|---|---|
| 來源副本 | 上傳檔案的不可變副本 | 資料管理 project | Pipeline 服務 | Pipeline 服務 |
| 衍生資料 | 各層 record、審核紀錄、artifact 版本 | 資料管理 project | Pipeline 服務 | Pipeline 服務 |
| Serving store | 已發佈的 artifact version | 資料管理 project | Pipeline 服務 | Access layer |
| 控制資料庫 | Project、成員、grant、catalog、audit。**不含知識內容** | 全平台一個 | Control plane | Control plane |
| Gateway 紀錄 | 計量；送出的內容 | 呼叫方的 project | Model gateway | Model gateway |
| Agent memory | Agent 留存的內容，每筆帶來源的 item_id | 調取 project（每個 agent 各自一份） | Agent 邊界代理 | Agent 邊界代理 |

## 3. 資料流與信任邊界

![資料流與信任邊界](dfd-trust-boundaries.png)

紅色實線是帶知識內容的流，灰色虛線是控制與授權的流，紅色虛線框是信任邊界。

| # | 內容 | 從 → 到 | 把關者與檢查 | 驗收測試 |
|---|---|---|---|---|
| 1 | 文件、classification、owner | 資料管理者／來源系統 → Pipeline 服務 | Pipeline 服務：必填欄位、等級上限、ingest 簽核模式 | 1 |
| 2 | 不可變副本 | Pipeline 服務 → 來源副本 | 寫入該 project 自己的儲存 | 3 |
| 3 | 輸入（reviewed view）／草稿 | Pipeline 服務 ↔ Plugin 隔離行程 | 只交給本處理單位的輸入；回傳後檢查框架層不變量 | 9 |
| 4 | Plugin 送往 model 的內容 | Plugin → Pipeline 服務 → Model gateway → Model 服務 | Gateway：manifest 是否列出該 model；計入資料管理 project | 7 |
| 5 | Record、審核紀錄 | Pipeline 服務 ↔ 衍生資料 | 審核紀錄 append-only | 5 |
| 6 | Artifact version | Pipeline 服務 → Serving store | 發佈是明確動作；版本不可變 | 6 |
| 7 | 項目 | Serving store → Access layer | 每次請求查成員與 grant | 2 |
| 8 | Envelope | Access layer → 其他團隊的應用／Agent 邊界代理 | 不含 `flagged`、`tombstoned`；寫 audit | 1、2 |
| 9 | 知識 | Agent 邊界代理 → Agent 程式碼 | 記入本次執行的已讀集合 | 8 |
| 10 | Agent 送往 model 的內容 | Agent 程式碼 → 邊界代理 → Model gateway → Model 服務 | Gateway：計入調取 project | 7 |
| 11 | 回答、classification、出處 | Agent 程式碼 → 邊界代理 → 知識使用者 | 通道已宣告；出處在已讀集合內；classification 由代理加註 | 8 |
| 12 | 記憶 | Agent 邊界代理 ↔ Agent memory | 每筆帶來源的 item_id | 4 |
| 13 | 撤回 | 資料管理者 → Pipeline 服務 → 衍生資料、Serving store | 沿實際輸入集合傳播 | 4 |
| 14 | 來源是否仍可取用 | Agent 邊界代理 → Access layer（讀取記憶時） | 來源已撤回或 grant 已撤銷時，不交回該筆記憶 | 4 |

## 4. 元件（C4 第 3 層）

只畫兩個容器，粒度到「模組」為止，也就是 `kmp_platform` 之下各組負責的那一層。模組內部的類別與函式不畫。

其他五個容器各自只對應一個模組、由一個組負責，元件圖不會比容器圖多出資訊，所以不畫。

### 4.1 Pipeline 服務

![Pipeline 服務的元件](c4-3-component-pipeline.png)

這個容器由三個組共同負責，組與組之間的介面就是下表各元件之間的箭頭。

| 元件 | 職責 | 工作項目 | 負責的組 |
|---|---|---|---|
| 上傳入口 | Acquire：不可變副本、classification 與 owner 必填、文件版本 | B2 | Pipeline 框架 |
| Stage runtime | 切分處理單位、呼叫 plugin、逐單位提交、時限與重試 | B1 | Pipeline 框架 |
| Handle 服務 | 接 plugin 的 `ctx` 回呼（model、blob）；記錄實際輸入集合 | B1 | Pipeline 框架 |
| 契約與不變量 | 配發 id、計算指紋與 classification、填寫 lineage；檢查三條框架層不變量 | A1、B1 | 基礎與治理定契約，Pipeline 框架實作檢查 |
| 審核疊加層 | 審核動作的 API；產生 reviewed view | C1 | Pipeline 框架 |
| 發佈 | 取快照、經 Stage runtime 執行 composer、產生 artifact version 與 lineage、移動 current 指標 | C2 | Artifact 與 access |
| 撤回傳播 | 沿實際輸入集合把 tombstone 傳到衍生資料與 serving store | B6 | Pipeline 框架 |
| 儲存介面 | 容器內唯一接觸儲存的元件；每次操作限定在一個資料管理 project | A4 | 基礎與治理 |

圖上為了清楚省略了兩條線：「發佈」經 Stage runtime 執行 composer；各元件向 Control plane 查詢 project 設定。

### 4.2 Agent 邊界代理

![Agent 邊界代理的元件](c4-3-component-agent-proxy.png)

這是 D105 新增的容器。五種邊界各對應一個元件，另有一個元件管理「一次執行」。

| 元件 | 對應的邊界 | 職責 | 工作項目 |
|---|---|---|---|
| 執行管理 | — | 接收請求、建立一次執行、維護該次執行的已讀集合 | E1 |
| ctx 端點 | — | 接 agent 程式碼的 handle 呼叫並分派 | E1 |
| 知識代理 | 進入 | 以 agent 的身分呼叫 access layer；回傳的項目記入已讀集合 | E1 |
| Model 代理 | 送往 model | 經 gateway 呼叫；保留依已讀集合檢查的檢查點 | E1 |
| 記憶代理 | 留存 | 寫入時記錄來源；讀取時向 access layer 核對來源仍可取用 | E3 |
| 輸出檢查 | 離開 | 通道已宣告、出處在已讀集合內、加註 classification | E1 |

「橫向」邊界（tool 與其他 agent）不在 skeleton 的範圍，圖上沒有畫。

### 4.3 Extract 階段

![Extract 階段的元件](c4-3-component-extract.png)

變更 `extract-components` 的設計，已實作，依據 D117–D125。原始檔為 `architecture.drawio` 的第 6 頁。各 plugin 讀寫的 type 與設定方式見根目錄 `README.md` 的「Extract 的部件」。

- Extract 由十個 plugin 組成（圖上是變更 `extract-components` 當時的七個），以 record 的 type 串接，框架據此排出順序。分三層：原生結構（不呼叫 model）、逐張圖片（先 OCR 再交給視覺 model）、整頁（只輸出元素之間的關係）。
- 圖中容器之間的箭頭是「這一層的產出被下一層讀取」；實際上每個 plugin 只讀取符合自己 `input_types` 的 record。
- 框架以（plugin, 處理單位）記錄輸入指紋並提交，所以各 plugin 各自升級與略過。
- Model 與 OCR 都只經 gateway；gateway 的快取以 project 為界。
- 標示「選用」的 plugin 可由 project 的設定關閉。
- 變更 `extract-marks-and-tables`（D140）之後多一個 plugin「標記解讀」（圖上未畫）：程式找出疊在其他元素上的標記，視覺 model 看局部影像判定它標到什麼，程式核對。解析改為也讀頁面影像，用來對齊表格的格線並取樣底色；嵌入的活頁簿與貼圖的表格都成為 `core/node.table`。選用的 plugin 失敗時不再擋住同階段在它之後的 plugin。
- 變更 `recognize-table-images`（D143）之後再多一個 plugin「貼圖表格」（圖上未畫）：類型為 `table` 的圖片經 gateway 的 `ctx.ocr.table` 交給 OCR 服務的表格辨識（docling TableFormer 加 OpenCV），產出 `origin: ocr` 的 `core/node.table`；圖片描述不再轉表格，整個過程不經生成式 model。
- 變更 `adjudicate-highlights`（D145）之後再多一個 plugin「標示的裁決」（圖上未畫）：排在標記解讀與貼圖表格之後、圖片描述與整頁解讀之前。程式把一頁上的底色、文字顏色、螢光標示與標記分組，交給只讀文字的 model 判定意義，程式核對圖例的原文與數字，產出帶 `meaning` 的 `emphasis`。它與整頁解讀、圖片描述互相讀對方輸出的 type，先後由 manifest 的 `before` 決定，這是 type 推導之外唯一的排序依據。
- 變更 `densify-atomic-facts`（D139）之後，Densify 有兩個 plugin：頁單元（不呼叫 model）與原子事實（表格由程式逐列拆，其餘一頁呼叫一次 model 並由程式核對引用與數字）。兩者都發佈；`support` 可以帶 `within` 把位置縮小到上游 record 的一部分（表格的一列）。
- 變更 `extract-shared-types`（D128–D138）之後：輸出分為跨格式共用的 `core/node.*` 與階段內部的 `pptx/*`，Densify 只收到前者；程式劃出的與 model 判定的關係是同一個 type（`structure`），以 `origin` 區分；解析以讀者看到的畫面為準；位置只記在 locator，框架為每筆 record 算出 `lineage.locators`。

## 5. 逐條檢查資料流後發現的問題

檢查的方法：對每個儲存問「誰能讀、誰能寫、內容屬於誰」；對每條跨越信任邊界的內容流問「把關者是誰、能不能繞過」。

### 影響 A1 規格或工作項目

需求方已於 2026-12-06 決定全部採用建議的做法，記為 D105–D109，A1 已更新為 0.4-draft。

| # | 問題 | 採用的做法 | 影響 |
|---|---|---|---|
| 1 | **Agent 的邊界無法在同一個行程內強制。** A1 8.2 讓 template 在 `ctx` 裡檢查已讀集合、出處、輸出通道，但 team 的程式碼和 `ctx` 在同一個 Python 行程，可以直接拿行程內的憑證呼叫 access layer 或 gateway，繞過所有檢查。A1 對 plugin 已經處理了同樣的問題（10.2 第 11 項），agent 這邊還沒有 | 把 template 分成兩半：行程內的 `ctx` 只是 SDK；檢查與憑證放在另一個行程（圖中的 Agent 邊界代理）。Agent 程式碼的行程沒有憑證、網路只通到代理 | A1 8.2、8.3；E1、E2 的範圍增加 |
| 2 | **「儲存不混放」的適用範圍沒有說清楚。** 一個調取 project 可以取得多個資料管理 project 的 grant，它的 agent memory 必然同時存有多個資料管理 project 的內容。照字面，這違反測試 3 | 明定規則：資料端的儲存（來源副本、衍生資料、serving store）以資料管理 project 為分隔單位；消費端的儲存（agent memory、agent 呼叫的 gateway 紀錄）以調取 project 為分隔單位 | D74 的文字；測試 3 的判定條件 |
| 3 | **Gateway 的內容紀錄會混放。** A1 5.2 要求 gateway 記錄送出的內容。若是單一儲存，兩個資料管理 project 的內容就放在一起 | Gateway 的內容紀錄依呼叫方的 project 分開存放；跨 project 共用的部分只留計量 | A3 |
| 4 | **Grant 撤銷後，agent memory 仍留有內容。** A1 7.3 規定 grant 撤銷在 access layer 立即生效，但 agent 已經存進 memory 的內容不受影響。A1 8.2 只處理了來源被撤回的情況 | 讀取記憶時，由邊界代理向 access layer 核對每個來源目前是否仍可取用（資料流 14）。撤回與撤銷都在下一次讀取時生效，也不需要另建事件通道把撤回通知到 memory；實體刪除可以延後 | A1 8.2；B6、E3 變簡單；測試 4 增加撤銷的情境，時限改為立即 |
| 5 | **`trace` 不應越過發佈邊界。** Artifact 是發佈邊界，access layer 只讀 serving store。但 `trace` 若要追回上游 record，就得去讀衍生資料，裡面有未審核、未發佈的內容 | Composer 把快照當下的 lineage 一起發佈進 artifact version，`trace` 只讀 serving store。審核者查看 record 是資料管理端的操作，走 Pipeline 服務，不走 access layer | A1 7.3；C2；驗收測試的 Driver 需要資料管理端的讀取方法 |

### 需要確認的事實與已知的限制

| # | 事項 |
|---|---|
| 6 | **Model 服務在平台之外。** 資料流 4 與 10 把知識內容送出平台。須確認 model 服務不保留請求內容；若它有自己的紀錄，那是一個平台管不到、而且混放所有 project 的儲存 |
| 7 | **Pipeline 服務是權限最大的元件**，持有所有資料管理 project 儲存的寫入憑證。建議每次執行只取用該 project 的憑證，這屬於實作細節，由 B 組決定 |
| 8 | **已經離開平台的內容收不回來。** 撤回與撤銷對已送出的回答（資料流 11）和已送往 model 的內容（資料流 4、10）無效。這是設計上的界線，須在對使用者的說明中寫明 |
| 9 | **控制資料庫的 audit 含所有 project 的 item_id 與 artifact 名稱。** 它不含知識內容，但能看 audit 的人可以知道未上 catalog 的 artifact 存在。Audit 的讀取權限須另行限制 |
