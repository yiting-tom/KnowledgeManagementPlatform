# 資料模型

| | |
|---|---|
| 狀態 | 初稿（2026-12-09），整理已實作的程式，不新增規則 |
| 依據 | `packages/kmp-sdk/src/kmp/`（`contract.py`、`types.py`、`plugin.py`）、`packages/kmp-platform/src/kmp_platform/`（`control.py`、`storage.py`、`pipeline.py`、`gateway.py`、`artifact.py`、`formats.py`、`services.py`、`access.py`、`mcp_server.py`、`profile.py`、`agent_runtime.py`）、`plugins/*/manifest.yaml`、`spec/A1-contract-and-interfaces.md` 0.13-draft、`design-notes.html`（決策編號 Dn） |
| 範圍 | 系統裡存了哪些東西、長什麼樣、彼此怎麼關聯。只描述已實作的；提案中的集中在第 12 節 |

## 1. 存放位置

| 儲存 | 名稱 | 內容 | 分隔單位 | 出處 |
|---|---|---|---|---|
| PostgreSQL schema | `control` | 使用者、兩種 project、成員、grant、audit、gateway 紀錄、project 設定、artifact 與版本、部件版本、服務註冊表。不含知識內容 | 全平台一個 | `control.py` 的 `DDL` |
| PostgreSQL schema | `dp_<key>` | 該 project 的 record、執行紀錄、gateway 的呼叫快取 | 每個資料管理 project 一個 | `storage.create_project` |
| MinIO bucket | `dp-<key>` | 來源副本與 asset 的位元組 | 每個資料管理 project 一個 | `storage.create_project` |
| Milvus collection | `dp_<key>_<雜湊前 10 碼>` | 一個 artifact version 的 chunk、索引、envelope。lineage 存在同名的 PostgreSQL schema（D194） | `<project>/chunks` 每個版本一個 | `artifact.publish` |
| 四種型別的部件位置 | 檢索索引：Milvus collection `dp_<key>_<h>`，lineage 在同名的 PostgreSQL schema（D194）；表格、關係圖：PostgreSQL schema `dp_<key>_<h>`；檔案目錄：MinIO 前綴 `dp-<key>/artifacts/<h>/` | 一個部件的資料與必備欄位（第 10 節） | 每個不同的步驟一個；`<h>` 為步驟的鍵 `step_key` 的前 10 碼。內容與 model 沒變的部件，跨加工版本共用同一個位置（D235）。2026-12-25 之前的位置用 `sha1(<成品名>@<版本>/<部件名>)` | `artifact.build`、`formats.write` |
| 內容快照 | MinIO 物件 `dp-<key>/snapshots/<sha1(<成品名>@<內容版本>)>.jsonl` | 一個內容版本的全部項目，一行一筆，另加部件名 `part`（D235） | 由部件組成的成品，每個內容版本一份 | `artifact.publish_parts` |

`<key>` 是資料管理 project 名稱的 `sha1` 前 12 碼，只含十六進位字元，所以可以直接組進 schema、bucket、collection 的名稱（`control.create_data_project`）。這對應 A1 1.4 第 1 點「不同 project 的 record 不得共存於同一個儲存位置」與 D73、D106。

連線位址來自環境變數，預設值對應 `deploy/compose.yaml`（`config.py`）。

## 2. Record

Pipeline 每一層的每一筆輸出都是一筆 record，結構相同（A1 第 1 節，D21、D24）。型別宣告在 `kmp.contract.Record`。框架只解讀下列欄位，不解讀 `payload`。

| 欄位 | 內容 | 誰填 | 出處 |
|---|---|---|---|
| `id` | 見 2.1 | 框架 | A1 1.1；`pipeline._execute` |
| `type` | `<namespace>/<name>@<major>`，例如 `core/node.text@0` | Plugin（`Draft.type`） | A1 第 2 節 |
| `payload` | 依 type 的內容，見第 3 節 | Plugin（`Draft.payload`） | A1 第 2 節；`kmp.types` |
| `lineage.support` | 本筆內容的依據：`[{id, rev, locator?, within?}]` | Plugin（`Draft.support`），框架移除不在輸入中的引用 | A1 1.3、3.1 |
| `lineage.inputs_fp` | 實際輸入集合的雜湊：這次交給 plugin 的全部輸入的 id 清單（依交給 plugin 的順序）算出 `sha256`。清單本身存在 project 的 `input_sets` 表，同一次執行的輸出共用一列（第 4 節）。讀取用 `storage.input_ids` | 框架 | A1 第 1 節，D38、D87、D195 |
| `lineage.inputs` | D195 之前的紀錄直接帶整份 id 清單。這種紀錄不遷移，`storage.input_ids` 照樣讀得到。來源版本的這一欄是空清單 | 框架 | D195 |
| `lineage.locators` | 沿 support 走到來源版本所得的位置，各帶 `source`（來源版本 id） | 框架 | A1 1.3，D135；`pipeline._locators` |
| `acl.project` | 所屬資料管理 project 的名稱，終身不變 | 框架 | A1 1.4，D20 |
| `acl.classification` | 原為機密等級；D177（2026-12-09：平台不再處理機密等級，存取只靠 grant）之後暫定為 pipeline 提供者自填的標籤，平台不解讀（待確認）。程式現況見第 8 節 | 框架（來源版本由上傳者標註） | A1 1.4 |
| `version.rev` | 從 1 起算 | 框架 | A1 1.5 |
| `version.at` | 寫入該 rev 的時間（ISO 8601，到秒） | 框架 | A1 1.5 |
| `version.producer` | `{plugin, plugin_version, cfg, model?}` | 框架；`model` 為 gateway 回報的名稱 | A1 1.5，D69、D122 |
| `version.fingerprint` | 見 2.2 | 框架 | A1 1.2 |
| `state` | `active` | 框架 | A1 1.6 |

Plugin 只回傳 `Draft`（`type`、`payload`、`support`），其餘欄位都由框架填寫（`kmp.plugin.Draft`、A1 5.3）。

### 2.1 id

- **來源版本**：`v_<12 碼十六進位>`，上傳時隨機產生，與檔案內容無關（`pipeline.upload`；A1 1.1 第 6 點）。
- **其他 record**：`<處理單位>/<層代號>-<雜湊前 32 碼>`。D274 之前的紀錄是前 8 碼，內容相同時沿用。層代號依階段：`n` extract、`u` densify、`r` cluster、`k` synthesize、`a` compose（`pipeline.LAYER`）。雜湊為 `sha256(type ‖ canonical(payload) ‖ 排序後的 support id)`。同一個處理單位內有內容完全相同的紀錄時加序號 `.2`、`.3`。內容不同而 32 碼相同時，整個單位失敗，記 `record_id_collision`（`pipeline._execute`；A1 1.1 第 3、4 點）。
- **處理單位**：`unit_of_work: document` 時是來源版本的 id；`project` 時是 `p_<key>`（`pipeline.plan`）。例如 `v_3ebc02f6a41e/n-1a2b3c4d`。

`canonical` 是 `json.dumps(sort_keys=True, ensure_ascii=False, separators=(",", ":"))`，程式註明它只近似 RFC 8785（`pipeline.canonical`）。

### 2.2 指紋

- 來源版本：`sha256:<檔案的 sha256>`（`pipeline.upload`）。
- 其他 record：`sha256:` 加上 `sha256(canonical(payload) ‖ 排序後的上游指紋 ‖ type)`，上游只算 support 所指、且不是 `core/source` 的 record（`pipeline.fingerprint`；A1 1.2）。
- payload 不得含位置（`page`、`bbox`、`region`、`shape_id`、`locator`），由 `kmp.types` 的 schema 擋下，所以插入一頁不改變後面內容的指紋（`kmp.types.POSITION_KEYS`；D135）。

### 2.3 lineage 與位置

`support` 指向來源版本時必帶 `locator`；指向上游 record 時可帶 `within`，把位置縮小到上游的一部分（例如表格的一列，D139）。

| locator 欄位 | 內容 |
|---|---|
| `page` | 必填。容器的序號，從 1 起算 |
| `kind` | `page`、`slide`、`sheet`、`document`；未填視為 `page`。pptx 寫 `slide`，PDF 寫 `page` |
| `region` | `[x0, y0, x1, y1]`，正規化到 0–1 |
| `range` | 儲存格範圍，例如 `B2:D9` |
| `order` | 容器內的閱讀順序 |
| `anchor` | 格式原生的定位，框架不解讀。pptx 為圖形路徑（`shape:17`、`group:3/…`、`master/…`、`layout/…`、`notes`、`background`）；PDF 為 docling 的 `ref` |
| `grid` | 表格的格線 `{xs, ys}`（D140） |
| `line` | 線條的起點與終點（D140） |

（`kmp.contract.Locator`；A1 1.3）

`lineage.locators` 由框架在提交時計算：直接指向來源的 support 取它的 locator，其餘取上游 record 已算好的 `locators`；同一來源、同一容器有多個不同區域時只留到容器；帶 `within` 時以它的值取代並去掉 `grid`（`pipeline._locators`）。`lineage.locators` 與 `inputs_fp`（舊紀錄為 `inputs`）不計入 id 與指紋。

### 2.4 rev 與重跑

同一個 id 再次產生時：`lineage`、`acl`、`producer` 都相同就原樣保留舊的那一筆；任一不同就寫入新的 rev，`payload` 不變（`pipeline._execute`；A1 1.5 第 2 點）。舊 rev 留在表中。輸入集合改變時 `inputs_fp` 改變，所以寫入新的 rev。

舊紀錄的 `lineage` 帶整份 `inputs` 清單（D195 之前）。比較時框架先把它換成雜湊。輸入集合沒變時，舊紀錄原樣保留，不改寫成新的形狀。輸入集合變了時，寫入新的 rev，新的 rev 只帶 `inputs_fp`。所以重跑一個舊 project 時，只有輸入集合變了的紀錄產生新的 rev，與 D195 之前相同（D195）。

## 3. Payload 的類型

### 3.1 各類型的產生者與讀取者

「讀取者」依各 plugin manifest 的 `input_types`。Plugin 讀不到自己的輸出（`pipeline._inputs`）。

| type | 階段 | 產生者 | 讀取者 | Schema |
|---|---|---|---|---|
| `core/source@1` | acquire | 平台的上傳（`producer.plugin` 記為 `core.acquire.upload`） | `core.extract.render`、`core.extract.pptx`（只收 pptx）、`core.extract.pdf`（只收 pdf） | 無 |
| `core/node.page_image@0` | extract | `render`（pptx）、`pdf`、`image` | `pptx`（只用來看表格的格線與底色，列為 dropped）、`ocr`、`marks`、`page` | `kmp.types` |
| `core/node.container@0` | extract | `pptx`、`pdf`、`image`、`text`、`sheet` | 沒有 plugin 宣告要讀；合格檢查用它確認每個容器都有一筆 | `kmp.types` |
| `core/node.text@0` | extract | `pptx`、`pdf`、`text`、`sheet`、`image`（SVG 內的文字） | `blocks`、`figure`、`highlight`、`marks`、`page`、`densify.basic`、`densify.facts` | `kmp.types` |
| `core/node.table@0` | extract | `pptx`（原生表格與嵌入的活頁簿）、`pdf`、`text`（md 的表格）、`sheet`（帶 `layout`）、`table_image`（`origin: ocr`） | `blocks`、`highlight`、`marks`、`page`、`densify.basic`、`densify.facts` | `kmp.types` |
| `core/node.chart@0` | extract | `pptx`、`sheet` | `blocks`、`marks`、`page`、`densify.basic`、`densify.facts` | `kmp.types` |
| `core/node.picture@0` | extract | `pptx`、`pdf`、`image`（`standalone: true`）、`text`（md 內 `data:` 的圖片）、`sheet` | `blocks`、`ocr`、`figure_type`、`figure`、`table_image`、`marks`、`page` | `kmp.types` |
| `core/node.ocr@0` | extract | `ocr` | `figure`、`table_image`、`page`、`densify.basic`、`densify.facts` | `kmp.types` |
| `core/node.figure_type@0` | extract | `figure_type` | `figure`、`table_image` | `kmp.types` |
| `core/node.figure@0` | extract | `figure`；`page`（`figure_type: page`，頁面上沒有元素對應的內容） | `page`、`densify.basic`、`densify.facts` | `kmp.types` |
| `core/node.structure@0` | extract | `blocks`（`origin: program`：flow、cell、group、contain）、`marks`（`kind: mark`）、`highlight`（`kind: emphasis` 帶意義）、`page`（`origin: model`） | `figure`、`highlight`、`page`、`densify.basic`、`densify.facts` | `kmp.types` |
| `pptx/connector@0` | extract（階段內部） | `pptx` | `blocks`、`marks`、`page` | 無 |
| `pptx/shape@0` | extract（階段內部） | `pptx` | `blocks`、`marks`、`page` | 無 |
| `core/unit.page@0` | densify | `core.densify.basic` | `core.compose.chunks` | 無 |
| `core/unit.fact@0` | densify | `core.densify.facts`（選用） | `core.compose.chunks` | `kmp.types` |
| `core/chunk@0` | compose | `core.compose.chunks` | 平台的發佈（`artifact.publish`） | 無 |

表中 Extract plugin 省略前綴 `core.extract.`。Cluster 有 `core.cluster.topics`（產生 `core/relation@1`），Synthesize 有 `core.synthesize.topics`（產生 `core/knowledge.insight@0`），兩者都是選用的。它們的輸出疊在單元之上：`_inputs` 讀到這兩個階段之後繼續往前，所以下游同時讀得到群、知識與單元（D198）。`core.compose.chunks` 只讀單元（D202），群與知識由 `core.compose.knowledge` 讀。契約見 `docs/interfaces/default-pipeline.md`。

階段內部 type（manifest 的 `internal_types`）不交給其他階段；其他階段的 plugin 宣告要讀時安裝即被拒絕（`pipeline._check_internal`、`_inputs`；D130）。

### 3.2 共用欄位

`kmp.types` 的每個 schema（`core/node.*`、`core/unit.fact`）都要求或允許：

| 欄位 | 值 | 意義 |
|---|---|---|
| `origin` | `native`、`ocr`、`model`、`program` | 內容的來源。框架核對：`native` 的 support 必須都指向來源版本；`ocr`、`model` 必須在這次執行中經 gateway 呼叫過 model 或引擎，否則 error `origin_mismatch`（`pipeline._execute`；D133） |
| `visibility` | `visible`、`retained` | `retained` 時必填 `retained_as` |
| `retained_as` | `hidden_container`、`notes`、`comment`、`revision`、`hidden_range` | 作者保留、但不在畫面上的內容（D129）。目前 `pptx` 會產生 `hidden_container`（隱藏的投影片）與 `notes`（備忘稿），下游 plugin 沿用上游的值 |
| `template` | `master`、`layout`、`placeholder` | 每頁重複的範本內容；一份文件一筆，support 列出每一頁（D154） |

`pptx/connector`、`pptx/shape` 不帶 `origin`。

### 3.3 各類型的欄位

`kmp.types.SCHEMAS` 是 `core/node.*` 與 `core/unit.fact` 的權威定義，這裡只列重點；沒有 schema 的類型依產生它的程式。

| type | 欄位 |
|---|---|
| `core/source@1` | `blob`（`sources/<id>`）、`filename`、`sha256`、`owner`、`supersedes`（這一版取代的來源版本 id 或 null）。舊版停用的時機見 D250。還原已移除的來源時，`supersedes` 指到被還原的那一版（D254） |
| `core/node.text` | `text`、`role`（`title`、`heading`、`body`、`list_item`、`caption`、`footnote`、`header`、`footer`、`note`、`comment`）、`level`、`spans`（`start`、`end`、`marks`、`color`、`highlight`、`link`） |
| `core/node.table` | `rows`、`cols`、`header_rows`、`cells`（`row`、`col`、`rowspan`、`colspan`、`text`、`header`、`fill`、`spans`、`formula`）、`text` |
| `core/node.picture` | `asset`、`media_type`、`alt`、`name`、`cell`（圖片疊在或填在哪一格） |
| `core/node.chart` | `text`、`kind`、`title`、`axes`、`series` |
| `core/node.container` | `kind`、`title`、`name`、`width`、`height` |
| `core/node.page_image` | `asset`、`media_type`、`width`、`height` |
| `core/node.ocr` | `target`（被辨識的 record id）、`target_type`、`lines`（`text`、`bbox`、`confidence`）、`text` |
| `core/node.figure_type` | `target`、`figure_type`（類型清單在 `extract_figure_type/defaults.yaml`） |
| `core/node.figure` | `target`、`text`、`figure_type`、`unsupported`（描述裡在該圖 OCR 中找不到依據的數值，D150） |
| `core/node.structure` | `kind`（`flow`、`group`、`contain`、`cell`、`caption_of`、`emphasis`、`order`、`section`、`mark`）、`members`（record id）、`edges`、`cells`、`note`、`container`；`mark` 另有 `mark`、`target_text`、`cell`、`checked`、`unchecked`（D140）；`emphasis` 可有 `meaning`、`signal`、`basis`（`legend`、`context`）、`evidence`，帶 `meaning` 時 `basis` 必填、`basis: legend` 時 `evidence` 必填（D145） |
| `pptx/connector@0` | `from`、`to`（兩端圖形的 anchor）、`directed`、`from_text`、`to_text`；線條兩端記在 locator 的 `line` |
| `pptx/shape@0` | `name`、`geometry`、`covers`（是否為遮蓋用的不透明矩形） |
| `core/unit.page@0` | `text`（一頁的可讀文字） |
| `core/unit.fact@0` | `text`、`topic`、`origin`（`model` 或 `program`）（D139） |
| `core/chunk@0` | `text`、`unit`（`page` 或 `fact`，D142） |

位置一律不在 payload，只在 locator（A1 1.2 第 2 點）。

## 4. 資料管理 project 的儲存（`dp_<key>`）

| 表 | 欄位 | 用途 |
|---|---|---|
| `records` | `seq`（遞增序號）、`id`、`rev`、`stage`、`plugin`、`unit`、`live`、`doc`（整筆 record 的 JSON）；主鍵 `(id, rev)` | 所有階段的 record，包含舊 rev。`live` 表示「現行輸出」：提交時先把該（plugin, 處理單位）的全部列設為非現行，再把這次的輸出設為現行。讀取依 `seq`，也就是提交的順序 |
| `runs` | `plugin`、`unit`、`stage`、`input_fp`、`status`（`ok`、`failed`）、`checks`（JSON 陣列）、`at`；主鍵 `(plugin, unit)` | 每個（plugin, 處理單位）最近一次執行的輸入指紋、狀態與檢查結果 |
| `call_cache` | `key`、`response`、`at` | Gateway 的呼叫結果，見 6.3 |
| `input_sets` | `fp`（主鍵，等於紀錄的 `lineage.inputs_fp`）、`ids`（輸入 id 的 JSON 陣列） | 實際輸入集合（D87）。一次執行寫一列，與該次的紀錄在同一個交易內提交。同一份清單已存在時不重寫（D195） |

（`storage.create_project`、`storage.commit`。既有的 project 沒有 `input_sets` 時，`control.init` 補建：`storage.UPGRADE`）

一個（plugin, 處理單位）的輸出、執行狀態與檢查結果在同一個交易內提交（`storage.commit`；A1 5.4 第 3 點）。被 project 設定關閉的選用 plugin，既有輸出全部設為非現行，執行紀錄刪除（`storage.retire`）。

## 5. Blob 與 asset

| 種類 | 名稱 | 寫入者 | 讀取方式 |
|---|---|---|---|
| 來源副本 | `sources/<來源版本 id>`，逐位元保存，媒體類型記為 `application/octet-stream` | `pipeline.upload` | Plugin 以 `ctx.blob.read(<來源版本 id>)`，只限本次輸入中的來源 |
| Asset | `assets/<內容的 sha256>` | Plugin 以 `ctx.blob.put(bytes, media_type)`，回傳值放進 payload 的 `asset` | Plugin 以 `ctx.blob.read("assets/…")`，任何 asset 都可讀 |

（`pipeline._execute` 的 `read_blob`、`put_blob`）

Asset 依內容命名，所以同一 project 內位元組相同的影像只存一份，多筆 record 可以指向同一個 asset。現有的 asset 是頁面影像（`page_image`）與圖片（`picture`，存的是套用裁切、旋轉、翻轉、遮蓋後的樣子，D128）。

## 6. 處理單位、輸入指紋與狀態

### 6.1 處理單位

由 manifest 的 `unit_of_work` 決定：`document`（一個來源版本）或 `project`（`p_<key>`）。`group` 在型別中有定義，但 `plan` 目前沒有處理它（D114）。Cluster 與 Synthesize 的 plugin 都用 `project`（D197）。Manifest 有 `formats` 時，副檔名不符的文件對該 plugin 視為沒有輸入（`pipeline._inputs`；D153）。

### 6.2 輸入指紋

`sha256(plugin 名稱 ‖ plugin 版本 ‖ 生效設定的雜湊 ‖ 排序後的「id@rev:指紋」)`，對象是這次交給 plugin 的全部輸入（`pipeline._input_fp`；A1 5.4 第 5 點）。存在 `runs.input_fp`，不是 record 的欄位。

### 6.3 呼叫快取

Gateway 對資料管理 project 的呼叫以 `sha256(model 或引擎名稱 ‖ 內容)` 為鍵，存在該 project 的 `call_cache`（`gateway._cached`；D125）：

| 呼叫 | 鍵的內容 |
|---|---|
| `ctx.model.call` | messages 與 options 的 JSON |
| `ctx.ocr.read` | 影像的 sha256、媒體類型 |
| `ctx.ocr.table`、`ctx.ocr.document` | 同上，再加端點路徑（`/table`、`/document`） |
| embedding | 文字 |

`cache=False` 或 `refresh` 時不讀快取，但結果照樣寫回。每個 project 最多 50,000 筆，超過時刪掉最舊的（`storage.CACHE_MAX`）。呼叫方不是資料管理 project（例如 agent 以調取 project 呼叫）時不快取。

### 6.4 待處理、完成、失敗

完成與失敗存在 `runs.status`；待處理不存，每次由 `pipeline.plan()` 依目前的 record 與 `runs` 算出：

| `plan` 的狀態 | 條件 |
|---|---|
| `ok` | 有執行紀錄且輸入指紋相同、狀態為 `ok`；或沒有輸入（上次沒有失敗時） |
| `failed` | 輸入指紋與上次相同，而上次失敗（同樣的輸入不再重跑） |
| `pending` | 輸入或設定變了，可以執行 |
| `wait` | 同階段在前的 plugin 還是 `pending` 或 `wait` |
| `dead` | 同階段在前的非選用 plugin `failed` 或 `dead` |

上游階段有非選用 plugin 不是 `ok` 的處理單位，下游階段的 plugin 不列入計畫（A1 5.4 第 3a 點）。選用的 plugin 失敗不擋同階段在後的 plugin，後者只是讀不到它的輸出（D141）。`pipeline.pending()` 回傳 `pending` 與 `wait` 的項目。

Plugin 丟出例外時，該單位的 `status` 為 `failed`，檢查結果是一筆 error（代碼為例外的類別名稱），上次的輸出維持現行（`pipeline._execute`）。

服務型 plugin 或 OCR 服務連不上時，框架收到 `ServiceUnavailable`。該單位的 `status` 記為 `unavailable`，不提交，同樣的輸入仍待處理。不論連不上幾次，都不改記 `failed`（D253）。LLM 與 embedding 服務也適用（D247）。

- 斷線的 check 是 `ServiceUnavailable`。它另帶 `count`（同一個輸入指紋連續斷線的次數）、`service`（服務名稱）與 `at`（斷線的時間）。
- 服務型 plugin 超過註冊的逾時時，也記為 `unavailable`，check 另帶 `slow: true`（D255）。服務自己使用的 model 或 OCR 斷線時，記法和斷線相同。
- Dagster 的 sensor 用 `count` 與 `at` 決定什麼時候自動再觸發，最多 3 次（`pipeline.retry_at`，D256）。run key 是輸入指紋加上 `runs.at`。
- 之前的規則滿 3 次改記的 `failed`，代碼也是 `ServiceUnavailable`。平台把它當作待處理。
- 補跑成功時，`checks` 多一筆 info `service_recovered`，`at` 是補好的時間。之後重跑時保留它。
- `runs.at` 是這次執行讀輸入的時間。平台比較這兩個時間，找出還沒用補好的內容重做的下游單位。
- 成品的上游還有斷線沒補完的單位時，`publish` 與 `publish_parts` 丟出 `services.OutagePending`，不建立版本（`pipeline.unfinished`）。

第 11 節的 ER 圖仍把 `unavailable` 寫成提案，圖由 `gen_er_diagram.py` 產生，這次沒有改。

## 7. 檢查結果的代碼

檢查結果存在 `runs.checks`，每筆 `{level, code, target, detail?}`，不附在 record 上。級別的意義見 A1 3.5：error 該筆不提交或單位失敗；warning 保留 record；info 只記錄，不改變審核狀態與執行狀態（D137）。M1 沒有審核，envelope 的 `review` 一律為 `auto-passed`（`artifact.publish`），所以 warning 目前不影響發佈。

### 框架發出的（`pipeline._execute`）

| 代碼 | 級別 | target | 意義 |
|---|---|---|---|
| `support_not_in_inputs` | warning | 處理單位 | support 引用了不在本次輸入中的 id，已移除（A1 3.1） |
| `empty_support` | error | 處理單位 | 移除後 support 為空，該筆不提交 |
| `payload_schema` | error | 處理單位 | 共用 type 的 payload 不符 `kmp.types`，該筆不提交 |
| `origin_mismatch` | error | 處理單位 | `origin` 與實際不符，該筆不提交 |
| `input_unaccounted` | warning | 輸入的 id | 輸入既沒有被引用，也不在 dropped 中（A1 3.2；Cluster 除外） |
| 例外的類別名稱 | error | 處理單位 | Plugin 丟出例外，該單位失敗。Plugin 自己的例外也叫 `ServiceUnavailable` 時，記為 `plugin_ServiceUnavailable` |
| `ServiceUnavailable` | error | 處理單位 | 服務斷線或太慢，單位維持待處理（6.4、D253、D255） |
| `service_recovered` | info | 處理單位 | 斷線的單位已補跑成功（D253） |
| `source_removed` | info | 來源的 id | 由人移除的來源（`pipeline.remove`，D254）。記在 plugin `core.acquire.upload` 的那一列 |

### Plugin 發出的

| 代碼 | 級別 | 發出者 | 意義 |
|---|---|---|---|
| `excluded_off_canvas`、`excluded_hidden`、`excluded_occluded` | info | `extract_pptx` | 畫布外、標為隱藏、被完全蓋住的內容不產出；detail 為頁與個數（D128） |
| `unsupported_smartart`、`unsupported_embedded`、`unsupported_graphic`、`unsupported_equation`、`unsupported_animation`、`unsupported_comment`、`unsupported_image` | warning | `extract_pptx` | 讀不到、但必須讓人知道的內容 |
| `partly_occluded` | warning | `extract_pptx` | 文字、表格、圖表或圖片被部分蓋住，或被非矩形的圖形蓋到 |
| `group_rotated` | warning | `extract_pptx` | 群組有旋轉，成員位置照未旋轉處理 |
| `excluded_invisible` | info | `extract_pdf` | 讀者看不到的文字（白色字、被蓋住的字）不產出 |
| `pdf_page_not_parsed` | warning | `extract_pdf` | 一頁解析失敗；該頁仍有 `page_image` 與 `container` |
| `unsupported_comment` | warning | `extract_pdf` | 頁面上有註解 |
| `ocr_low_confidence` | warning | `extract_ocr` | 有文字行的信心值低於設定的門檻 |
| `figure_not_seen` | error | `extract_figure` | 重問後視覺 model 仍回答看不到圖片，該張不產出描述 |
| `ocr_not_covered` | warning | `extract_figure` | 描述漏掉 OCR 讀到的數字或英數詞 |
| `figure_number_unsupported` | warning | `extract_figure` | 描述裡的數值在該圖 OCR 中沒有依據；detail 列出數值（D150） |
| `table_not_read` | warning | `extract_table_image` | 引擎沒有找到表格 |
| `table_ocr_not_covered` | warning | `extract_table_image` | 表格範圍內的 OCR 文字行不在表格裡 |
| `mark_unresolved` | warning | `extract_marks` | 標記的回答重問後仍不通過核對，不產出（D140） |
| `highlight_unresolved` | warning | `extract_highlight` | 標示的裁決重問後仍不通過核對，不產出（D145） |
| `highlight_unknown` | info | `extract_highlight` | Model 判定意義不明 |
| `page_not_read` | info | `extract_page` | 這一頁沒有需要整頁解讀的訊號，未呼叫 model（D152） |
| `layout_bad_ref` | warning | `extract_page` | 重問後整頁解讀的關係仍引用不存在的元素，已丟掉 |
| `table_header_unclear` | warning | `densify_facts` | 判斷不出表頭，整張表保留為一筆 |
| `fact_rejected` | warning | `densify_facts` | 重問後仍未通過核對的事實，不產出。一筆一個，detail 是整句與原因 |
| `fact_content_skipped` | warning | `densify_facts` | 重問後 model 仍略過的正文。target 是元素，detail 帶理由 |
| `fact_content_lost` | warning | `densify_facts` | 重問後仍沒有被引用也沒有略過的正文，程式已用原文補上一筆 `origin: program` 的事實（D265）。target 是元素 |
| `no_fact` | error | `densify_facts` | 一頁有內容，但沒有任何 model 事實通過核對，也沒有表格的事實。頁上唯一的正文已由程式補上原文時不記（D265） |
| `fact_reply_invalid` | error | `densify_facts` | 分成兩半重問後，model 的回覆仍不是合格的 JSON。detail 寫回覆的字數，不寫回覆內容。可能是超過 `max_tokens` |

上表沒有列出下列代碼：

- `extract_text`、`extract_image`、`extract_sheet` 與拒收的代碼。它們見 `openspec/changes/general-pipeline-formats/design.md` 第 4 節。
- 處理報告的代碼。`report.py` 發出 warning `source_unclaimed` 與 info `near_duplicate_of`（D220、D231）。這兩個代碼寫在處理報告裡，不寫在 `runs.checks`。報告另外把 Cluster 對單元回報的 warning 與 error 列在它的來源，依代碼合計筆數（D258）。
- Cluster、Synthesize 與 Compose plugin 的代碼。它們在各 plugin 的 `__init__.py`。

## 8. 機密等級（實作現況；設計已由 D177 改變）

**設計**：D177（2026-12-09：平台不再處理機密等級，存取只靠 grant）。`classification` 暫定保留為 pipeline 提供者自填的標籤，平台不解讀（D177 解讀，待確認；另一選項是整個移除）；取最高、傳遞、依等級限制都已取消。**實作現況**：程式仍計算，待後續移除或改為純標籤。以下照實描述程式現在的行為，不是現行設計。

- **定義**：四級，由高到低 `A`、`B`、`C`、`property`（design-notes 1.1 前提；`kmp.contract.CLASSIFICATION_ORDER`）。
- **來源**：上傳時必填，值須為四者之一；`owner` 也必填（`pipeline.upload`；A1 1.4 第 3 點，D80）。
- **傳遞**：每筆輸出的 `acl.classification` 是這次交給 plugin 的全部輸入中最高的一級，所以同一個（plugin, 處理單位）的輸出等級相同（`pipeline._execute`；A1 1.4 第 2 點）。等級改變時寫入新的 rev。設計上已取消（D177）。
- **發佈**：envelope 的 `classification` 取 chunk 的 `acl.classification`（`artifact.publish`）。
- **Agent 的輸出**：取該次執行已讀集合中最高的一級，沒有讀任何項目時為 `property`（`agent_runtime.ask`）。這是 0.10-draft A1 8.3 的實作；該條已移除（D173），義務改列 A1 8.4 第 1 項，該項在 0.12-draft 又由 D177 取代（不再是義務）；`agent_runtime` 依需求方 2026-12-09 的決定先保留不動。
- **Handling rules**：程式中沒有任何規則依等級限制流向；誰可取用只由 project 與 grant 決定。D101 原本保留的「依等級的處理規則」機制已由 D177 取消。

## 9. Control plane 的表（schema `control`）

表之間沒有外鍵，關聯只在程式中（`control.py` 的 `DDL`）。

| 表 | 欄位 | 用途 |
|---|---|---|
| `users` | `name` | 使用者名稱。目前只由 `create_user` 寫入，成員表不參照它 |
| `data_projects` | `name`、`key`（唯一）、`catalog_listed` | 資料管理 project。`catalog_listed` 為 false 時，沒有 grant 的查詢回 `not_found` 而不是 `no_grant`，不洩漏存在（`access.query`；A1 7.3） |
| `access_projects` | `name` | 調取 project |
| `members` | `access_project`、`principal` | 調取 project 的成員。Principal 可以是人，也可以是部署後的 agent（`agent_<名稱>_<8 碼>`，`agent_runtime.deploy`） |
| `grants` | `access_project`、`artifact` | 調取 project 可以讀哪個 artifact（名稱） |
| `audit` | `seq`、`at`、`principal`、`access_project`、`on_behalf_of`、`operation`（`query`、`trace`）、`status`、`items`（item id 陣列） | Access layer 每次呼叫一筆（`control.audit` 函式定義在 `control.py`，呼叫者只有 `access.query`、`access.trace`）。D174 已確認 access layer 改寫取用紀錄 `access_log.records`、不再寫這裡（未實作，見第 12 節） |
| `gateway_log` | `seq`、`at`、`project`、`model`、`cached` | 每次 gateway 呼叫一筆（含命中快取的）。`project` 可以是資料管理 project 或調取 project。不記送出的內容 |
| `profiles` | `project`、`version`、`overrides`、`base`、`changed`、`by`、`at`；主鍵 `(project, version)` | 資料管理 project 的設定，每次修改一個新版本（D122–D124）。`overrides` 只記改過的項目；`base` 記每個被覆蓋項目當時預設值的雜湊，用來找出「平台之後改了預設」的項目；`changed` 是這次改了哪些路徑 |
| `artifacts` | `name`、`project`、`current`、`released`、`last_version`、`released_build` | Artifact 與它的指標。`current` 是最新發佈的內容版本，第一次發佈成功前為 null。`released` 與 `released_build` 是取用方讀的加工版本，還沒有 release 時為 null（D236）。`last_version` 是版本號的計數器。`<資料管理 project>/chunks` 與由部件組成的成品（`<project>/<名稱>`）都在這裡 |
| `artifact_versions` | `name`、`version`、`collection`、`at`、`embed_model`、`snapshot` | 內容版本，每次發佈一筆。`version` 為 `<發佈日期>.<last_version>`，號碼不重複使用，發佈失敗時跳過；`embed_model` 為建向量索引所用的 model，沒有時只用 BM25。`collection` 與 `embed_model` 只用在 `<project>/chunks`。`snapshot` 是內容快照的物件名稱，`<project>/chunks` 與 2026-12-25 之前的版本為 null，不能再加工 |
| `artifact_part_versions` | `name`、`version`、`part`、`type`、`location`、`composer`、`label`、`embed_model`；主鍵 `(name, version, part)` | 每個內容版本的每個部件一筆宣告：型別、產生它的 Compose plugin 名稱、標籤（`artifact.publish_parts`）。`location` 與 `embed_model` 只有 2026-12-25 之前的版本有值，現在記在 `artifact_build_parts`。不記 composer 的版本與設定。宣告表 `artifact_parts` 沒有實作（第 12 節） |
| `artifact_builds` | `name`、`version`、`build`、`at`、`completed_at`、`notes`；主鍵 `(name, version, build)` | 加工版本，每次 `artifact.build` 做出新的一筆（D235）。`build` 在每個內容版本內從 1 起算，不重複使用。`completed_at` 為 null 表示沒有完成，讀不到也不能 release。`notes` 是文字的清單：沒有轉換的資料與原因、空的圖部件的警告（D277）。2026-12-25 之前的版本在加上這張表時回填成完成的 1 |
| `artifact_build_parts` | `name`、`version`、`build`、`part`、`type`、`location`、`embed_model`、`step_key`、`completed_at`；主鍵 `(name, version, build, part)` | 加工版本的每個部件一筆（`artifact.build`）。`step_key` 是成品名稱、部件、型別、內容、程式版本與 embedding model 的雜湊，回填的列為 null。`completed_at` 在寫完位置之後才記，之後鍵相同的步驟沿用這個位置。`embed_model` 只用在檢索索引部件，沒有向量時為 null |
| `artifact_releases` | `seq`（主鍵）、`name`、`version`、`by`、`at`、`build` | 每次 release 一筆，記內容版本與加工版本的編號，只新增（`artifact.release`，D236）。取用方只讀得到這張表裡有的加工版本。之前已發佈的版本在加上這張表時回填，`by` 是 `migration` |
| `services` | `name`（主鍵）、`url`、`project`、`timeout`、`manifest`、`defaults`、`build`、`status`、`up_since`、`by`、`at` | 服務型 plugin 的註冊表（`services.register_service`；`host-plugin-services` design 8） |

## 10. 發佈後的資料

`artifact.publish` 取 Compose 的現行、`active` 的 `core/chunk`，建一個 Milvus collection：

| 欄位 | 內容 |
|---|---|
| `id` | chunk 的 record id，也就是 envelope 的 `item_id` |
| `text` | chunk 的文字，超過 60,000 位元組時只索引前段 |
| `sparse` | BM25 稀疏向量，由 `text` 計算 |
| `dense` | 選填。有 embedding 服務時的稠密向量（D127） |
| `meta.envelope` | A1 7.1 的 envelope，不含 `artifact`（查詢時才補上 `{name, version}`）。`review` 固定為 `auto-passed`；`retained` 由平台沿 support 收集上游的 `retained_as`（D136） |
| `meta.lineage` | D194 之前建的 collection 才有。D194 之後 `meta` 只放 envelope，lineage 存在下表的旁表 |

同名的 PostgreSQL schema `dp_<key>_<h>`（D194，`formats.write`）的表 `lineage`：

| 欄位 | 內容 |
|---|---|
| `rid` | 主鍵，等於 entity 的 `id` |
| `lineage` | `{records: [{id, type, rev}], sources: [{source, locator}]}`，不含上游的 payload（A1 6 第 4 點，D109）。`access.trace` 只讀這一份（`formats.lineage`，舊的 collection 照舊讀 `meta.lineage`）。MCP 的 `trace` 對四種型別都讀發佈的 lineage（`formats.trace`），檔名讀同一個版本的 `processing-report.json`，不另存（D278，提案） |
| `lineage_ids` | 與 entity 的 `lineage_ids` 相同 |

旁表與 Milvus 的寫入在同一個交易內。任一邊失敗時，兩邊都不留下。

Collection 建好後，在同一個交易內寫入 `artifact_versions`、`artifact_builds`（完成的加工版本 1）並移動 `artifacts.current`。發佈不移動 `released`。`artifact.release` 移動 `released`，並在 `artifact_releases` 記一筆。查詢以 `name` 跟隨 `released`，或以 `name@<內容版本>-b<N>` 鎖定一個 release 過的加工版本（`artifact.resolve`）。只給內容版本時，讀到它最近一次 release 的加工版本。

由部件組成的成品走 `artifact.publish_parts`（最小版本）：依部件清單選紀錄、檢查部件間引用與型別、把全部項目寫成一份內容快照，再於同一個交易內寫 `artifact_versions`、`artifact_part_versions` 並移動 `current`。`artifact.build` 讀內容快照，每個部件一個位置，由 `formats.write` 依型別寫入。有設定 embedding 服務時，檢索索引部件加上 `dense`。全部部件寫完後才記 `artifact_builds.completed_at`。每筆的必備欄位（`rid`、`review`、`state`、`locators`、`lineage`、`lineage_ids`、`retained`）由 `artifact.item` 填，`key` 與 `refs` 照 Compose 給的值保存。部件與位置以 `artifact.parts` 解析，MCP server 經它查詢。

## 11. 關係圖

整個系統的資料，含已實作與提案中的。關係都只在程式中以名稱或 id 相連，資料庫中沒有外鍵。圖只列鍵與說明關係所需的欄位，完整欄位見第 4、5、9、10 節的表。

圖檔：[`er-diagram.drawio`](er-diagram.drawio)（四頁，可在 draw.io 編輯），各頁匯出為：

| 頁 | 內容 | 圖檔 |
|---|---|---|
| 1 總覽 | 27 個實體、40 條關係，只列名稱 | [`er-1-overview.png`](er/er-1-overview.png) |
| 2 資料管理 project 內 | schema `dp_<key>` 與 bucket `dp-<key>` | [`er-2-data-project.png`](er/er-2-data-project.png) |
| 3 Control plane | schema `control` | [`er-3-control-plane.png`](er/er-3-control-plane.png) |
| 4 Artifact 的部件型別 | 每個部件版本的位置（D178：artifact 是部件的組合） | [`er-4-artifact-formats.png`](er/er-4-artifact-formats.png) |

![總覽](er/er-1-overview.png)

**畫法**（全專案統一的三種標示，架構圖用同一套）：藍底實線框為已實作；綠底綠色虛線框（`#2E7D32`）為已確認、尚未實作（D162–D166 四種型別與落點、D178 artifact 是部件的組合、D174／D175 (1)–(5) 取用紀錄、D156／D157 服務的註冊與呼叫）；橘底橘色虛線框為提案、待需求方確認（D158、D159、D161、D167、D168–D172、D175 (6)，以及 D178 的修訂草案：`artifact_parts`、`artifact_part_versions`、`refs`、`key`，見 [`composite-artifact-impact.md`](../archive/composite-artifact-impact.md) 第 2 節與 Q5–Q19）。表上另外新增、狀態與表不同的欄位以該狀態的顏色加「＋」標出（例如已實作的 `artifact_versions` 上，`snapshot` 為綠色、`purged_at` 為橘色）；未實作的關係依狀態畫成綠色或橘色虛線。灰框是其他頁的實體，只為畫出跨頁的關係。線端為 crow's foot：恰一筆、零或一筆、零或多筆、一或多筆。

**照實畫、不硬畫成關係的地方**：

- `control.users` 沒有被任何表參照：`members.principal`、`audit.principal`、`profiles.by` 都是自由文字，不檢查是否在 `users` 中。
- `control.gateway_log.project` 是呼叫方的 project 名稱，可能是資料管理 project，也可能是調取 project（agent 查詢時），所以不畫成對任一種 project 的關係。
- `grants.artifact` 寫入時不檢查 artifact 是否存在，所以 grant 對 artifact 是零或一筆；`audit.access_project` 是呼叫方給的值，所以 audit 對調取 project 也是零或一筆。
- 只以 id 相連的關係（Milvus entity 的 `id`、提案中的 `items.rid`、`index.json` 的 `rid`）對到該 id 在 `records` 中的每個 rev，所以 `records` 那端畫成一或多筆。
- 現行程式的 `artifact_versions.collection` → Milvus entity 照實畫成已實作的關係；新模型下它改由部件版本表的 `location` 指到（提案），兩條都畫。
- 部件間的引用（提案的 `refs: [{part, key}]`）指向同一個 artifact 中另一個部件的鍵，目標可以是四種型別中的任一種，只在第 4 頁的圖說中說明，不畫線。
- `lineage_ids`（提案）含 `rid`、全部上游 record id 與來源版本 id，是多對多的引用，只在圖說中說明，不畫線。
- `records` 對 `input_sets` 是零或一筆：D195 之前的 record 直接帶 `inputs` 清單，沒有 `inputs_fp`（D195）。
- Milvus entity 對 lineage 旁表是零或一筆：D194 之前建的 collection 沒有旁表（D194）。

下列 Mermaid 與 drawio 出自同一份定義，實體與關係相同；Mermaid 只有實線與虛線兩種，以 `..`（虛線）表示尚未實作的關係（已確認或提案），實體名稱帶「（已確認、未實作）」或「（提案）」，欄位說明前加同樣的字樣。

### 11.1 總覽

```mermaid
erDiagram
    DATA_PROJECT ||--o{ RECORD : "schema dp_#lt;key#gt;"
    DATA_PROJECT ||--o{ RUN : "schema dp_#lt;key#gt;"
    DATA_PROJECT ||--o{ CALL_CACHE : "schema dp_#lt;key#gt;"
    DATA_PROJECT ||--o{ BLOB : "bucket dp-#lt;key#gt;"
    DATA_PROJECT ||--o{ PROFILE : "profiles.project"
    DATA_PROJECT ||--o{ ARTIFACT : "artifacts.project"
    ARTIFACT ||--|{ ARTIFACT_VERSION : "name"
    ARTIFACT |o--|| ARTIFACT_VERSION : "current"
    ARTIFACT_VERSION ||--o{ PUBLISHED_ITEM : "collection（現行程式）"
    PUBLISHED_ITEM }o--|{ RECORD : "id = chunk 的 id"
    RECORD }o--o{ RECORD : "lineage.support、inputs_fp（經 input_sets）"
    RECORD }o--o| BLOB : "payload.blob、asset"
    RUN |o--o{ RECORD : "plugin、unit"
    ACCESS_PROJECT ||--o{ MEMBER : "members.access_project"
    ACCESS_PROJECT ||--o{ GRANT : "grants.access_project"
    GRANT }o--o| ARTIFACT : "artifact 名稱"
    ACCESS_PROJECT |o--o{ AUDIT : "audit.access_project"
    DATA_PROJECT ||--o{ INPUT_SET : "schema dp_#lt;key#gt;"
    RECORD }o--o| INPUT_SET : "lineage.inputs_fp = fp"
    PUBLISHED_ITEM ||--o| RET_LINEAGE : "id = rid（同名 schema）"
    DATA_PROJECT ||..o{ SERVICE : "services.project（註冊者）"
    PROFILE }o..o{ SERVICE : "overrides 的 enabled"
    SERVICE |o..o{ RUN : "runs.plugin = name"
    DATA_PROJECT ||..o{ SNAPSHOT : "schema dp_#lt;key#gt;"
    SNAPSHOT }o..|| RECORD : "id、rev"
    ARTIFACT_VERSION }o..o{ SNAPSHOT : "snapshot"
    ARTIFACT_PART_VERSION ||..o{ ITEMS : "location = schema"
    ITEMS ||..o| T_ROW : "rid"
    ITEMS ||..o| NODES : "rid"
    ITEMS ||..o| EDGES : "rid"
    EDGES }o..|{ NODES : "from = key"
    EDGES }o..|{ NODES : "to = key"
    ITEMS }o..|{ RECORD : "rid = record id"
    ARTIFACT_PART_VERSION ||..o{ INDEX_ENTRY : "location = 前綴"
    INDEX_ENTRY ||..|| FILE_OBJECT : "path"
    INDEX_ENTRY }o..|{ RECORD : "rid = record id"
    ARTIFACT ||..|{ ARTIFACT_PART : "artifact"
    ARTIFACT_VERSION ||..|{ ARTIFACT_PART_VERSION : "name、version"
    ARTIFACT_PART |o..o{ ARTIFACT_PART_VERSION : "artifact、part"
    ARTIFACT_PART_VERSION ||..o{ PUBLISHED_ITEM : "location = collection"
    DATA_PROJECT["control.data_projects"]
    ACCESS_PROJECT["control.access_projects"]
    USER["control.users"]
    MEMBER["control.members"]
    GRANT["control.grants"]
    AUDIT["control.audit"]
    GATEWAY_LOG["control.gateway_log"]
    PROFILE["control.profiles"]
    ARTIFACT["control.artifacts"]
    ARTIFACT_VERSION["control.artifact_versions"]
    ARTIFACT_PART["control.artifact_parts（提案）"]
    ARTIFACT_PART_VERSION["control.artifact_part_versions（提案）"]
    SERVICE["control.services（已確認、未實作）"]
    RECORD["dp_#lt;key#gt;.records"]
    RUN["dp_#lt;key#gt;.runs"]
    CALL_CACHE["dp_#lt;key#gt;.call_cache"]
    SNAPSHOT["dp_#lt;key#gt;.snapshots（已確認、未實作）"]
    INPUT_SET["dp_#lt;key#gt;.input_sets"]
    BLOB["bucket dp-#lt;key#gt; 物件"]
    PUBLISHED_ITEM["Milvus dp_#lt;key#gt;_#lt;h#gt; entity"]
    RET_LINEAGE["schema dp_#lt;key#gt;_#lt;h#gt;.lineage"]
    ITEMS["schema dp_#lt;key#gt;_#lt;h#gt;.items（已確認、未實作）"]
    T_ROW["schema dp_#lt;key#gt;_#lt;h#gt;.t_#lt;表名#gt; 的列（已確認、未實作）"]
    NODES["schema dp_#lt;key#gt;_#lt;h#gt;.nodes（已確認、未實作）"]
    EDGES["schema dp_#lt;key#gt;_#lt;h#gt;.edges（已確認、未實作）"]
    INDEX_ENTRY["artifacts/#lt;h#gt;/ index.json 的項目（已確認、未實作）"]
    FILE_OBJECT["artifacts/#lt;h#gt;/ 檔案物件（已確認、未實作）"]
```

### 11.2 資料管理 project 內

```mermaid
erDiagram
    DATA_PROJECT ||--o{ RECORD : "schema dp_#lt;key#gt;"
    DATA_PROJECT ||--o{ RUN : "schema dp_#lt;key#gt;"
    DATA_PROJECT ||--o{ CALL_CACHE : "schema dp_#lt;key#gt;"
    DATA_PROJECT ||--o{ BLOB : "bucket dp-#lt;key#gt;"
    RECORD }o--o{ RECORD : "lineage.support、inputs_fp（經 input_sets）"
    RECORD }o--o| BLOB : "payload.blob、asset"
    RUN |o--o{ RECORD : "plugin、unit"
    DATA_PROJECT ||--o{ INPUT_SET : "schema dp_#lt;key#gt;"
    RECORD }o--o| INPUT_SET : "lineage.inputs_fp = fp"
    SERVICE |o..o{ RUN : "runs.plugin = name"
    DATA_PROJECT ||..o{ SNAPSHOT : "schema dp_#lt;key#gt;"
    SNAPSHOT }o..|| RECORD : "id、rev"
    DATA_PROJECT["control.data_projects"] {
        text name PK
        text key UK "sha1 前 12 碼"
        boolean catalog_listed
    }
    RECORD["dp_#lt;key#gt;.records"] {
        text id PK
        int rev PK
        text plugin
        text unit "處理單位"
        boolean live "現行輸出"
        jsonb doc "整筆 record"
    }
    RUN["dp_#lt;key#gt;.runs"] {
        text plugin PK
        text unit PK
        text input_fp "輸入指紋"
        text status "ok、failed；提案加 unavailable（D161）"
        jsonb checks
    }
    CALL_CACHE["dp_#lt;key#gt;.call_cache"] {
        text key PK
        jsonb response
    }
    INPUT_SET["dp_#lt;key#gt;.input_sets"] {
        text fp PK "= lineage.inputs_fp"
        jsonb ids "輸入 id 清單（D195）"
    }
    SNAPSHOT["dp_#lt;key#gt;.snapshots（已確認、未實作）"] {
        text snapshot PK "s_ 加雜湊"
        text id PK
        int rev
    }
    BLOB["bucket dp-#lt;key#gt; 物件"] {
        text name PK "sources/id 或 assets/sha256"
    }
    SERVICE["control.services（已確認、未實作）"]
```

### 11.3 Control plane

```mermaid
erDiagram
    DATA_PROJECT ||--o{ PROFILE : "profiles.project"
    DATA_PROJECT ||--o{ ARTIFACT : "artifacts.project"
    ARTIFACT ||--|{ ARTIFACT_VERSION : "name"
    ARTIFACT |o--|| ARTIFACT_VERSION : "current"
    ACCESS_PROJECT ||--o{ MEMBER : "members.access_project"
    ACCESS_PROJECT ||--o{ GRANT : "grants.access_project"
    GRANT }o--o| ARTIFACT : "artifact 名稱"
    ACCESS_PROJECT |o--o{ AUDIT : "audit.access_project"
    DATA_PROJECT ||..o{ SERVICE : "services.project（註冊者）"
    PROFILE }o..o{ SERVICE : "overrides 的 enabled"
    ARTIFACT ||..|{ ARTIFACT_PART : "artifact"
    ARTIFACT_VERSION ||..|{ ARTIFACT_PART_VERSION : "name、version"
    ARTIFACT_PART |o..o{ ARTIFACT_PART_VERSION : "artifact、part"
    USER["control.users"] {
        text name PK
    }
    GATEWAY_LOG["control.gateway_log"] {
        bigint seq PK
        text project "資料管理或調取 project"
        text model
        boolean cached
    }
    ACCESS_PROJECT["control.access_projects"] {
        text name PK
    }
    MEMBER["control.members"] {
        text access_project PK
        text principal PK "人或 agent，不參照 users"
    }
    GRANT["control.grants"] {
        text access_project PK
        text artifact PK "artifact 名稱，不檢查存在"
    }
    AUDIT["control.audit"] {
        bigint seq PK
        text principal
        text access_project "呼叫方給的值"
        text operation "query 或 trace"
        jsonb items "item id 陣列"
    }
    DATA_PROJECT["control.data_projects"] {
        text name PK
        text key UK "sha1 前 12 碼"
        boolean catalog_listed
    }
    PROFILE["control.profiles"] {
        text project PK "資料管理 project"
        int version PK
        jsonb overrides "提案：服務的啟用也記在這裡"
        text by
    }
    ARTIFACT["control.artifacts"] {
        text name PK
        text project "資料管理 project"
        text current "目前的 version"
    }
    ARTIFACT_VERSION["control.artifact_versions"] {
        text name PK
        text version PK
        text collection "提案：移到部件版本表"
        text embed_model "提案：移到部件版本表"
        text snapshot "已確認、未實作：全部部件同一快照（D178）"
        timestamptz purged_at "提案：舊版清除（D167）"
    }
    ARTIFACT_PART["control.artifact_parts（提案）"] {
        text artifact PK "artifact 名稱"
        text part PK "部件名（Q17）"
        text type "retrieval、rdb、files、graph"
        text composer "Compose plugin（Q15）"
        text label "選填，對到紀錄的 part（Q6）"
    }
    ARTIFACT_PART_VERSION["control.artifact_part_versions（提案）"] {
        text name PK
        text version PK
        text part PK
        text type
        text location "collection、schema 或前綴"
        jsonb composer "plugin、plugin_version"
        jsonb cfg "A1 第 6 節，逐部件"
        text embed_model "只有 retrieval"
    }
    SERVICE["control.services（已確認、未實作）"] {
        text name PK "全平台唯一"
        text url
        text project "註冊它的資料管理 project"
        text build "提案：D161"
        text status "健康狀態"
        timestamptz up_since
    }
```

### 11.4 Artifact 的部件型別

```mermaid
erDiagram
    ARTIFACT_VERSION ||--o{ PUBLISHED_ITEM : "collection（現行程式）"
    ARTIFACT_VERSION ||..|{ ARTIFACT_PART_VERSION : "name、version"
    ARTIFACT_PART |o..o{ ARTIFACT_PART_VERSION : "artifact、part"
    ARTIFACT_PART_VERSION ||..o{ PUBLISHED_ITEM : "location = collection"
    PUBLISHED_ITEM }o--|{ RECORD : "id = chunk 的 id"
    PUBLISHED_ITEM ||--o| RET_LINEAGE : "id = rid（同名 schema）"
    ARTIFACT_VERSION }o..o{ SNAPSHOT : "snapshot"
    ARTIFACT_PART_VERSION ||..o{ ITEMS : "location = schema"
    ITEMS ||..o| T_ROW : "rid"
    ITEMS ||..o| NODES : "rid"
    ITEMS ||..o| EDGES : "rid"
    EDGES }o..|{ NODES : "from = key"
    EDGES }o..|{ NODES : "to = key"
    ITEMS }o..|{ RECORD : "rid = record id"
    ARTIFACT_PART_VERSION ||..o{ INDEX_ENTRY : "location = 前綴"
    INDEX_ENTRY ||..|| FILE_OBJECT : "path"
    INDEX_ENTRY }o..|{ RECORD : "rid = record id"
    ARTIFACT_VERSION["control.artifact_versions"] {
        text name PK
        text version PK
        text collection "提案：移到部件版本表"
        text embed_model "提案：移到部件版本表"
        text snapshot "已確認、未實作：全部部件同一快照（D178）"
        timestamptz purged_at "提案：舊版清除（D167）"
    }
    ARTIFACT_PART_VERSION["control.artifact_part_versions（提案）"] {
        text name PK
        text version PK
        text part PK
        text type
        text location "collection、schema 或前綴"
        jsonb composer "plugin、plugin_version"
        jsonb cfg "A1 第 6 節，逐部件"
        text embed_model "只有 retrieval"
    }
    PUBLISHED_ITEM["Milvus dp_#lt;key#gt;_#lt;h#gt; entity"] {
        varchar id PK "chunk 的 record id"
        varchar text
        json meta "envelope（D194 之前另有 lineage）"
        array lineage_ids "已確認、未實作：D163"
        varchar key "提案：選填，依鍵查（Q8）"
        json meta.refs "提案：引用（Q8）"
    }
    RET_LINEAGE["schema dp_#lt;key#gt;_#lt;h#gt;.lineage"] {
        text rid PK "= entity 的 id"
        jsonb lineage "trace 讀這份（D194）"
        array lineage_ids
    }
    ITEMS["schema dp_#lt;key#gt;_#lt;h#gt;.items（已確認、未實作）"] {
        text rid "主鍵提案未寫"
        text classification "自填標籤（D177）"
        text review
        text state
        jsonb lineage "另有 locators、retained"
        array lineage_ids
        text key "提案：表格列的鍵（Q8）"
        jsonb refs "提案：引用（Q8）"
    }
    T_ROW["schema dp_#lt;key#gt;_#lt;h#gt;.t_#lt;表名#gt; 的列（已確認、未實作）"] {
        text rid
        any custom_columns "由 values 推得"
    }
    NODES["schema dp_#lt;key#gt;_#lt;h#gt;.nodes（已確認、未實作）"] {
        text rid
        text key "可重複"
        text kind
        jsonb props
    }
    EDGES["schema dp_#lt;key#gt;_#lt;h#gt;.edges（已確認、未實作）"] {
        text rid
        text from "節點的 key"
        text to "節點的 key"
        text kind
        jsonb props
    }
    INDEX_ENTRY["artifacts/#lt;h#gt;/ index.json 的項目（已確認、未實作）"] {
        text path
        text rid
        text classification "標籤（D177）；餘同 items"
        jsonb refs "提案：選填，引用（Q8）"
    }
    FILE_OBJECT["artifacts/#lt;h#gt;/ 檔案物件（已確認、未實作）"] {
        text path "text 或複製來的 asset"
    }
    ARTIFACT_PART["control.artifact_parts（提案）"]
    RECORD["dp_#lt;key#gt;.records"]
    SNAPSHOT["dp_#lt;key#gt;.snapshots（已確認、未實作）"]
```

### 11.5 依 C4 元件分頁

圖檔：[`er-by-component.drawio`](er-by-component.drawio)（15 頁）。以 `../architecture/architecture.drawio` 第 2、4、6 頁的容器與元件為單位，一個元件一頁，讓 C4 圖上的方塊能對到它的資料。「擁有」是程式中負責寫入的元件，畫出全部欄位（含上面各圖省略的 `at`、`stage`、`seq` 等）；別人擁有、它只讀或經他人寫入的實體畫成灰底的參照框，只列鍵與它對該實體做什麼。三種標示同上：藍色實線＝已實作、綠色虛線＝已確認未實作、橘色虛線＝提案。Dagster 只畫 asset、分割、執行三個概念並標「Dagster 自管」。

| 頁 | 元件（C4 頁） | 擁有 | 圖檔 |
|---|---|---|---|
| 1 對照表 | 全部元件與儲存方塊的對照 | — | [`er-c-01-index.png`](er/er-c-01-index.png) |
| 2 Control plane | 容器（第 2 頁） | `users`、`data_projects`、`access_projects`、`members`、`grants`（`audit` 表在 schema `control`，但只有 access layer 寫，見第 4 頁） | [`er-c-02-control-plane.png`](er/er-c-02-control-plane.png) |
| 3 Model gateway | 容器（第 2 頁） | `gateway_log` | [`er-c-03-gateway.png`](er/er-c-03-gateway.png) |
| 4 Access layer | 容器（第 2 頁） | `audit`（經 `control.audit` 函式寫入；D174 後不再寫） | [`er-c-04-access-layer.png`](er/er-c-04-access-layer.png) |
| 5 取用紀錄 | 第 2 頁的取用紀錄（已確認、未實作；access layer 直接寫入的資料儲存，不是獨立行程） | `access_log.records`（欄位見 `record-access-usage` design 2） | [`er-c-05-access-log.png`](er/er-c-05-access-log.png) |
| 6 Dagster | 容器（第 2 頁；以 Dagster 排程已確認 D112–D115，本頁的 asset 粒度為提案 D159） | asset、分割、執行（Dagster 自管） | [`er-c-06-dagster.png`](er/er-c-06-dagster.png) |
| 7 上傳入口 | Pipeline 服務（第 4 頁） | 無 | [`er-c-07-upload.png`](er/er-c-07-upload.png) |
| 8 Stage runtime | Pipeline 服務（第 4 頁） | 無 | [`er-c-08-stage-runtime.png`](er/er-c-08-stage-runtime.png) |
| 9 Handle 服務 | Pipeline 服務（第 4 頁） | 無 | [`er-c-09-handle.png`](er/er-c-09-handle.png) |
| 10 發佈 | Pipeline 服務（第 4 頁） | `artifacts`、`artifact_versions`、Milvus entity、lineage 旁表（D194）；已確認、未實作的 `snapshots` 與三種新型別的容器；提案的 `artifact_parts`、`artifact_part_versions` 與引用檢查 | [`er-c-10-publish.png`](er/er-c-10-publish.png) |
| 11 儲存介面 | Pipeline 服務（第 4 頁） | `records`、`runs`、`call_cache`、`input_sets`、bucket 的物件 | [`er-c-11-storage.png`](er/er-c-11-storage.png) |
| 12 服務註冊與健康檢查 | Pipeline 服務（第 4 頁；已確認 D156、未實作） | `services` | [`er-c-12-service-registry.png`](er/er-c-12-service-registry.png) |
| 13 服務代理 | Pipeline 服務（第 4 頁；已確認 D156、未實作，協定為提案 D161） | 無 | [`er-c-13-service-proxy.png`](er/er-c-13-service-proxy.png) |
| 14 Project 的設定 | 第 4 頁沒有這個元件；第 6 頁標為 [Control plane] | `profiles` | [`er-c-14-profile.png`](er/er-c-14-profile.png) |
| 15 Extract 階段 | 第 6 頁的 plugin | 無 | [`er-c-15-extract.png`](er/er-c-15-extract.png) |

沒有持久資料、不另立一頁的元件：契約與不變量（只計算，結果存進 `records.doc`）、審核疊加層（未實作）、撤回傳播（未實作）、內建 plugin（只經 `ctx`）。

**重新產生**：兩個 drawio 檔與 11.1–11.4 的 Mermaid 出自 `gen_er_diagram.py` 的同一份實體定義；欄位帶第六個值 `D` 的只畫在本檔的擁有者頁。

```sh
python3 docs/data-model/gen_er_diagram.py docs/data-model/er-diagram.drawio <Mermaid 暫存檔> docs/data-model/er-by-component.drawio
# 匯出第 N 頁（從 0 起算），與 er-*.png 相同方式；DRAWIO 為 draw.io 執行檔（macOS 通常在 draw.io.app 的 Contents/MacOS/draw.io）
"$DRAWIO" -x -f png -s 2 -p N -o docs/data-model/er/er-c-NN-<簡稱>.png docs/data-model/er-by-component.drawio
```

## 12. 已確認或提案中、尚未實作

下列變更會改變資料模型，程式中還沒有。狀態分兩種（與第 11 節的圖相同）：**已確認、未實作**（需求方已決定，等實作）；**提案**（設計者的建議，待需求方確認）。同一個變更裡兩種都有時分開寫。前四項已畫進第 11 節的圖。

- **`openspec/changes/define-artifact-formats`**（D162–D167）。
  - **已確認、未實作**（D162–D166；「一個 artifact 一種格式」已被 D178 取代，見下一項）：四種型別，各有一個容器：`retrieval`（Milvus collection `dp_<key>_<h>`，即現有的）、`rdb` 與 `graph`（PostgreSQL schema `dp_<key>_<h>`）、`files`（bucket `dp-<key>` 的前綴 `artifacts/<h>/`）（D162）；取用方一律經 access layer，查詢時依發佈時記下的 lineage（`lineage_ids`）排除已撤回的資料（D163）；內容由 Compose 以 `core/chunk@0`、`core/row@0`、`core/file@0`、`core/graph.node@0`、`core/graph.edge@0` 交出，平台發佈時寫入（D164）；一次發佈從同一個快照取材（D165，所以 `artifact_versions` 加 `snapshot`；`composer`、`cfg` 本來就在 A1 第 6 節，D178 之後改為逐部件記，見下一項）；只開固定的查詢操作（D166）。原本 D165 的「`artifacts` 加 `format`、`composer`」由 D178 取代，圖上已拿掉。
  - **提案**（D167，設計者決定，待確認）：容器內的切法與命名——`rdb` 的 `items` 與 `t_<table>`、`graph` 的 `items`、`nodes`、`edges`，`files` 的 `index.json`；`<h>` 為 `sha1(<artifact 名稱>@<version>)` 前 10 碼（D178 草案改為加上部件名，見下一項）；每筆資料的必備欄位 `rid`、`classification`（D177 之後為自填標籤，平台不解讀，待確認）、`review`、`state`、`locators`、`lineage`、`lineage_ids`、`retained`（選填）；`artifact_versions` 加 `purged_at`（舊版清除；原本「`collection` 改名 `location`」由 D178 草案改為移到部件版本表）；每個資料管理 project 加 `snapshots(snapshot, id, rev)`，主鍵 `(snapshot, id)`，發佈後比對快照（該變更的 `design.md` 第 4、8、9、10 節）。補上第 13 節第 10 點。
- **成品改為部件的組合**（D178，2026-12-10；待確認點在 `design-notes.html` 第 12 節「D178 的待確認點」，修訂草案的歷史紀錄在 [`composite-artifact-impact.md`](../archive/composite-artifact-impact.md) 第 2 節）。
  - **已確認；最小版本已實作**（`control.artifact_part_versions`、每個部件版本一個位置、發佈時的引用檢查，見第 9、10 節）：四種是部件的基本型別，一個 artifact 由若干部件組成，同一型別可有多個部件、各有名稱；grant 只到 artifact；部件之間可以互相引用，發佈時由平台檢查引用存在，不合格整次不上架；不做成品樣板。
  - **提案**（D178 草案，待需求方確認 Q5–Q19）：`control.artifact_parts(artifact, part, type, composer, label)`，主鍵 `(artifact, part)`，現行的宣告；`control.artifact_part_versions(name, version, part, type, location, composer, cfg, embed_model)`，主鍵 `(name, version, part)`，每個版本實際有哪些部件；`artifact_versions` 只留 `name`、`version`、`snapshot`、`at`、`purged_at`（`collection`、`embed_model` 搬到部件版本表）；每個部件版本一個位置，`<h>` 改為 `sha1(<artifact 名稱>@<version>/<部件名>)` 前 10 碼；`items` 加 `refs`（`jsonb`）與 `key`（`text`，表格列的鍵），`index.json` 每項加選填的 `refs`，Milvus entity 加 `key` 與 `meta.refs`；紀錄以平台保留鍵 `part` 對到部件（Q6）。既有的 `<project>/chunks` 視為只有一個部件 `chunks` 的 artifact（Q18）。已畫進第 11 節的圖。
- **`openspec/changes/host-plugin-services`**（D156–D161）。
  - **已確認；已實作**（D156、D157；`services.py`、第 9 節的 `control.services`）：服務註冊到平台、由平台呼叫與監控，所以有服務註冊表 `control.services`（`name` 全平台唯一、`url`、`project` 註冊它的資料管理 project、`manifest`、`defaults`、`status`、`up_since`、`by`、`at`）；服務內用什麼 model 平台不管。
  - **提案**（D158、D161）：`max_classification`（D158 的等級上限；已由 D177 取消，圖上不再畫）、`build` 與 `<version>+<build>`、`timeout`；其他 project 的啟用寫在該 project 的設定 `profiles.overrides` 的 `{<name>: {enabled: true}}`（D158）；`runs.status` 加 `unavailable`，並累計以同一指紋連不上的次數（提案沒有寫欄位名）（D161）。這一項已實作：`unavailable` 與次數記在 `runs`，次數寫在 `checks` 的 `count`（見 6.4）。服務型 plugin 的 `producer.plugin_version` 記為 `<version>+<build>`，不是新欄位（`design.md` 第 3、8、9 節）。
- **`openspec/changes/record-access-usage`**（D174、D175）——**已確認、未實作**（D175 (1)–(5)）：新增 PostgreSQL schema `access_log`、一張只追加的表 `access_log.records`：`seq`（主鍵）、`at`、`principal`、`access_project`、`on_behalf_of`、`operation`、`artifacts`、`resolved`（`{name, version, format}`；D178 之後提案改為陣列 `[{name, version, part, type}…]`，每個實際查到的部件一項；不只一項時 `items` 記成 `[{artifact, part, item_id}…]`）、`request`（原樣，含查詢文字與條件值）、`status`、`items`（回傳的 item_id）、`item_count`、`bytes`、`duration_ms`。原有的 `classifications`（等級分布）已由 D177 取消，圖上不再畫。不記回傳的內容、錯誤文字、憑證。Access layer 每次呼叫直接同步寫入一筆（不是獨立行程），寫不進去時該次取用失敗；之後不再寫 `control.audit`（該表保留，留給 control plane 自己的管理操作）。這一版與其他 schema 同一個資料庫帳號（該變更的 `design.md` 第 3 節）。**提案／待決**（D175 (6)）：誰能讀、保留多久。畫在 `er-by-component.drawio` 第 5 頁，未畫進 `er-diagram.drawio`。
- **`openspec/changes/access-four-formats`**（D168–D172）——**提案**：access layer 對四種型別的操作（`query` 以 `request.op` 區分、`discover`、`describe`、合成項目的 `based_on`、分頁的 cursor）；D178 草案再加 `request.part`、固定查法 `follow`，`discover` 回部件清單。只有回應的形狀，沒有新的儲存；它讀的是 `define-artifact-formats` 的容器、部件版本表與 `access_log`。未畫進圖（第 4 頁的 Access layer 頁畫了它讀的表）。
- **`openspec/changes/review-before-publish`**（D146）——**提案**：新增審核紀錄表、`control.members.role`、`control.grants.purpose` 與 artifact version 的狀態（該變更的 `design.md`）。A1 第 4 節的審核紀錄與 reviewed view 目前也還沒有實作。這個提案與已確認的 D174、D109 衝突（見該變更 proposal 開頭的註記與 `design-notes.html` 第 12 節），未畫進圖。
- **`openspec/changes/cluster-semantic-groups`**、**`synthesize-default-pipeline`**——**已確認；已實作**（D197–D203）：Cluster 產出 `core/relation@1`（`kind: related`，帶 `members`、`label`、`note`、`origin`），Synthesize 產出 `core/knowledge.insight@0`。chunk 不加 `topic`（D202）。是 payload 的類型，不是新的儲存，未畫進圖。

- **D215 的平台流程**（2026-12-23）——**已確認**。publish 與 release 分開**已實作**（`artifacts.released`、`artifact_releases`）。內容版本與加工版本兩層**已實作**（`artifact_builds`、`artifact_build_parts`，D235）。**未實作**：publish 之後轉成 unified OKF、ontology 管理。版本的狀態、核准紀錄與 annotation 的執行紀錄可能改變 control plane 的表。欄位還沒設計。見 [`platform-flow.md`](../artifact/platform-flow.md) 第 3、5 節。

`openspec/changes/run-on-dagster` 在平台這一側只加兩個讀取用的入口（`control.data_projects()`、`pipeline.pending_runs()`），沒有新的儲存；Dagster 自己的資料庫不在本文範圍（以 Dagster 排程已確認，D112–D115；每個 plugin 一個 asset 為提案，D159）。

## 13. 發現的不一致

以程式為準撰寫上文；下列是 A1、文件與程式對不上的地方。

1. **type 的版本格式。** A1 第 2 節第 1 點規定 `<namespace>/<name>@<major>.<minor>`，第 1 節範例為 `core/unit.fact@0.1`；程式與所有 manifest 只用 major（`@0`、`@1`）。（2026-12-09 已修正：A1 改為 `@<major>`，見 A1 修訂紀錄）
2. **Schema 驗證的範圍。** A1 第 2 節第 3 點寫「非 `core/` 的 type 在 type registry 實作前不驗證」，讀起來 `core/` 的 type 都會驗證；實際上 `kmp.types.SCHEMAS` 沒有 `core/source@1`、`core/unit.page@0`、`core/chunk@0` 的 schema，框架不驗證這三種。
3. **`core/source@1` 與前一版的關係。** A1 第 2 節的表寫「與前一版的關係（取代／延續）」；payload 只有 `supersedes`，沒有「延續」。上傳時選「兩份都有效」（`keep_both`）不會存進 payload（D252）。
4. **`state`。** A1 1.6 定義 `active`、`stale`、`tombstoned`；程式寫入 `active`，以及來源版本的 `stale`：新版處理成功而且沒有 error 後，或由人接受後，舊版的來源多一個 `state: stale` 的 rev（`pipeline._switch`、`pipeline.accept`，D250）。由人接受時，舊版在 `runs` 的那一列（`core.acquire.upload`）的 `checks` 有一筆 info `supersede_accepted`：`target` 是新版的 id，`detail` 是放行的 plugin、代碼與數量。由人移除的來源也寫 `state: stale`，同一列的 `checks` 有一筆 info `source_removed`（`pipeline.remove`，D254）。實體資料沒有刪除。舊版的衍生 record 仍是 `active`，project 層讀取時依來源過濾（`pipeline.inactive`）。沒有 `tombstoned`。
5. **內容不變量與重試。** A1 3.3（輸出的數字必須出現在 support 中）與 3.5（未通過時讓 plugin 重試一次）沒有實作，`pipeline.py` 第 346 行的註記說明延到 M3。
6. **`proposals` 與 `metrics`。** A1 5.3 的 `StageResult.proposals`、`metrics` 由 plugin 回傳，但框架不讀也不存。
7. **`ctx.blob.read` 的參數。** A1 5.2 寫 `ctx.blob.read(record_id)` 讀「來源副本或 asset」；程式中 asset 以 payload 裡的 asset 名稱（`assets/<sha256>`）讀取，不是 record id，而且任何 asset 都可讀，不限本次輸入。
8. **`ctx.log`、`ctx.metric`。** A1 5.2 列為「記錄與指標」；程式中是不做任何事的函式。
9. **Gateway 的內容紀錄。** A1 5.2 寫 gateway 記錄送出的內容並依呼叫方的 project 分開存放（D69、D107）；`control.gateway_log` 只有 `project`、`model`、`cached`。`gateway.py` 開頭註明這屬於 M2。
10. **Artifact version 的欄位。** A1 第 6 節的 artifact version 有 `snapshot`、`composer`、`cfg`；`control.artifact_versions` 存 `name`、`version`、`collection`、`at`、`embed_model`、`snapshot`。這裡的 `snapshot` 是內容快照的物件名稱（D235），不是 A1 說的「reviewed view 的一致切面 id」。D178 之後 `composer`、`cfg` 改為逐部件記在部件版本表（草案）。
11. **`README.md` 的 warning 清單**（「跨格式共用的輸出」一節）沒有列出 `extract_pptx` 也會發出的 `unsupported_graphic` 與 `group_rotated`。（2026-12-09 已照程式修正）
12. **Extract 的 plugin 數。** `README.md` 的目錄結構寫 `extract_*（九個）`，`docs/architecture/README.md` 4.3 寫「十個 plugin」；`plugins/` 下實際有 11 個 `extract_*`，`README.md`「Extract 的部件」也寫十一個。（2026-12-09 已照程式修正）
13. **`gateway.py` 的重試註解。** 第 35 行寫「各再試一次」；`RETRY_WAITS` 有兩個值，暫時性失敗最多重試兩次（共三次嘗試），與 `README.md` 的「重試兩次」一致。（2026-12-09 已照程式修正）
