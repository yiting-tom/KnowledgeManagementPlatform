# 架構圖

| | |
|---|---|
| 狀態 | 初稿（2026-12-06），待團隊審閱；2026-12-09 加入四個提案與三個範圍或設計變更（見下）；同日依 D177 移除以機密等級為前提的內容；2026-12-10 依 D178 改為「成品是成品部件的組合」（見下） |
| 原始檔 | `architecture.drawio`（六頁，可用 draw.io 開啟修改） |
| 依據 | `design-notes.html`、`spec/A1-contract-and-interfaces.md` 0.13-draft、`packages/kmp-platform/src/kmp_platform/` 的現行程式；變更 `host-plugin-services`、`run-on-dagster`、`define-artifact-formats`（D156–D167，其中 D156、D157、D160、D162–D166 已確認，D158、D159、D161、D167 為提案；Dagster 本身 D112–D115 已確認）、`access-four-formats`（D168–D172，提案）；2026-12-09 需求方的決定：agent 劃出範圍（D173）、新增取用紀錄（D174、D175）、移除 Plugin 隔離行程（D176）、平台不處理機密等級（D177）；2026-12-10 需求方的決定：成品是部件的組合（D178；修訂草案與待確認點見 `docs/artifact/composite-artifact-impact.md`） |
| 範圍 | C4 第 1、2 層、資料流圖，以及 Pipeline 服務（容器）與 Extract 階段（Pipeline 服務內的一組內建 plugin）的第 3 層；Agent 邊界代理的元件圖已停止維護。其餘容器的元件圖與部署圖，待各組實作與選型後再畫 |

容器的切分依一條原則：**持有不同憑證的程式碼在不同行程中執行**。圖中的容器是邏輯上的行程種類，不代表部署數量或選型。

**狀態的表示法。** 圖上每個框與箭頭屬於三種狀態之一（`architecture.drawio`、`behavior.drawio` 與 ER 圖共用）：

- **已實作**：實線，維持各圖原本的顏色（C4 的藍色、資料流圖的紅色與灰色）。以 `packages/kmp-platform/src/kmp_platform/` 的現行程式為準。
- **已確認、尚未實作**：綠色虛線（`#2E7D32`，框與箭頭）。A1 契約已定而程式沒做的（撤回與傳播、審核疊加層、grant 的申請、簽核、撤銷與失效、connector），以及需求方已確認的決定：D156、D157（plugin 以服務擁有者自架的服務交付，平台只呼叫與監控）、D114 與 D156 的 Dagster 排程、D160（內建 plugin 在平台行程內）、D162–D166（四種成品格式、一律經存取層、同一快照、撤回過濾）、D173（agent 移出）、D174 與 D175 第（1）–（5）項（取用紀錄）、D176、D178 的方向與第 (1)–(4) 點（成品是部件的組合；同型別可有多個部件、各有名稱；grant 只到成品；部件間引用在發佈時檢查、不合格整次不上架；不做成品樣板）。
- **提案、待需求方確認**：紫色虛線（框與箭頭）。D146（review-before-publish）、D158（服務可收哪些 project 的內容）、D159（每個 plugin 一個 Dagster asset，圖上以 `run_unit（提案）`、泳道圖 2 的「重新載入 code location」表示）、D161（服務協定細節：`GET /manifest`、`POST /run`、`register_service`）、D167（四種格式的命名、發佈時驗證、purge）、D168–D172（存取層的新操作）、D175 第（6）項、D178 的待確認點 Q5–Q19 與依它們寫的細節（部件的 `label` 與保留鍵 `part`、`refs` 的表示法、`follow` 查法、新資料表 `artifact_parts`、`artifact_part_versions`、位置命名）。

資料流圖的紅色與灰色已用來區分內容與控制，所以它的節點以綠色或紫色虛線框表示狀態，流則在名稱後加「（已確認、未實作）」或「（提案）」；`S` 編號的流（與 [threat-model.md](threat-model.md) 第 2 節相同）中，S5 已確認，其餘為提案。同一條箭頭兼含兩種狀態時（例如「發佈（撤回：A1，未實作）」），以已實作的部分決定線型，未實作的部分寫在標籤上。

**2026-12-09 的範圍與設計變更（不是提案，已反映在圖上）。**
- **Agent 劃出範圍**：agent 由另一個團隊開發，不在本平台範圍。原本的 Agent 邊界代理、Agent 程式碼、Agent memory 改畫成平台之外的一個外部系統「Agent 系統」，它和其他團隊的應用一樣經 access layer 取用。圖上只保留「Agent 系統 → Access layer」的取用；agent 的 model 呼叫、回答如何交給知識使用者、記憶，都是對方團隊的事。第 5 頁（4.2 節）保留但停止維護。
- **平台不處理機密等級（D177）**：需求方原話：「我們不用管機密等級問題，因為 data owner 能夠自己簽核哪些 accessor 才能拿，所以不必擔心機密問題」。存取控制只靠 grant。規劃者的解讀（**解讀，待確認**）：取消等級上限（project 的、plugin 服務的 `max_classification`）、等級沿 lineage 取最高與傳播、依等級判斷能否送給服務或 model、取用紀錄中的等級分布、回答上加註等級；撤回、grant、不透露存在、取用紀錄、lineage 不變。提案的做法已定為：`classification` 欄位只原樣記下（資料負責人自填的標籤），平台不依它做控制；plugin 服務註冊沒有 `max_classification`，也沒有 `classification_above_service` 失敗碼；取用紀錄沒有等級分布欄位（欄位是否整個移除仍待需求方確認）。送往服務型 plugin 與外部 model 的內容由誰把關待決（`design-notes.html` 第 12 節「D177 後續：送往服務與外部 model 的把關」），規劃者建議由資料負責人在為 project 啟用服務時決定。現行程式仍要求並計算 classification，見第 5 節 G11。
- **移除 Plugin 隔離行程**：隔離行程（無憑證、無網路）原本是為了讓平台載入非平台團隊寫的 plugin 目錄；其他團隊的 plugin 改為各自架服務後，內建 plugin 都由平台團隊撰寫，隔離的必要性不再，它也從未實作。改為：**內建 plugin 由平台團隊審核，在平台行程內執行**（Pipeline 服務載入）。

## 1. 系統情境（C4 第 1 層）

![系統情境](diagrams/c4/c4-1-context.png)

| 對象 | 與平台的關係 | Skeleton 的狀態 |
|---|---|---|
| 資料管理者 | 上傳、審核、發佈、撤回；核准 grant | 真實 |
| 知識使用者 | 經 Agent 系統或其他團隊的應用取得知識；不直接使用平台（2026-12-09 範圍變更） | 真實 |
| Agent 開發團隊 | 另一個團隊，開發 Agent 系統；為它申請 grant（2026-12-09 起 template 與執行環境不在本平台範圍） | 真實 |
| Agent 系統 | 另一個團隊開發與營運；經 access layer 取用知識，與其他團隊的應用相同 | 由對方團隊負責 |
| 服務擁有者（資料管理 project 的負責人） | 以平台範本架設 plugin 服務並註冊到平台（D156；註冊的方式為提案 D161）；服務內用哪個 model 與方法自行決定（D157） | 尚未實作 |
| 其他團隊的應用 | 不在平台上執行，經 access layer 取用知識 | 真實（一種 binding） |
| 來源系統 | 文件的來源 | 以手動上傳暫代 |
| Keycloak | 驗證人與 agent 的身分；不負責授權 | 真實 |
| 簽核系統 | Grant 與 ingest 的簽核 | 以平台內指定核准人暫代 |
| HR 系統 | 部門以上的組織與成員 | 以手動維護暫代；內容待確認 |
| Model 服務 | LLM、VLM 與 embedding；平台的程式只經 model gateway 呼叫 | 真實 |
| Plugin 服務（已確認、未實作） | 服務擁有者以平台範本架設並註冊；平台呼叫並做健康檢查，不管服務內用哪個 model 與方法（D156、D157） | 尚未實作 |

內建 plugin（`plugins/` 下）由平台團隊撰寫與審核（D176），不是外部角色，所以不在本圖。舊版的「Plugin 開發團隊：提交 plugin、通過 conformance test」已不符現行模型：其他團隊的 plugin 改由服務擁有者自架服務並註冊（D156）。**服務擁有者是否就是 project 管理員，尚未決定**（control plane 目前沒有「負責人」欄位），圖上不作認定，見 `design-notes.html` 第 12 節「是否補『project 負責人』」。

## 2. 容器（C4 第 2 層）

![容器](diagrams/c4/c4-2-container.png)

舊版圖上有兩個橘色容器（Plugin 隔離行程、Agent 程式碼），規則是「執行其他團隊的程式碼，沒有任何憑證，也沒有網路」。2026-12-09 兩者都拿掉了：Agent 程式碼隨 agent 劃出範圍；Plugin 隔離行程從設計移除（理由見開頭）。內建 plugin（`plugins/` 下）由平台團隊撰寫與審核，在 Pipeline 服務的行程內執行，與現行程式相同；它們的 model 與 OCR 只經 gateway，這是 `ctx` 介面的行為，不靠環境強制，而是靠平台團隊審核內建 plugin 的程式。

服務型 plugin（D156、D157 已確認，協定 D161 為提案）不在平台內：它在負責人自己的主機上執行，自己持有 model 的金鑰，自己呼叫自選的 model 與 OCR（D157），平台對它不能強制「沒有憑證、沒有網路」。提案的協定中，平台與服務之間只有兩個 HTTP 端點：Pipeline 服務送 `GET /manifest`（註冊與健康檢查）與 `POST /run`（一次一個處理單位，請求帶齊輸入的 record 與 blob），服務不回呼平台。平台對服務剩下的控制是送給哪個服務、哪些 project 的內容（哪些 project 啟用它；由誰把關待決，見 `design-notes.html` 第 12 節「D177 後續：送往服務與外部 model 的把關」；規劃者建議由資料負責人在啟用時決定），以及回應進入平台後的檢查（第 3 節）。原本還有「最高到哪個等級」，依 D177 取消。詳見 [threat-model.md](threat-model.md)。

| 容器 | 職責 | 實際持有的存取（現行程式）與提案下增加的 | 工作項目 |
|---|---|---|---|
| Control plane | Project、成員、grant、catalog；與 Keycloak、簽核、HR 的整合（整合尚未實作） | 控制資料庫；簽核與 HR 的連線 | A2 |
| Pipeline 服務 | 上傳、執行各階段（內建 plugin 在此行程內執行）、檢查不變量、發佈、project 設定（`set_profile`）。已確認未實作：審核疊加層、撤回傳播、服務型 plugin 的呼叫與監控、發佈時把成品的每個部件依型別寫進各自的儲存、部件間引用檢查（D178）。提案：服務的註冊（`register_service`）、健康檢查與呼叫的協定 | 各資料管理 project 的 PostgreSQL schema（`records`、`runs`）與 MinIO bucket（`sources/`、`assets/`）的讀寫；Milvus 的建立與寫入（`artifact.publish`）；控制資料庫的 `profiles`、`artifacts`、`artifact_versions` 寫入，`data_projects` 讀取。提案：`control.services` 寫入 | B1、B2、B6、C1、C2；B3–B5、B7（內建 plugin） |
| Dagster（已確認、未實作） | 排程：依平台的 `plan` 觸發執行、定期健康檢查（D114、D156）。以（plugin, 處理單位）呼叫 `run_unit`、每 60 秒呼叫 `check_service` 是提案（粒度與 sensor 為 D159，`check_service` 的協定為 D161）。不保存內容 | 無知識內容；與 Pipeline 服務同一個部署 | `run-on-dagster` |
| Model gateway | 內建 plugin 的 model 與 OCR 呼叫、平台自己的 embedding 呼叫（發佈時建索引、查詢時轉換問句）的唯一通道；計量；以 project 為界快取。服務型 plugin 的呼叫不經過它（D157） | Model 服務（LiteLLM）、OCR 服務、embedding 服務的連線；控制資料庫 `gateway_log` 寫入、`data_projects` 讀取；各資料管理 project 的 `call_cache` 讀寫（經 `storage.cache_get`／`cache_put`） | A3 |
| Access layer | 唯一的 PEP；每次請求查成員與 grant；Query、Trace。已確認未實作：四種部件型別的消費端一律經它、grant 涵蓋成品的全部部件（D178）、查詢時排除已撤回的資料（D163）、每次取用直接寫入取用紀錄（D174、D175）。提案：`query` 以 `op` 區分七種操作、請求指定部件（`part`）、沿引用走（`follow`）（見下） | Milvus 唯讀；控制資料庫的 `members`、`grants`、`data_projects`、`artifacts`、`artifact_versions` 讀取與 `audit` 寫入；經 Model gateway 呼叫 embedding。已確認未實作：各 project 的撤回狀態讀取（第 5 節第 10 項）、`access_log` 的 insert | D1 |

取用紀錄不是行程：D175 第（1）項已確認做成資料儲存、不另起服務行程，由 access layer 以只能 insert 的帳號直接寫入，所以列在下面的儲存表。

舊版表中的 Agent 邊界代理（E1–E3）與 Agent 程式碼（E4）兩列、以及 Plugin 隔離行程一列已移除：前兩者 2026-12-09 起屬對方團隊（原設計見 4.2 節），後者從設計移除。平台之外另有外部系統「Agent 系統」（另一個團隊），以及兩個已確認、尚未實作的外部系統：**Plugin 服務**（負責人以範本 `kmp-service` 架設，平台之外，持有服務自己的 model 金鑰）與它**自選的 model 與 OCR**（位置未知，可能在公司外）。

| 儲存 | 內容 | 分隔單位 | 誰寫（現行程式） | 誰讀 |
|---|---|---|---|---|
| 來源副本（MinIO 的 `sources/`） | 上傳檔案的不可變副本 | 資料管理 project（每個 project 一個 bucket `dp-<key>`） | Pipeline 服務 | Pipeline 服務 |
| Assets（同一 bucket 的 `assets/`） | plugin 經 `ctx.blob.put` 產生的檔案（頁面影像、裁圖） | 資料管理 project | Pipeline 服務 | Pipeline 服務 |
| 衍生資料（PostgreSQL 的 `dp_<key>` schema） | `records`、`runs`、model 呼叫快取 `call_cache`；審核紀錄（A1，未實作） | 資料管理 project | Pipeline 服務；Model gateway（`call_cache`） | Pipeline 服務；Model gateway；已確認未實作：access layer 讀撤回狀態 |
| Serving store：檢索索引（Milvus） | 已發佈的 artifact version 中的檢索索引部件；現行唯一的部件型別，一份成品只有一個 | 資料管理 project（現行每個版本一個 collection；D178 後每個部件版本一個） | Pipeline 服務（`artifact.publish` 直接寫） | Access layer |
| Serving store：RDB、graph（PostgreSQL，已確認未實作） | 表格與關係圖部件，每個部件版本一個 schema；RDB 的表由 record 推得，graph 為節點與邊的表 | 資料管理 project | Pipeline 服務 | Access layer |
| Serving store：檔案系統（MinIO，已確認未實作） | 檔案目錄部件，每個部件版本一個前綴，內含 `index.json` | 資料管理 project | Pipeline 服務 | Access layer |
| 控制資料庫（PostgreSQL 的 `control` schema） | Project、成員、grant、audit、`profiles`（project 設定）、`artifacts` 與 `artifact_versions`（artifact 的版本與 current 指標）、`gateway_log`；提案：服務註冊表 `control.services`。**不含知識內容** | 全平台一個 | Control plane；Pipeline 服務（`profiles`、`artifacts`、`artifact_versions`；提案：`services`）；Access layer（`audit`）；Model gateway（`gateway_log`） | Control plane；Pipeline 服務；Access layer；Model gateway |
| Gateway 紀錄（`control.gateway_log`） | 每次呼叫一筆：project、model、是否命中快取。不含送出的內容 | 全平台一張表 | Model gateway | 未限制 |
| 取用紀錄（`access_log`，已確認未實作） | 每次取用一筆：查詢內容、回傳項目的 id；不含回傳內容（D175 第（5）項） | 全平台一個（PostgreSQL 的 `access_log` schema，D175 第（2）項） | Access layer 直接寫入，以只能 insert 的帳號（D175 第（1）項） | 未定（D175 第（6）項，提案待確認） |

舊版表中的 Agent memory 一列已移除：2026-12-09 範圍變更後屬對方團隊（原設計：調取 project 為分隔單位，由邊界代理讀寫）。

**四種部件型別與成品的組合（已確認、未實作，D162–D166、D178；命名與發佈時驗證的細節 D167 與 D178 的待確認點為提案）。** 2026-12-10 起（D178），四種是成品部件（part）的基本型別，一份成品（artifact）由若干部件組成，例如 GraphRAG ＝ 關係圖＋表格＋檢索索引（見 `diagrams/artifact/artifact-6-composition.png`）；同型別可有多個部件、各有名稱；grant、catalog、版本都以整份成品為單位，全部部件取同一快照、一起換版；部件之間可以互相引用，發佈時由平台檢查，不合格整次不上架；不做成品樣板。同一 project 的多份成品是否也同一快照一起發佈待確認（Q5）。型別由 agent 取用資料的方式定義：檢索索引（相似度與關鍵字檢索）、RDB（下條件查詢）、檔案系統（逐層瀏覽閱讀）、graph（沿關係遍歷），只落在 Milvus、PostgreSQL、MinIO 三個服務上。內容由 data owner 的 Compose plugin（內建或服務型）決定，它照現有契約回傳 `core/chunk@0`、`core/row@0`、`core/file@0`、`core/graph.node@0`、`core/graph.edge@0`，由平台驗證、提交，發佈時依部件宣告寫進各部件的位置；plugin 不連任何儲存。每一筆資料帶平台填的必備欄位（`rid`、`review`、`state`、`lineage`、`lineage_ids`），plugin 無法設定。D164、D166 原列的 `classification` 依 D177 不再由平台計算（解讀，待確認；若保留，只是資料負責人自填的標籤，平台不解讀）。消費端一律經 access layer，只開固定的操作，見下一段。

**存取層的操作（提案，`access-four-formats`，D168–D172，都待需求方確認）。** 沿用現有的 `query` 入口，以 `request.op` 區分七種操作：`describe`（四種型別皆有）、`search`（檢索索引，現有）、`select`（RDB）、`list`、`read`（檔案系統）、`match`、`traverse`（graph）；另有 `discover`（catalog 查詢，不含形狀）與現有的 `trace`，兩者不是 `op`。D178 後（草案，待確認）：請求加 `part` 指定部件，`op` 依部件的型別；另提案 `follow` 沿部件間引用走（Q11）；`discover` 回部件清單（Q12）；envelope 的 `artifact` 加部件名。七個 `op` 加上這兩個共九個工具，以 MCP Tool 形狀寫成工具定義 `knowledge.<op>`，隨 `kmp-sdk` 交付；這版只交付工具定義，不起 MCP server。聚合、目錄、`describe` 的結果是「合成項目」，同一個 envelope 形狀；提案原寫的「classification 取參與者最高」依 D177 取消（解讀，待確認）。圖上只在連線標示，不逐一畫出操作：第 2 頁「Agent 系統 → Access layer」與「Access layer → Serving store」各有一條紫色虛線。提案原本把工具定義交給平台的 agent template、並在進入邊界加 `discover`；agent 劃出範圍後，工具定義是否仍由本平台交付、對方團隊的 agent 怎麼用，**介面待與對方團隊確認**。

**取用紀錄（`access_log`，已確認、未實作，D174、D175）。** 記錄每次取用，供用量統計與未來分析。需求方已確認：做成資料儲存，不另起服務行程，由 access layer 直接寫入（D175 第（1）項）；PostgreSQL 中另立 `access_log` schema（第（2）項）；每筆欄位照 `record-access-usage` design 2（第（3）項）；紀錄寫不進去時該次取用失敗（第（4）項）；記查詢內容本身與回傳項目的 id，不記回傳內容（第（5）項）。取用只記這一份：access layer 不再寫 access 的 audit，control plane 自身管理操作的 audit 不變（D174，需求方 2026-12-09 回覆「都沒問題」）。現行程式仍寫 `control.audit`，圖上照現況畫成實線，標籤註明將改寫取用紀錄。需求方提到未來可能在此做 cache，本版不設計。仍待決：誰可讀、保留期限（D175 第（6）項）；查詢條件值可能抄自內容，是否算 D73 的混放。

## 3. 資料流與信任邊界

![資料流與信任邊界](diagrams/c4/dfd-trust-boundaries.png)

紅色實線是帶知識內容的流，灰色虛線是控制與授權的流，紅色虛線框是信任邊界。綠色虛線框與標「（已確認、未實作）」的流是已確認、尚未實作；紫色虛線框與標「（提案）」的流是提案；`S` 開頭的流中 S5 已確認，其餘為提案。

服務型 plugin（已確認、未實作）多出兩個信任邊界：**服務擁有者的環境**（每個服務各一個）與**服務自選的 model 與 OCR**（位置未知）。圖上畫跨邊界的內容流 S2–S5、S8、資料流 15，以及控制流 S1（服務擁有者把註冊資訊交給 Pipeline 服務；由誰執行註冊指令未定）；其餘見 [threat-model.md](threat-model.md) 第 2 節：S6（服務直接呼叫平台的 OCR 服務，平台的 OCR 服務在本文件的圖上都沒有畫）、S7（Dagster 與 Pipeline 服務之間，同一個邊界內，只有 id、名稱與狀態）、S9（內建 plugin 送往 model，即資料流 4）。Dagster 不帶內容、不跨邊界，所以不畫在這張圖上。

| # | 內容 | 從 → 到 | 把關者與檢查 | 驗收測試 |
|---|---|---|---|---|
| 1 | 文件、owner | 資料管理者／來源系統 → Pipeline 服務 | Pipeline 服務：必填欄位、ingest 簽核模式。原有的等級上限依 D177 取消；現行程式仍要求 classification 必填（G11） | 1 |
| 2 | 不可變副本 | Pipeline 服務 → 來源副本 | 寫入該 project 自己的儲存 | 3 |
| 3（已移除） | 2026-12-09 移除 Plugin 隔離行程後，內建 plugin 在 Pipeline 服務的行程內，這條流不再跨邊界。編號保留不重排。原內容：輸入（reviewed view）／草稿，Pipeline 服務 ↔ Plugin 隔離行程；框架只交給本處理單位的輸入、回傳後檢查框架層不變量，這兩項檢查仍在 Pipeline 服務內進行 | — | — | 9 |
| 4 | Plugin 送往 model 的內容；發佈時送往 embedding 的 chunk 文字 | Plugin → Pipeline 服務 → Model gateway → Model 服務（embedding 由 `artifact.publish` 直接呼叫 `gateway.embed`） | Gateway：manifest 是否列出該 model（embedding 不經 manifest，用平台設定的 model）；`gateway_log` 記 project 與 model | 7 |
| 5 | Record、審核紀錄 | Pipeline 服務 ↔ 衍生資料 | 審核紀錄 append-only | 5 |
| 6 | Artifact version | Pipeline 服務 → Serving store | 發佈是明確動作；版本不可變 | 6 |
| 7 | 項目 | Serving store → Access layer | 每次請求查成員與 grant | 2 |
| 8 | Envelope | Access layer → 其他團隊的應用／Agent 系統（另一個團隊） | 不含 `flagged`、`tombstoned`（A1 7.1，現行未過濾）；寫 audit（D174 已確認改寫取用紀錄，見資料流 16） | 1、2 |
| 9（範圍外） | 知識 | Agent 邊界代理 → Agent 程式碼 | 記入本次執行的已讀集合 | 8 |
| 10（範圍外） | Agent 送往 model 的內容 | Agent 程式碼 → 邊界代理 → Model gateway → Model 服務 | Gateway：計入調取 project | 7 |
| 11（範圍外） | 回答、出處 | Agent 程式碼 → 邊界代理 → 知識使用者 | 通道已宣告；出處在已讀集合內。原有的「代理加註 classification」依 D177 不適用 | 8 |
| 12（範圍外） | 記憶 | Agent 邊界代理 ↔ Agent memory | 每筆帶來源的 item_id | 4 |
| 13 | 撤回 | 資料管理者 → Pipeline 服務 → 衍生資料、Serving store | 沿實際輸入集合傳播 | 4 |
| 14（範圍外） | 來源是否仍可取用 | Agent 邊界代理 → Access layer（讀取記憶時） | 來源已撤回或 grant 已撤銷時，不交回該筆記憶 | 4 |
| 15（已確認、未實作） | 已撤回的 id（不含內容） | 衍生資料 → Access layer（每次查詢） | Access layer 以每筆資料的 `lineage_ids` 排除已撤回者（D163）。D163 原有的「classification 取發佈時的值與來源目前值的較高者」依 D177 取消（解讀，待確認） | — |
| 16（已確認、未實作） | 查詢內容、回傳項目的 id；不含回傳內容（D175 第（5）項） | Access layer → 取用紀錄（`access_log` schema，直接寫入） | 帶查詢內容，所以畫成帶內容的流；寫不進去時該次取用失敗（D175 第（4）項）；讀取權限未設計（D175 第（6）項，提案待確認） | — |
| 17 | 查詢文字（轉成向量） | Access layer → Model gateway → Model 服務（embedding） | 版本有 `embed_model` 時才送；計入調取 project（`gateway.embed(access_project, …)`） | — |
| 18 | Model、OCR、embedding 的呼叫結果 | Model gateway → 衍生資料（該 project 的 `call_cache`） | 以資料管理 project 為界（D125）；呼叫方不是資料管理 project（例如調取 project 的查詢）時不寫快取 | — |
| S2–S4（提案） | `GET /manifest`；`POST /run` 的請求（輸入 record、`prev`、`cfg`、來源檔與 asset）與回應 | Pipeline 服務 ↔ Plugin 服務 | 只送啟用它的 project 的單位（D158 的啟用部分，待確認；D158 的等級上限依 D177 取消）。送哪些 project 的內容由誰把關，規劃者建議由資料負責人在為 project 啟用服務時決定（待決：`design-notes.html` 第 12 節「D177 後續：送往服務與外部 model 的把關」）；回應的檢查見下 | — |
| S5（已確認、未實作） | 服務送往它自選的 model 與 OCR 的內容 | Plugin 服務 → 服務自選的端點 | 無；平台看不到（D157） | — |
| S8（提案） | 在自己的 project 啟用他人的服務 | 資料管理者 → Pipeline 服務 | 設定版本記下 `by` 與時間；不檢查權限 | — |

資料流 4 的 model 呼叫只適用於內建 plugin；對服務型 plugin 改為 S2–S5，平台不再是 model 呼叫的把關者。資料流 7 在 D162 之後指四種格式的 serving store。

標「範圍外」的資料流 9–12、14 是 agent 內部或 agent 與使用者之間的流，2026-12-09 agent 劃出範圍後已從圖上拿掉，表中保留原內容供對方團隊參考；圖上只留資料流 8（Access layer → Agent 系統）。驗收測試 4、8 原本依賴這幾條流，需另行檢討（不在本文件範圍）。

提案對 S4（服務的回應）在平台端的檢查，除了內建 plugin 也有的出處、交代、`core/` type 的 schema、`origin` 之外：版本與建置須與註冊相符；輸出的 type 須在 manifest 的 `output_types` 內；`within` 須落在上游的範圍內；回應大小上限 64 MB；只存被輸出引用的 blob，且重算雜湊；不跟隨轉址。註冊時拒絕平台自己的端點；名稱全平台唯一；其他 project 已啟用時不得改位址（`host-plugin-services` design 第 1、2、6、8、11 節；原有的「不得調高等級上限」依 D177 取消）。這些都還沒有實作。

## 4. 元件（C4 第 3 層）

畫了三張：Pipeline 服務（容器）、Agent 邊界代理（舊設計中的容器，2026-12-09 起不在範圍，見 4.2）、Extract 階段（Pipeline 服務內的一組內建 plugin，不是容器）。粒度到「模組」為止，也就是 `kmp_platform` 之下各組負責的那一層。模組內部的類別與函式不畫。

其他容器各自只對應一個模組、由一個組負責，元件圖不會比容器圖多出資訊，所以不畫。

### 4.1 Pipeline 服務

![Pipeline 服務的元件](diagrams/c4/c4-3-component-pipeline.png)

這個容器由三個組共同負責，組與組之間的介面就是下表各元件之間的箭頭。

| 元件 | 職責 | 工作項目 | 負責的組 |
|---|---|---|---|
| 上傳入口 | Acquire：不可變副本、owner 必填、文件版本。現行程式另要求 classification 必填，D177 後改為選填標籤或移除（G11） | B2 | Pipeline 框架 |
| Stage runtime | 切分處理單位、呼叫 plugin、逐單位提交、時限與重試 | B1 | Pipeline 框架 |
| Handle 服務 | 接 plugin 的 `ctx` 回呼（model、blob）；記錄實際輸入集合 | B1 | Pipeline 框架 |
| 契約與不變量 | 配發 id、計算指紋、填寫 lineage；檢查三條框架層不變量。現行程式另以輸入最高者計算 classification，D177 後不再需要（G11） | A1、B1 | 基礎與治理定契約，Pipeline 框架實作檢查 |
| 審核疊加層（已確認、未實作） | 審核動作的 API；產生 reviewed view（A1 第 4 節） | C1 | Pipeline 框架 |
| 發佈 | `artifact.publish`：讀 Compose 的現行輸出（現行沒有快照與 reviewed view）、沿 support 算 lineage、呼叫 gateway 取 embedding、直接建立並寫入 Milvus collection、直接寫 `control.artifacts` 與 `artifact_versions`、移動 current 指標 | C2 | Artifact 與 access |
| 撤回傳播（已確認、未實作） | 沿實際輸入集合把 tombstone 傳到衍生資料與 serving store | B6 | Pipeline 框架 |
| 儲存介面 | `storage.py`：每個資料管理 project 的 PostgreSQL schema（`records`、`runs`、`call_cache`）與 MinIO bucket；每次操作限定在一個 project。**不是唯一接觸儲存的元件**：發佈直接寫 Milvus 與控制資料庫，Project 設定直接寫控制資料庫，Model gateway 經它寫 `call_cache`（見第 5 節「已知落差」） | A4 | 基礎與治理 |
| Project 設定 | `pipeline.set_profile`、`rollback_profile` 與 `profile.py`：覆寫 plugin 設定、啟用或關閉 plugin（含在自己的 project 啟用他人的服務，S8）；每次修改是一個新版本，直接寫 `control.profiles`；關閉的 plugin 經 `storage.retire` 讓輸出不再是現行 | B1 | Pipeline 框架 |
| 服務代理（提案，D161） | 服務型 plugin 的 `run`：組請求、判斷是否可送（該 project 是否啟用；原有的等級上限依 D177 取消）、送出 `POST /run`、檢查回應後以 `StageResult` 交回 Stage runtime；連不上時不提交 | B1 | `host-plugin-services` |
| 服務註冊與健康檢查（提案，D161） | `register_service`、`remove_service`、`check_service`；讀寫服務註冊表 | B1 | `host-plugin-services` |

圖上為了清楚省略了：Stage runtime 讀 project 設定（`profile.current`）與 `control.data_projects`。現行的「發佈」不經 Stage runtime 執行 composer（Compose 是一般的階段，發佈只讀它的現行輸出）。

Plugin 的兩種執行方式（服務型 plugin 已確認，D156、D157；協定細節為提案 D161）：
- **內建 plugin**：Stage runtime 呼叫 `run()`，plugin 經 `ctx` 回呼 Handle 服務取 blob、呼叫 model gateway。內建 plugin 由平台團隊撰寫與審核，在 Pipeline 服務的行程內執行，圖上畫成容器內的一個元件。舊版把它畫成獨立的「Plugin 隔離行程」（D74 的設計目標），2026-12-09 已從設計移除（理由見開頭）。
- **服務型 plugin**：Stage runtime 把它交給服務代理，代理送 `POST /run` 給已註冊的服務。服務不回呼，所以不經 Handle 服務與 gateway；它讀得到的 blob 只有請求帶去的那些。
- **排程與健康檢查**：Dagster（已確認、未實作，D112–D115；以下細節為提案：粒度與 sensor 為 D159，`check_service` 的協定為 D161）以 `run_unit` 觸發 Stage runtime，以 `check_service` 觸發健康檢查（`GET /manifest`，逾時 5 秒，結果為 `up`、`down`、`changed`；只有版本或建置不同時更新註冊並為 `up`）。註冊與移除由指令 `kmp_dagster register`、`remove` 呼叫平台後重新載入 Dagster 的定義；誰執行這個指令未定。

### 4.2 Agent 邊界代理

> **此部分改由另一個團隊開發，不在本平台範圍（2026-12-09 需求方決定），本節與第 5 頁停止維護。** 以下內容保留原樣，未加入存取層的新操作。

![Agent 邊界代理的元件](diagrams/c4/c4-3-component-agent-proxy.png)

這是 D105 新增的容器。五種邊界各對應一個元件，另有一個元件管理「一次執行」。

| 元件 | 對應的邊界 | 職責 | 工作項目 |
|---|---|---|---|
| 執行管理 | — | 接收請求、建立一次執行、維護該次執行的已讀集合 | E1 |
| ctx 端點 | — | 接 agent 程式碼的 handle 呼叫並分派 | E1 |
| 知識代理 | 進入 | 以 agent 的身分呼叫 access layer；回傳的項目記入已讀集合 | E1 |
| Model 代理 | 送往 model | 經 gateway 呼叫；保留依已讀集合檢查的檢查點 | E1 |
| 記憶代理 | 留存 | 寫入時記錄來源；讀取時向 access layer 核對來源仍可取用 | E3 |
| 輸出檢查 | 離開 | 通道已宣告、出處在已讀集合內、加註 classification（D177 後不適用） | E1 |

「橫向」邊界（tool 與其他 agent）不在 skeleton 的範圍，圖上沒有畫。

### 4.3 Extract 階段

![Extract 階段的元件](diagrams/c4/c4-3-component-extract.png)

變更 `extract-components` 起陸續實作的設計，依據 D117–D125、D128–D145、D153。原始檔為 `architecture.drawio` 的第 6 頁，2026-12-09 已對照 `plugins/extract_*` 的 manifest 重畫。各 plugin 讀寫的 type 與設定方式見根目錄 `README.md` 的「Extract 的部件」。

- Extract 由十一個 plugin 組成，以 record 的 type 串接，框架據此排出順序；兩個 plugin 互相讀對方輸出的 type 時，由 manifest 的 `before` 決定先後。圖上分四層：
  1. **原生結構**，依副檔名分派（manifest 的 `formats`；其他副檔名的文件對它沒有輸入，因此不執行）：pptx 為頁面轉圖（`render`）→ 解析（`pptx`，也讀頁面影像來對齊表格格線、取樣底色）；pdf 為 PDF 解析（`pdf`，本機轉頁面影像與裁圖，版面經 `ctx.ocr.document` 交給 OCR 服務的 docling）。都不呼叫生成式 model。
  2. **逐張圖片**：OCR（`ctx.ocr.read`）、圖片分類（視覺 model）、貼圖表格（類型為 `table` 的圖片經 `ctx.ocr.table`，TableFormer 加 OpenCV，產出 `origin: ocr` 的 `core/node.table`，不經生成式 model）。
  3. **元素之間的關係**：版面關係（程式）、標記解讀（程式找出標記，視覺 model 看局部影像判定標到什麼，程式核對）、標示的裁決（底色、文字顏色、螢光標示與標記分組，交給只讀文字的 model 判定意義，程式核對圖例）。版面關係也讀貼圖表格產出的表格，所以排在第 2 層之後。
  4. **描述與整頁**：圖片描述（讀已裁決的標示）、整頁解讀（只輸出元素之間的關係）。
- 實際順序（pptx）：頁面轉圖 → 解析 → OCR、圖片分類 → 貼圖表格 → 版面關係 → 標記解讀 → 標示的裁決 → 圖片描述 → 整頁解讀；pdf 以 PDF 解析取代前兩個。圖中層與層之間的箭頭是「這一層的產出被後面的層讀取」；實際上每個 plugin 只讀取符合自己 `input_types` 的 record。
- 框架以（plugin, 處理單位）記錄輸入指紋並提交，所以各 plugin 各自升級與略過。
- 圖上的 plugin 都是內建的，由平台團隊撰寫與審核，在 Pipeline 服務的行程內執行；它們的 model 與 OCR 只經 gateway（`ctx.model.call`、`ctx.ocr.read`／`table`／`document`），這是 `ctx` 介面的行為，不由環境強制，靠平台團隊審核內建 plugin 的程式。Gateway 的快取以 project 為界。服務型 plugin（已確認，D157）的 model 與 OCR 呼叫不經 gateway，沒有平台端的紀錄、計量與快取，`producer.model` 由服務自填（D157）；同一個 plugin 目錄以範本啟動成服務時就是如此。
- 標示「選用」的 plugin 可由 project 的設定關閉；選用的 plugin 失敗時不擋住同階段在它之後的 plugin。
- 各 plugin 的來由：標記解讀與「解析也讀頁面影像」來自 `extract-marks-and-tables`（D140）；貼圖表格來自 `recognize-table-images`（D143），之後圖片描述不再轉表格；標示的裁決來自 `adjudicate-highlights`（D145）；PDF 解析與 `formats` 分派來自 `extract-pdf-docling`（D153）。
- 變更 `densify-atomic-facts`（D139）之後，Densify 有兩個 plugin：頁單元（不呼叫 model）與原子事實（表格由程式逐列拆，其餘一頁呼叫一次 model 並由程式核對引用與數字）。兩者都發佈；`support` 可以帶 `within` 把位置縮小到上游 record 的一部分（表格的一列）。
- 變更 `extract-shared-types`（D128–D138）之後：輸出分為跨格式共用的 `core/node.*` 與階段內部的 `pptx/*`，Densify 只收到前者；程式劃出的與 model 判定的關係是同一個 type（`structure`），以 `origin` 區分；解析以讀者看到的畫面為準；位置只記在 locator，框架為每筆 record 算出 `lineage.locators`。

## 5. 逐條檢查資料流後發現的問題

檢查的方法：對每個儲存問「誰能讀、誰能寫、內容屬於誰」；對每條跨越信任邊界的內容流問「把關者是誰、能不能繞過」。

### 影響 A1 規格或工作項目

需求方已於 2026-12-06 決定全部採用建議的做法，記為 D105–D109，A1 當時更新為 0.4-draft（現為 0.13-draft）。下表第 1、4 項引用的 A1 8.2、8.3 已在 0.11-draft 隨 D173 整節標為「已移除：不在本平台範圍」，原義務改列在 A1 8.4「移交給消費端的義務」；第 1 項引用的 10.2 第 11 項（Plugin 隔離行程）已隨 D176 標為已取代。表中保留當時的原文。

**2026-12-09 的變更對本節的影響。** Agent 劃出範圍後，第 1 項（Agent 邊界代理）、第 2 項中 agent memory 的部分、第 4 項（記憶的來源核對，資料流 14）改由對方團隊決定，保留原文供參考。第 1 項以「A1 對 plugin 已經處理了同樣的問題」為前例，那個處理（Plugin 隔離行程）也已從設計移除：內建 plugin 由平台團隊撰寫與審核、在平台行程內執行，不再以隔離保證它拿不到行程內的憑證。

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
| 6 | **Model 服務在平台之外。** 資料流 4 與 10（10 已屬對方團隊）把知識內容送出平台。須確認 model 服務不保留請求內容；若它有自己的紀錄，那是一個平台管不到、而且混放所有 project 的儲存。服務型 plugin（已確認，D156、D157）另有 S5：服務送往它自選的 model 與 OCR，位置未知，平台連是哪個服務都不知道（threat-model T4） |
| 7 | **Pipeline 服務是權限最大的元件**，持有所有資料管理 project 儲存的寫入憑證。建議每次執行只取用該 project 的憑證，這屬於實作細節，由 B 組決定。提案下它還會對註冊的位址發出帶內容的 HTTP 請求，見第 13 項 |
| 8 | **已經離開平台的內容收不回來。** 撤回與撤銷對已送出的回答（資料流 11）和已送往 model 的內容（資料流 4、10）無效（11、10 已屬對方團隊，但界線不變：經 access layer 交出去的內容收不回來）。這是設計上的界線，須在對使用者的說明中寫明。提案下也包括已送進服務的內容（S3、S5）與服務自行留存的副本（threat-model T5） |
| 9 | **控制資料庫的 audit 含所有 project 的 item_id 與 artifact 名稱。** 它不含知識內容，但能看 audit 的人可以知道未上 catalog 的 artifact 存在。Audit 的讀取權限須另行限制。取用紀錄改寫入 `access_log`（D174，已確認、未實作）後，同樣的限制也適用於它，見第 15 項 |

### 2026-12-09 的決定與提案帶來的新問題

以下來自 2026-12-09 已確認的決定（D156、D157、D162–D166、D174、D175）與提案（D158、D159、D161、D167），都尚未實作；服務型 plugin 的逐項威脅見 [threat-model.md](threat-model.md)，責任分界見 [responsibilities.md](responsibilities.md)。

| # | 事項 |
|---|---|
| 10 | **Access layer 不再只讀 serving store。** D163 的撤回過濾在每次查詢時讀該 project 衍生資料中已撤回的 id（資料流 15；原本另讀來源版本目前的 classification，依 D177 取消）。讀的不是內容，第 5 項「`trace` 不越過發佈邊界」的結論不變；但容器表中 access layer 的憑證要加上這一項。衍生資料與 serving store 的 RDB、graph 同在 PostgreSQL，而 D116 記下同一個資料庫帳號讀得到全部 schema：access layer 若直接沿用這種帳號，就讀得到未審核、未發佈的 record。需要只讀撤回狀態的權限 |
| 11 | **Access layer 要持有三個服務的讀取憑證。** 現在只讀 Milvus；D162 之後還要讀每個版本的 PostgreSQL schema 與 MinIO 前綴（D178 後為每個部件版本各一個）。各版本的位置都以 project 的 key 開頭（D73），但權限是否也依 project 分開，與第 10 項同樣取決於 D116 待定的帳號設計 |
| 12 | **控制資料庫不只由 control plane 寫入。** 已實作的 `pipeline.set_profile` 寫 `control.profiles`、`artifact.publish` 寫 `control.artifacts` 與 `artifact_versions`、`access.query`／`trace` 寫 `control.audit`、gateway 寫 `control.gateway_log`；提案的 `register_service` 寫 `control.services`。舊版容器表寫「誰可寫：Control plane」，與程式不符，已更正（容器表與儲存表）。是否改由 control plane 提供寫入介面，未定；見下方「已知落差」 |
| 13 | **Pipeline 服務對註冊的位址發出帶內容的請求。** 它是權限最大的元件（第 7 項），註冊的 url 由註冊者填寫。提案已納入：不跟隨轉址、拒絕與平台自己的端點相同的主機與埠（threat-model T15）；平台網段內的其他服務不在拒絕清單上，取決於網路拓撲（threat-model 第 5 節第 1 項） |
| 14 | **服務註冊表與 Dagster 不帶知識內容，但記下哪些 project 啟用了哪個服務。** 註冊表的 `project`、`url` 與各 project 的設定（原有的 `max_classification` 依 D177 取消），能看出某個 project 的內容送往哪裡；讀取權限與第 9 項的 audit 同樣須另行限制 |
| 15 | **取用紀錄記下查詢內容。** 需求方決定記查詢內容本身與回傳項目的 id（資料流 16），查詢文字可能帶有敏感資訊，而且一個紀錄同時含所有調取 project、指向所有資料管理 project 的取用。回傳內容若也記錄，它就成為一份混放所有 project 內容、且不受撤回影響的副本（撤回不會傳到紀錄）。2026-12-09 更新：不記回傳內容、全平台一個 `access_log` schema 已由需求方確認（D175 第（2）（5）項）；誰可讀、保留期限，以及查詢條件值是否算 D73 的混放仍待決 |

### 2026-12-10 成品改為部件的組合（D178）帶來的新問題

方向與四點已確認、尚未實作；以下引用的 Q 編號見 [../artifact/composite-artifact-impact.md](../artifact/composite-artifact-impact.md) 第 5 節，都待確認。

| # | 事項 |
|---|---|
| 16 | **部件間引用可能透露已撤回項目的存在。** 一筆看得到的項目帶著指向另一個部件的 `refs`；目標被撤回後若照原樣回傳，取用方從鍵（例如 `tool:T-01`）就知道它曾經存在。草案（Q9）：取用時把目標全部看不到的引用從回傳拿掉，與 graph 的邊相同（D168）。見 [threat-model.md](threat-model.md) T25、T26 |
| 17 | **一次發佈要建的位置隨部件數增加。** 每個部件一個位置（Q17），寫到一半當掉留下的孤兒位置更多；第 5 節「已知落差」之外的「寫入中登記」（`artifact-management.md` 4.6）更必要。引用檢查放在寫入之前、只看紀錄，不合格時不建任何位置 |
| 18 | **Grant 只到成品。** 要給不同對象不同範圍只能拆成不同成品（已確認）；同一批紀錄能否被兩份成品的部件各自選到待確認（Q7）。原本「grant 可以只給一種格式」的做法不再存在 |
| 19 | **用詞撞名。** 「部件」已用於 Extract 拆開的子步驟（D118、第 4.3 節與 C4 第 6 頁的「選用部件」）；成品的組成部分在文件中寫「成品部件」，程式與契約用 `part`（Q19，建議 (a)，待確認） |

### 已知落差（現行程式與設計原則不一致之處）

圖照現行程式畫；下列是程式與設計原則（容器表、A1、design-notes 的決定）不一致的地方，列出不修，待決定要改程式還是改原則。

| # | 落差 | 現況（程式） | 原則 |
|---|---|---|---|
| G1 | 儲存介面不是唯一接觸儲存的元件 | `artifact.publish` 直接建立與寫入 Milvus collection、直接寫 `control.artifacts`／`artifact_versions`；`profile.py` 直接寫 `control.profiles` | 4.1 原寫「容器內唯一接觸儲存的元件」 |
| G2 | 控制資料庫由多個容器直接寫入 | Pipeline 服務（`profiles`、`artifacts`、`artifact_versions`）、access layer（`audit`）、gateway（`gateway_log`）各自直接寫；只用同一個資料庫帳號 | 舊版容器表「誰可寫：Control plane」（第 5 節第 12 項） |
| G3 | Gateway 不分 project 記錄送出的內容 | 只在全平台一張 `control.gateway_log` 記 project、model、是否命中快取；不記內容 | D107：送出的內容依資料管理 project 分開記錄（排在 M2） |
| G4 | Gateway 寫進資料管理 project 的儲存 | gateway 經 `storage.cache_put` 寫該 project 的 `call_cache` | 容器表把 gateway 的憑證限於 model 連線；D125 的快取以 project 為界，界線成立，但寫入者不只 Pipeline 服務 |
| G5 | Access layer 仍寫 audit | `access.query`／`trace` 寫 `control.audit` | D174：改寫取用紀錄 `access_log`（已確認、未實作） |
| G6 | 撤回、審核疊加層、grant 的申請與撤銷未實作 | 沒有 tombstone 傳播、沒有 reviewed view；grant 由資料管理者直接核准，沒有申請、到期與撤銷 | A1 1.6、第 4 節、7.3 第 4 點 |
| G7 | 發佈不讀 reviewed view，審核固定為自動通過 | `artifact.publish` 讀 Compose 的現行輸出；envelope 的 `review` 固定為自動通過 | A1 第 4、6 節：發佈讀 reviewed view，不含 `flagged`、`tombstoned` |
| G8 | 發佈沒有快照 | 發佈當下讀現行輸出，同時進行的執行可能混入 | D165：同一快照發佈（已確認；變更 `define-artifact-formats` 未實作） |
| G9 | 一份成品只有一個檢索索引 | 只寫 Milvus 檢索索引；一個版本一個 collection | D162、D178：成品是四種型別部件的組合、部件間引用在發佈時檢查（已確認、未實作） |
| G10 | Access layer 讀不到撤回狀態 | 查詢不排除已撤回的來源 | D163：撤回立即及於所有版本（第 5 節第 10 項） |
| G11 | 仍要求並計算機密等級 | `pipeline.upload` 要求 classification 必填且須在固定的等級清單內；`_execute` 取輸入最高者寫進 `acl`；`artifact.publish` 把它放進 envelope；`agent_runtime` 加註等級 | D177：平台不處理機密等級；欄位整個移除或保留為平台不解讀的標籤待確認（D177 待確認點 (a)） |

## 6. 圖的索引（六種圖）

需求方要求的六種圖各在哪裡。頁碼為 draw.io 檔內的頁序（從 1 起算）；PNG 皆以 draw.io 桌面版 CLI 2× 匯出。所有圖的狀態表示法相同（見開頭「狀態的表示法」）：實線＝已實作；綠色虛線＝已確認、尚未實作；紫色虛線＝提案、待需求方確認。行為圖由 `gen_behavior/` 的 Python 腳本產生：修改圖時改腳本，再執行 `python3 gen_behavior/build.py`（寫出 `behavior.drawio` 並匯出全部 PNG 到 `diagrams/behavior/`；可加頁序只匯出指定頁，draw.io CLI 位置以環境變數 `DRAWIO` 指定），不要直接在 draw.io 編輯 `behavior.drawio`。

`architecture.drawio` 沒有產圖腳本：在 draw.io 修改後，於 `docs/architecture/` 下逐頁匯出到 `diagrams/c4/`（每頁寫一行；不要用 `for pair in "0 c4-1-context" …; do set -- $pair` 這類迴圈拆變數，zsh 不會對未加引號的變數分詞，`$2` 會是空的而寫出檔名只有 `.png` 的檔案）：

```sh
D=${DRAWIO:-/Applications/draw.io.app/Contents/MacOS/draw.io}
$D -x -f png -s 2 -b 20 -p 0 -o diagrams/c4/c4-1-context.png architecture.drawio
$D -x -f png -s 2 -b 20 -p 1 -o diagrams/c4/c4-2-container.png architecture.drawio
$D -x -f png -s 2 -b 20 -p 2 -o diagrams/c4/dfd-trust-boundaries.png architecture.drawio
$D -x -f png -s 2 -b 20 -p 3 -o diagrams/c4/c4-3-component-pipeline.png architecture.drawio
$D -x -f png -s 2 -b 20 -p 5 -o diagrams/c4/c4-3-component-extract.png architecture.drawio
# 第 5 頁（-p 4，Agent 邊界代理）已停止維護，不再匯出
```

| 種類 | 原始檔與頁 | PNG |
|---|---|---|
| System Architecture | `architecture.drawio` 第 1、2 頁（C4 系統情境、容器），第 4、6 頁（元件：Pipeline 服務、Extract）；第 5 頁（Agent 邊界代理）已停止維護 | `diagrams/c4/c4-1-context.png`、`diagrams/c4/c4-2-container.png`、`diagrams/c4/c4-3-component-pipeline.png`、`diagrams/c4/c4-3-component-extract.png` |
| DFD | `architecture.drawio` 第 3 頁（資料流與信任邊界） | `diagrams/c4/dfd-trust-boundaries.png` |
| ER-diagram | `../data-model/er-diagram.drawio`（4 頁）；依元件拆分的版本 `../data-model/er-by-component.drawio`（15 頁：索引與 14 個元件） | `../data-model/er/er-1-overview.png` 至 `../data-model/er/er-4-artifact-formats.png`；`../data-model/er/er-c-01-index.png` 至 `../data-model/er/er-c-15-extract.png` |
| Swimlane | `behavior.drawio` 第 1–4 頁 | `diagrams/behavior/swimlane-1-upload-to-access.png`（文件從上傳到可被取用）、`diagrams/behavior/swimlane-2-plugin-service.png`（Plugin 服務的接入、健康檢查與執行；服務與 Dagster 已確認，協定為提案）、`diagrams/behavior/swimlane-3-grant.png`（取用授權）、`diagrams/behavior/swimlane-4-withdraw.png`（撤回來源文件，已確認、未實作） |
| Sequence | `behavior.drawio` 第 5–9 頁 | `diagrams/behavior/sequence-1-query.png`（一次查詢）、`diagrams/behavior/sequence-2-run-unit.png`（執行一個處理單位）、`diagrams/behavior/sequence-3-plugin-service-call.png`（呼叫 plugin 服務；協定為提案）、`diagrams/behavior/sequence-4-publish-current.png`（發佈，現行）、`diagrams/behavior/sequence-5-publish-formats.png`（發佈一份成品的全部部件：同一快照、引用檢查、逐部件寫入，已確認、未實作；部件的對應、發佈時驗證、位置命名為提案） |
| State | `behavior.drawio` 第 10–15 頁 | `diagrams/behavior/state-1-processing-unit.png`（處理單位）、`diagrams/behavior/state-2-record.png`（record 的 live 與 state）、`diagrams/behavior/state-3-review.png`（審核狀態）、`diagrams/behavior/state-4-artifact-version.png`（artifact 版本）、`diagrams/behavior/state-5-grant.png`（grant）、`diagrams/behavior/state-6-plugin-service.png`（plugin 服務，提案） |
| 成品管理系統（見下一段） | `artifact-system.drawio` 第 1–6 頁 | `diagrams/artifact/artifact-1-overview.png` 至 `diagrams/artifact/artifact-6-composition.png` |
| 互動式總覽 | `explorer.html`（單一 HTML，離線可開；不是原始檔，內容依本文件與上列圖整理） | 從全圖逐層放大到元件細節，附四條導覽路線，細節處可開啟上列 PNG；也是文件與圖的入口（見下一段）：[explorer.html](explorer.html) |

### 互動式總覽是文件與圖的入口

[explorer.html](explorer.html) 把地圖、Markdown 文件與 drawio 接在一起：每一塊的說明欄依序列出工程圖、原始檔（哪個 drawio 的哪一頁，可開該頁 PNG 或下載 drawio）、相關文件（到章節，在頁內閱讀器開啟）；閱讀器裡的連結可再跳到其他文件、PNG 或 drawio 的頁清單，並列出「這份文件談到地圖上的哪些塊」，點了回到地圖；工具列的「文件與圖」（網址 `#library`）依 [../README.md](../README.md) 的分類列出全部文件與 drawio 的每一頁。網址可直達某份文件的某一節，例如 `explorer.html#doc=docs/artifact/artifact-management.md&h=45-撤回如何生效`。

瀏覽器以 `file://` 開啟時不能讀本機檔，所以文件內容與 drawio 頁名由 `gen_explorer_docs.py` 預先寫進 `explorer-docs.js`。**文件或 drawio 改動後要重跑**：

```sh
python3 docs/architecture/gen_explorer_docs.py
```

各塊對應哪些文件章節寫在 `explorer.html` 的 `DREF`；章節改名後，章節 id 會跟著變，要一併更新（id 規則與 GitHub 的錨點相同）。drawio 頁與 PNG 的對應：`architecture.drawio` 用腳本裡的對照表，其餘依檔名規則（`swimlane-N`、`sequence-N`、`state-N`、`artifact-N`、`er-N`、`er-c-NN`）。

### 成品管理系統

成品（artifact）的交付、存放、取用這一套的圖，設計說明見 [../artifact/artifact-management.md](../artifact/artifact-management.md)；2026-12-10 起成品是成品部件的組合（D178），修訂草案與待確認點見 [../artifact/composite-artifact-impact.md](../artifact/composite-artifact-impact.md)。原始檔 `artifact-system.drawio` 由 `gen_behavior/artifact_system.py` 產生（`python3 gen_behavior/artifact_system.py [頁索引…]`，寫出 drawio 並匯出 PNG 到 `diagrams/artifact/`），不要直接在 draw.io 編輯。是否合稱一個子系統（暫名「成品管理系統」）待需求方確認，所以圖上的系統外框是紫色虛線；內部元件仍照現況標示。

| 頁 | PNG | 內容 |
|---|---|---|
| 1 | [artifact-1-overview.png](diagrams/artifact/artifact-1-overview.png) | 系統架構總覽：資料負責人的加工流程（內建 plugin、自架 plugin 服務、提交到工作區）→ 交付介面 → 三個儲存 ← 取用介面 ← 取用方；依賴的控制資料庫與模型閘道；取用紀錄；儲存帳號的界線 |
| 2 | [artifact-2-components.png](diagrams/artifact/artifact-2-components.png) | 元件：交付端（宣告與部件清單、前置檢查、快照、對到部件與補必備欄位、跨筆檢查、引用檢查、依部件型別的寫入器、版本登記、清除、抹除、寫入中登記）、取用端（身分與許可、解析版本、驗證請求與指定部件、排除已撤回、依部件型別的查法與 `follow`（提案）、上限、取用紀錄、目錄與描述、追溯、合成項目）、兩端共用的規則（含部件間引用的鍵）；每個元件附程式位置或出處 |
| 3 | [artifact-3-dataflow.png](diagrams/artifact/artifact-3-dataflow.png) | 資料流與信任邊界（資料負責人的環境、平台、取用方、Model 服務），跨界流的檢查點表；編號沿用第 3 節，新增的以 M 開頭 |
| 4 | [artifact-4-interfaces.png](diagrams/artifact/artifact-4-interfaces.png) | 交付介面與取用介面的操作一覽：誰呼叫、輸入、輸出、現況 |
| 5 | [artifact-5-publish-failure.png](diagrams/artifact/artifact-5-publish-failure.png) | 發佈在哪一步失敗、留下什麼（含部件間引用檢查一步、逐部件寫入）；跨部件、跨三個儲存不是原子操作的缺口與建議的補法（待決） |
| 6 | [artifact-6-composition.png](diagrams/artifact/artifact-6-composition.png) | 一份成品的組成（GraphRAG 例子，內容虛構）：四個部件、各自的型別與 composer、存在哪個儲存的哪個位置、彼此的引用、grant 以整份成品為單位、一個典型的取用順序 |

相關的既有圖（不重畫）：

- 發佈：[sequence-4-publish-current.png](diagrams/behavior/sequence-4-publish-current.png)（現行）、[sequence-5-publish-formats.png](diagrams/behavior/sequence-5-publish-formats.png)（發佈一份成品的全部部件）、[state-4-artifact-version.png](diagrams/behavior/state-4-artifact-version.png)（版本的狀態）
- 取用：[sequence-1-query.png](diagrams/behavior/sequence-1-query.png)（一次查詢與把關順序）、[state-5-grant.png](diagrams/behavior/state-5-grant.png)（grant）、[swimlane-3-grant.png](diagrams/behavior/swimlane-3-grant.png)（取用授權）
- 撤回：[swimlane-4-withdraw.png](diagrams/behavior/swimlane-4-withdraw.png)
- 從上傳到取用：[swimlane-1-upload-to-access.png](diagrams/behavior/swimlane-1-upload-to-access.png)
- 容器與資料流的全平台版本：[c4-2-container.png](diagrams/c4/c4-2-container.png)、[dfd-trust-boundaries.png](diagrams/c4/dfd-trust-boundaries.png)、[c4-3-component-pipeline.png](diagrams/c4/c4-3-component-pipeline.png)（「發佈」元件）
- ER：[../data-model/er/er-3-control-plane.png](../data-model/er/er-3-control-plane.png)（artifacts、artifact_versions、grants）、[../data-model/er/er-4-artifact-formats.png](../data-model/er/er-4-artifact-formats.png)（四種格式的容器）、[../data-model/er/er-c-04-access-layer.png](../data-model/er/er-c-04-access-layer.png)、[../data-model/er/er-c-05-access-log.png](../data-model/er/er-c-05-access-log.png)、[../data-model/er/er-c-10-publish.png](../data-model/er/er-c-10-publish.png)

與既有圖的出入：[swimlane-4-withdraw.png](diagrams/behavior/swimlane-4-withdraw.png) 照 A1 1.6 畫成「沿 `lineage.inputs` 把後代標為 tombstoned」，而發佈端已改為依出處（`lineage_ids`）排除，pipeline 內部要不要也改為依出處尚未決定（[../artifact/artifact-management.md](../artifact/artifact-management.md) 7.6）；[sequence-5-publish-formats.png](diagrams/behavior/sequence-5-publish-formats.png) 畫的是成功與「快照變了」兩種路徑，沒有畫寫到一半當掉的缺口，第 5 頁補上。
