# 系統全貌

- **這份回答**：平台做什麼、一份文件經過哪六步、每一步由哪段程式負責、哪些已經實作。
- **給誰讀**：第一次接觸這個 repo 的工程師。
- **先讀哪一份**：就是這一份。之後讀哪一份見第 9 節。

## 1. 平台做什麼

各團隊的知識散在投影片、PDF、試算表與圖片裡。AI agent 很難直接從這些檔案找到答案，也很難指出答案的出處。

平台做三件事：

1. pipeline 把檔案整理成知識。每筆知識都能追回原檔與頁。
2. 平台把知識存成有版本的 artifact。
3. agent 經 MCP 查詢 artifact。MCP 是 agent 連接工具的標準介面。

例如工程師上傳一份設備保養週報。pipeline 讀出「某機台的 O-ring 更換週期」這筆事實。agent 之後查 O-ring，就會得到這筆事實與它的頁碼。

平台的範圍有三個界線：

- agent 由另一個團隊開發（D173）。平台只提供查詢介面。
- 平台不依機密等級控管存取。設計上誰能讀只由 grant 決定（D177）。grant 是取用許可。MCP 現在還沒有檢查 grant。
- 其他團隊的 plugin 在自己的主機上執行（D156）。平台不管服務裡用哪個 model（D157）。

## 2. 六步流程

```mermaid
flowchart LR
  S1["1 提供資料<br/>選新建或合併"] --> S2["2 pipeline<br/>產生 artifact 內容"]
  S2 --> S3["3 人工校驗<br/>並 publish"]
  S3 --> S4["4 平台加工"]
  S4 --> S5["5 選版本 release"]
  S5 --> S6["6 agent 用 MCP 查詢"]
  S3 -.->|退回| S2
```

| 步 | 誰做 | 負責的程式 | 現況 |
|---|---|---|---|
| 1 提供資料 | 資料提供者 | `pipeline.upload`。命令列是 `samples/pipeline/run.py` 的 `build` | 已實作。沒有網頁介面 |
| 2 產生內容 | pipeline | `pipeline.plan`、`pipeline.run_unit`、`pipeline.run_rounds`，以及 `plugins/` 下的 plugin | 已實作 |
| 3a 人工校驗 | 資料提供者，用平台附的網頁或另一個團隊的校驗平台 | `review_web.py`。它呼叫 `review.submit_many`、`review.add` | 已實作網頁與 HTTP API（D288、D292）。另一個團隊的校驗平台尚未接上 |
| 3b publish | 資料提供者 | `artifact.publish_parts` | 已實作 |
| 4 加工 | 平台 | `artifact.build` | OKF 轉換、切段與 embedding 已實作。ontology 標註**未實作** |
| 5 release | 資料提供者 | `artifact.release` | 已實作。平台不檢查呼叫者是誰 |
| 6 查詢 | agent | `kmp_platform.mcp_server` | 已實作。只供本機使用，沒有權限檢查 |

上表的 `pipeline`、`artifact` 指 `packages/kmp-platform/src/kmp_platform/` 下的模組。

### 2.1 第 1 步：提供資料

資料放在一個 project 裡。project 是一組資料、設定與 artifact 的單位。

| 要做的事 | 現在的做法 |
|---|---|
| 新建 artifact | 用新的 project 名稱執行 `build` |
| 合併到已有的 artifact | 對同一個 project 再執行 `build`，加入新的檔案。平台發佈同一份 artifact 的新版本 |
| 更新一份文件 | 用 `--replace` 取代同名的舊版，或用 `--keep-both` 讓兩份都有效 |
| 移除一份文件 | 執行 `remove`，再執行 `build` |

artifact 的名稱必須是 `<project>/<名稱>`。一個 project 不能把內容發佈到別的 project 的 artifact。

上傳時平台保存檔案的原樣副本，並給每個檔一個來源 id，例如 `v_1a2b3c4d5e6f`。同名但內容不同的檔，平台要你先選擇取代或並存。

### 2.2 第 2 步：pipeline 產生內容

pipeline 分成五個處理階段。每個階段由一個或多個 plugin 完成。plugin 是做一件事的程式。

| 階段 | 做什麼 | 例子 |
|---|---|---|
| Extract | 從檔案讀出文字、表格、圖片與位置 | 讀出第 3 頁的保養表 |
| Densify | 把內容整理成獨立的事實 | 「機台 A 的 O-ring 每 6 個月更換」 |
| Cluster | 把講同一件事的事實分成一群 | 主題「O-ring 更換」 |
| Synthesize | 為每一群寫出重點、摘要與衝突 | 「兩份文件的更換週期不同」 |
| Compose | 把結果組成 artifact 的 part | 主題圖、重點、依據 |

上傳本身是第零個階段，程式裡叫 `acquire`。

平台沒有寫死的執行順序。plugin 在 `manifest.yaml` 宣告讀哪些型別、寫哪些型別。平台依這些宣告排出順序。每個 plugin 對一個處理單位執行一次。處理單位是一份文件，或整個 project。

已有自己的 pipeline 的團隊可以只寫一支 Compose，直接讀上傳的輸出檔（D295）。

各階段的規則見 [02-general-pipeline.md](02-general-pipeline.md)。自己寫 plugin 見 [03-write-a-pipeline.md](03-write-a-pipeline.md)。

### 2.3 第 3 步：人工校驗並 publish

目標的做法是：

1. 資料提供者打開校驗網頁，一頁一頁對照原檔。
2. 他核准、修改或退回，也可以補上漏讀的內容。
3. 平台檢查決定，重做受影響的部分，再 publish。

**預設不要求人看過。** `run.py build` 跑完 pipeline 就直接 publish。資料提供者可以把審核政策設成 `all`（D291）。這時只要有一個項目沒有人看過，平台就拒絕 publish。model 寫的事實、群與知識，要有人看過它本身才算。平台端已經可以收下人的決定（D288）。人可以核准、退回或修改 pipeline 讀到的內容，也可以補上漏讀的內容。下游會自動重做。有決定還沒用在成品時，平台不發佈。用法見 [05-operate-and-test.md](05-operate-and-test.md) 第 4.4 節。

平台附一個校驗網頁，用 `run.py review` 啟動（D292）。另一個團隊也可以用同一組 API 做自己的畫面，見 [`review-api.md`](../interfaces/review-api.md)。

publish 做兩件事：

- 檢查 part 之間的引用與資料型別。任何一項不過，整次不發佈。
- 把全部內容存成一份不再改變的快照，並給一個內容版本，例如 `2026-12-25.1`。

有服務中斷而沒有完成的內容時，publish 也會拒絕（D253）。處理方法見 [05-operate-and-test.md](05-operate-and-test.md) 第 6 節。

### 2.4 第 4 步：平台加工

`artifact.build` 只讀 publish 存下的快照。它對每份 artifact 做相同的事：

1. 把提供者的 part 寫進儲存。
2. 用 `kmp.okf_any` 把內容轉成 OKF 頁。OKF 是一種以 Markdown 頁組成的知識檔案格式。
3. 用 `kmp.chunking` 把內容切成檢索段落。
4. 有設定 embedding 服務時，為檢索段落算向量。

加工會產生一個加工版本，例如 `2026-12-25.1-b1`。`b1` 表示這份內容的第 1 次加工。換 embedding model 時只要再加工，不必重新 publish。

ontology 標註屬於這一步，但還沒有實作。ontology 字典本身已經可以做成 artifact，由 agent 在查詢前自己展開同義詞。

### 2.5 第 5 步：release

加工完成後，agent 還讀不到新版本。資料提供者執行 release，平台才把指標移到選定的加工版本。

退回舊版的方法相同：對舊的加工版本再執行一次 release。平台把每次 release 記在 `control.artifact_releases`。

### 2.6 第 6 步：agent 用 MCP 查詢

MCP server 有 10 個操作：`discover`、`describe`、`search`、`select`、`list`、`read`、`match`、`traverse`、`follow`、`trace`。每個操作都只讀 release 過的版本。

操作的參數與範例見 [04-artifacts-and-mcp.md](04-artifacts-and-mcp.md)。

## 3. 元件

```mermaid
flowchart TB
  USER["資料提供者<br/>run.py 或 Dagster"] --> PIPE["pipeline 與 artifact 模組"]
  PIPE --> PLUG["內建 plugin<br/>同一個行程"]
  PIPE --> SVC["其他團隊的 plugin 服務<br/>HTTP"]
  PIPE --> GW["gateway"]
  GW --> EXT["LLM、OCR、embedding 服務"]
  PIPE --> ST[("PostgreSQL、MinIO、Milvus")]
  ST --> MCP["mcp_server"]
  MCP --> AG["agent"]
```

圖沒有畫出 `mcp_server` 到 gateway 的呼叫。向量查詢時，它經 gateway 把問句轉成向量。

### 3.1 平台的模組

模組都在 `packages/kmp-platform/src/kmp_platform/`。

| 模組 | 責任 |
|---|---|
| `pipeline.py` | 裝 plugin、排順序、執行處理單位、檢查輸出、上傳、取代、移除與還原來源 |
| `profile.py` | 每個 project 的 plugin 設定與設定版本 |
| `services.py` | 其他團隊的 plugin 服務：註冊、呼叫、健康檢查、移除 |
| `gateway.py` | 內建 plugin 與平台呼叫 LLM、OCR、embedding 的唯一出口。它也做快取、重試與等待 |
| `artifact.py` | publish、加工、release、解析版本 |
| `formats.py` | 四種 part 的寫入、查詢與刪除 |
| `report.py` | 處理報告：每個檔的狀態與問題 |
| `review.py` | 人的決定：提交、檢查、合併、沿用、審核政策 |
| `review_web.py`、`web/` | 校驗的 HTTP API 與網頁 |
| `preview.py` | 把原檔轉成校驗網頁左邊的畫面 |
| `storage.py` | 每個 project 的紀錄、執行狀態、檔案與快取 |
| `control.py` | 全平台共用的資料表：project、成員、grant、版本 |
| `mcp_server.py` | 給 agent 用的 MCP 操作 |
| `show.py` | 給管理者看各階段產物的唯讀工具 |
| `config.py` | 從環境變數讀連線設定 |
| `access.py` | 舊的查詢路徑。它檢查 grant，但只讀 `<project>/chunks` 這種舊式 artifact |
| `agent_runtime.py`、`driver.py` | 給驗收測試用。`agents/qa` 也只當測試的取用方 |

### 3.2 其他套件

| 位置 | 責任 |
|---|---|
| `packages/kmp-sdk/` | plugin 唯一可以依賴的平台套件，模組名稱是 `kmp`。內容有契約、型別與共用函式 |
| `packages/kmp-service/` | 把一個 plugin 目錄啟動成 HTTP 服務的範本 |
| `packages/kmp-dagster/` | Dagster 的 asset、sensor 與註冊指令。Dagster 是排程工具 |
| `plugins/<名稱>/` | 內建 plugin，每個目錄一個 |
| `deploy/` | 開發用的三個儲存、OCR 服務、embedding 服務、Dagster 設定 |
| `samples/pipeline/` | 可以直接使用的 general pipeline，入口是 `run.py` |

### 3.3 內建 plugin 與服務型 plugin

| | 內建 plugin | 服務型 plugin |
|---|---|---|
| 誰寫、誰審核 | 平台團隊 | pipeline 提供者 |
| 在哪裡執行 | 平台的行程內，沒有隔離（D160、D176） | 提供者的主機 |
| 怎麼呼叫 model | 經 gateway。只能用 manifest 宣告的 model | 服務自己呼叫。平台看不到 |
| 平台怎麼呼叫 | 直接呼叫 `run()` | `POST /run`。健康檢查是 `GET /manifest` |
| 平台檢查輸出 | 依據、共用型別的 schema、內容來源的宣告 | 同左，另加版本、大小、輸出型別、位置範圍與檔案雜湊 |

服務型 plugin 只由 Dagster 或 `driver.make()` 載入。`run.py` 只裝它的 `PLUGINS` 清單，不載入已註冊的服務。

## 4. 資料怎麼流

以一份 `週報.pptx` 為例：

1. `pipeline.upload` 把檔案存進 MinIO，並在 PostgreSQL 建一筆來源紀錄。
2. `pipeline.plan` 比對輸入指紋，列出還沒處理的工作。指紋由 plugin 版本、設定與輸入內容算出。
3. `pipeline.run_unit` 執行 plugin，檢查輸出，再把紀錄一次寫入 PostgreSQL。
4. 下游的輸入因此改變，`plan` 就列出下一批工作。
5. `artifact.publish_parts` 把 Compose 的輸出存成快照，放進 MinIO。
6. `artifact.build` 依 part 的型別，把內容寫進三個儲存。
7. `artifact.release` 移動 PostgreSQL 裡的指標。
8. `mcp_server` 由指標找到位置，再查對應的儲存。

輸入指紋沒變的工作不會重跑。所以加入一份新檔案時，舊檔案的 Extract 與 Densify 結果會沿用。

每筆紀錄都記下它依據哪些上游紀錄。平台沿這條線算出原檔、頁與區域。agent 查到的每筆內容都帶這些位置。

| 儲存 | 存什麼 | 怎麼分開 |
|---|---|---|
| PostgreSQL 的 `control` schema | project、成員、grant、設定、版本、release、服務註冊、呼叫次數 | 全平台一份 |
| PostgreSQL 的 `dp_<key>` schema | 紀錄、執行狀態、呼叫快取 | 每個 project 一個 |
| MinIO 的 `dp-<key>` bucket | 來源副本、圖片、內容快照、檔案型的 part | 每個 project 一個 |
| Milvus 的 collection | 檢索型的 part | 每個 part 的每次寫入一個 |
| PostgreSQL 的其他 `dp_<key>_<雜湊>` schema | 表格型與圖型的 part，以及檢索段落的出處 | 每個 part 的每次寫入一個 |

`<key>` 由 project 名稱的雜湊算出。欄位細節見 [06-data-model.md](06-data-model.md)。

## 5. artifact 的組成

一份 artifact 由多個 part 組成。每個 part 屬於四種 meta type 之一（D178）。

| meta type | 適合回答的問題 | MCP 操作 | 儲存 |
|---|---|---|---|
| `retrieval` | 「有沒有提到 O-ring 的段落」 | `search` | Milvus |
| `rdb` | 「溫度大於 80 的有幾筆」 | `select` | PostgreSQL |
| `files` | 「列出全部主題頁」「讀這一頁」 | `list`、`read` | MinIO |
| `graph` | 「這個主題連到哪些內容」 | `match`、`traverse` | PostgreSQL |

general pipeline 發佈一份 `<project>/knowledge`。它的 part 分成兩組：

| 來源 | part |
|---|---|
| pipeline 產生 | `topics`、`insights`、`evidence`、`sheets`、`sheet_cards`、`report` |
| 平台加工產生 | `okf_bundle`、`okf_links`、`okf_catalog`、`rag_chunks` |

每份 artifact 都有平台加工產生的四個 part。只有 `rag_chunks` 建向量（D237）。part 名稱不能用 `okf_` 或 `rag_` 開頭，因為平台保留這兩個開頭。

artifact 有三個容易混淆的版本概念：

| 名稱 | 例子 | 什麼時候產生 |
|---|---|---|
| 內容版本 | `2026-12-25.1` | 每次 publish |
| 加工版本 | `2026-12-25.1-b2` | 每次加工，而且結果有改變 |
| release 指標 | 指向一個加工版本 | 資料提供者執行 release 時移動 |

## 6. 誰負責什麼

| 角色 | 是誰 |
|---|---|
| 平台團隊 | 維護平台、內建 plugin、服務範本與 Dagster |
| pipeline 提供者 | 寫 plugin、架服務、註冊服務的團隊 |
| 資料提供者 | 上傳檔案、校驗內容、執行 publish 與 release 的人。他可能也是 pipeline 提供者 |
| 取用方 | 用 agent 查 artifact 的團隊 |

| 事項 | 負責 | 平台現在怎麼支援 |
|---|---|---|
| 內建 plugin 的程式與輸出格式 | 平台團隊 | 每次提交前檢查輸出 |
| 服務的可用性與容量 | pipeline 提供者 | Dagster 每 60 秒健康檢查。結果只寫在 sensor 紀錄，沒有告警 |
| 服務內的資料保存、model 選擇與費用 | pipeline 提供者 | 平台看不到，也不檢查 |
| 輸出內容是否正確 | pipeline 提供者與資料提供者 | 平台只檢查格式與依據。校驗網頁讓人改正。審核政策是 `all` 時才強制 |
| 依據是否寫完整 | pipeline 提供者 | 平台檢查依據存在，不檢查有沒有漏寫 |
| 註冊的位址與所屬 project 正確 | 平台團隊與 pipeline 提供者 | 平台檢查 manifest 與位址。它不檢查註冊者的身分 |
| 把自己的內容送進別人的服務 | 內容所屬 project 的負責人 | 預設不送。project 的設定要明確啟用（D158，提案） |
| 服務中斷後補跑 | 平台自動，之後由人 | 規則見 [05-operate-and-test.md](05-operate-and-test.md) 第 6 節 |
| 同樣輸入一直失敗的工作 | plugin 的作者先修正，再由人重跑 | 平台不會自動重跑 |
| 選擇 agent 讀哪個版本 | 資料提供者 | `artifact.release` |

下列事項現在沒有人負責，或平台沒有欄位可以記：

- 平台不知道誰是 project 的負責人。設定、註冊與 release 只記下呼叫者自己填的名稱。
- 服務更換程式或被移除時，平台不會通知已啟用它的 project。
- 平台無法把服務內的 model 費用分給各 project。
- 沒有規則說明長期不在線的服務何時移除。
- 所有 project 共用 Dagster 的 2 個執行名額。沒有人負責分配。

## 7. 已實作與未實作

| 功能 | 狀態 |
|---|---|
| 17 種副檔名的上傳與處理。`json` 只限 AAS | 已實作 |
| 文件改版、接受新版、還原、移除 | 已實作 |
| 服務型 plugin 的註冊、呼叫與健康檢查 | 已實作 |
| Dagster 自動觸發 pipeline | 已實作。publish、加工與 release 不在 Dagster 裡 |
| 服務中斷時等待、補跑，並擋住不完整的發佈 | 已實作 |
| publish、加工、release 分開 | 已實作 |
| OKF 轉換、檢索段落、embedding | 已實作 |
| MCP 的 10 個操作 | 已實作。只走 stdio |
| 關鍵字、向量、混合三種檢索 | 已實作。預設用向量。embedding 服務不能用時改用關鍵字 |
| ontology 字典 artifact 與同義詞展開 | 已實作。展開由 agent 端呼叫 `kmp.dictionary.expand` |
| 人的決定：提交、合併、換新版時沿用、發佈前檢查 | 已實作（D288） |
| 審核政策：沒有人看過就不能 publish | 已實作 `none` 與 `all`，每個 project 一個設定（D291）。依階段設定與抽樣未實作 |
| 簡報上的圈、框、箭頭、勾選、燈號 | 已實作，只處理 pptx 與 ppt（D290）。預設打開，由需求方決定。真的 model 量過，時間 1.44 倍，沒有通過 1.3 倍的條件。之後加速了轉圖 |
| 校驗網頁與 HTTP API，發佈前後的比較 | 已實作（D292）。用一個權杖控管，不驗證校驗人的身分 |
| 與校驗平台交接套件檔案 | 未實作（D234）。改用 API |
| 內容版本的候選與退回狀態 | 未實作 |
| ontology 標註、MCP 的 concept 選項 | 未實作 |
| 換 model 或字典時自動重做加工 | 未實作。現在要手動執行 `rebuild` |
| MCP 的 grant 檢查、對外的 HTTP 介面 | 未實作 |
| 取用紀錄 | 未實作。只有舊路徑 `access.py` 寫 `control.audit` |
| grant 的申請、簽核、到期與撤銷 | 未實作 |
| 撤回：讓已 release 的內容立刻讀不到 | 未實作。移除來源不是撤回 |
| 清理舊版本 | 未實作 |
| 服務的身分驗證與傳輸加密 | 未實作 |
| 與 Keycloak、簽核系統、HR 系統整合 | 未實作 |

安全方面的現況見 [05-operate-and-test.md](05-operate-and-test.md) 第 10 節。

### 7.1 程式與設計原則不一致的地方

改這些模組前要知道下列事實：

| 地方 | 現況 | 原則 |
|---|---|---|
| 儲存的進出 | `artifact.py` 與 `profile.py` 直接寫 `control` 的表。`formats.py` 直接寫三個儲存 | 只由 `storage.py` 接觸 project 的儲存 |
| 查詢的入口 | 有兩條：`access.py` 與 `mcp_server.py`。只有前者檢查 grant | 只有一個入口 |
| 機密等級 | `pipeline.upload` 仍要求 `classification`，值是 `A`、`B`、`C`、`property`。平台把它帶到輸出，但不用它控管 | 平台不處理機密等級（D177） |
| 多份 artifact 一起發佈 | 每份 artifact 各自發佈。一份 artifact 的內容取自同一個資料庫快照 | 同一個 project 的多份 artifact 一起換版 |

## 8. 名詞

整組工程師文件用同一組名稱。

| 名詞 | 意思 |
|---|---|
| project | 一組資料、設定與 artifact 的單位 |
| 來源 | 一份上傳的檔案的一個版本，id 以 `v_` 開頭 |
| pipeline | 把檔案處理成 artifact 內容的流程 |
| 階段 | Extract、Densify、Cluster、Synthesize、Compose |
| plugin | 在一個階段裡做一件事的程式 |
| 處理單位 | plugin 執行一次的範圍：一份來源，或整個 project。後者的 id 以 `p_` 開頭 |
| 紀錄 | plugin 輸出的一筆資料，程式裡叫 record |
| 依據 | 一筆紀錄引用的上游紀錄，程式裡叫 `support` |
| 事實 | Densify 產生的一句獨立的內容 |
| artifact | 發佈給取用方讀的資料，有版本。舊文件叫它「成品」 |
| part | artifact 的組成部分。舊文件叫它「部件」 |
| meta type | part 的四種型別：`retrieval`、`rdb`、`files`、`graph` |
| publish | 存下一份不再改變的內容，產生內容版本 |
| 加工 | 從內容版本做出 OKF 頁、檢索段落與向量 |
| release | 選擇取用方讀哪個加工版本 |
| OKF | 以 Markdown 頁組成的知識檔案格式 |
| ontology 字典 | 記錄概念與同義詞的 artifact |
| gateway | 平台呼叫 LLM、OCR 與 embedding 的出口 |
| grant | 取用許可。設計上由它決定誰能讀哪份 artifact |
| 檢查代碼 | plugin 或平台記下的問題，程式裡叫 check。級別是 error、warning、info |

程式註解裡的 `D` 加數字是決策編號。內容在 [`design-notes.html`](../../design-notes.html)。註解裡 `threat-model` 後面的 `T` 加數字是威脅編號，見 [05-operate-and-test.md](05-operate-and-test.md) 第 10.4 節。`A1` 指 [`spec/A1-contract-and-interfaces.md`](../../spec/A1-contract-and-interfaces.md)。

## 9. 接下來讀什麼

| 你要做的事 | 依序讀 |
|---|---|
| 從 clone 開始跑完整條路，直到 agent 查得到 | [09-run-end-to-end.md](09-run-end-to-end.md) |
| 在本機跑起來 | [05-operate-and-test.md](05-operate-and-test.md) 第 1 到 3 節 |
| 想知道某一個 plugin 怎麼運作 | [08-plugins.md](08-plugins.md) |
| 改 general pipeline 的規則 | [02-general-pipeline.md](02-general-pipeline.md)、[07-measurements.md](07-measurements.md) |
| 寫自己的 plugin 或服務 | [03-write-a-pipeline.md](03-write-a-pipeline.md)、[`packages/kmp-service/README.md`](../../packages/kmp-service/README.md) |
| 用 agent 查 artifact，或接校驗平台 | [04-artifacts-and-mcp.md](04-artifacts-and-mcp.md) |
| 改平台核心 | [04-artifacts-and-mcp.md](04-artifacts-and-mcp.md)、[06-data-model.md](06-data-model.md)，再讀 A1 |
| 處理故障 | [05-operate-and-test.md](05-operate-and-test.md) 第 6 到 8 節 |

讀程式時，建議從這個順序開始：

1. `samples/pipeline/run.py` 的 `build`。它用約 20 行串起第 1 到第 4 步。
2. `pipeline.py` 的 `run_rounds`、`plan`、`_execute`。
3. `artifact.py` 的 `publish_parts`、`build`、`release`。
4. `mcp_server.py`。
5. `plugins/densify_basic/`。它不呼叫 model。

## 10. repo 的規則

### 10.1 目錄

| 目錄 | 內容 |
|---|---|
| `packages/` | 平台、SDK、服務範本、Dagster 整合 |
| `plugins/` | 內建 plugin |
| `agents/` | 測試用的 agent |
| `samples/` | 合成的測試資料與示範程式。沒有真實資料 |
| `tests/` | 單元測試、`conformance/` 的核對腳本、`acceptance/` 的驗收測試 |
| `deploy/` | 儲存與模型服務的部署檔 |
| `spec/` | A1 契約 |
| `openspec/` | 變更提案與規格 |
| `docs/engineering/` | 這組文件 |

repo 是一個 uv workspace。在 `plugins/` 或 `agents/` 下新增含 `pyproject.toml` 的目錄，就會自動納入。

### 10.2 依賴規則

`tests/test_dependency_rules.py` 掃描 import，檢查前四條：

1. `kmp-sdk` 只能用標準函式庫。唯一的例外是 `kmp/images.py` 可以用 Pillow。
2. `plugins/` 與 `agents/` 不能 import `kmp_platform`。
3. `tests/acceptance/` 不能 import `kmp_platform`。其中的測試用 agent 與 plugin 只能用標準函式庫、`kmp` 與 `python-pptx`。
4. `kmp-platform` 不能 import `tests`。
5. 平台模組只能經對方公開的函式互相呼叫。這一條靠審查。

### 10.3 記錄決策

設計決策與取捨寫進 `design-notes.html`。大的變更先在 `openspec/changes/` 寫提案。這組工程師文件只寫系統現在怎麼運作。
