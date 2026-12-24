# 威脅模型與信任邊界：服務型 plugin 與 artifact 的部件

| | |
|---|---|
| 狀態 | 初稿（2026-12-09），待團隊審閱；同日依提案修訂後的內容更新 T9–T18，補上第 2.3 節與 T20–T24；同日依 D177 改寫以機密等級為前提的緩解（T17 整節改寫）；2026-12-10 依 D178（成品是部件的組合）改寫第 2.3 節、新增 T25、T26 |
| 依據 | 變更 `host-plugin-services`、`run-on-dagster`（部分實作）、`define-artifact-formats`（只有部件發佈的最小版本）；`design-notes.html` D156–D167、D177、D178；`design-notes.html` 第 12 節「D178 的待確認點」；`spec/A1-contract-and-interfaces.md` 0.13-draft；`packages/kmp-platform/src/kmp_platform/`、`deploy/ocr/server.py` 的現行程式 |
| 範圍 | 由 pipeline 提供者 host、註冊到平台、由 Dagster 呼叫的 plugin 服務；Compose 之後成品各部件（四種型別）的寫入、查詢與撤回，以及部件間的引用（第 2.3 節）。內建 plugin、agent 一側沿用 [架構圖第 3、5 節](README.md#3-資料流與信任邊界) |
| 相關文件 | 各事項由誰負責見 [responsibilities.md](responsibilities.md) |

D158（服務可以收哪些 project 的內容）、D159（每個 plugin 一個 Dagster 節點）待需求方確認；D160（內建 plugin 留在行程內）已確認（需求方 2026-12-09 回覆，原話：「都沒問題」）。本文把它們當作會被採用來分析；不採用 D158 時，服務一註冊就收得到所有 project 的內容，T17 的緩解全部不存在。

**D177（2026-12-09，需求方決定）。** 平台不依機密等級做任何管控，存取控制只靠 grant。需求方的原話與規劃者的解讀見 `design-notes.html` D177 與第 12 節「D177 的解讀」。所以 D158 只剩「預設只對註冊者啟用、其他 project 明確啟用」的部分。原本靠等級上限緩解的威脅（T4、T17、T24）已改寫，D177 之後各威脅的緩解歸類見第 3 節末。

## 1. 與現行設計的差別

架構圖第 3 節舊版的資料流 3、4 假設 plugin 在「Plugin 隔離行程」中執行：沒有憑證、沒有網路，對外只能經 handle 回呼 Pipeline 服務，model 與 OCR 只經 gateway。（2026-12-09 設計變更：隔離行程已從設計移除，內建 plugin 由平台團隊撰寫與審核、在平台行程內執行，資料流 3 隨之移除；model 與 OCR 只經 gateway 仍是 `ctx` 介面的行為，靠審核而非環境保證。）改成服務之後：

- Plugin 的程式在 pipeline 提供者的主機上執行，平台之外。服務自己持有 model 的金鑰（範本的 `KMP_SVC_MODEL_KEY`），自己連 model 與 OCR（host-plugin-services design 第 5 節）。
- 平台與服務之間是一次請求、一次回應的 HTTP（design 第 1 節），服務不回呼平台。請求帶齊輸入的 record 與 blob。
- 平台對服務的控制只剩兩件事：送給哪個服務、哪些 project 的內容（design「D157 的後果」末段原列的第三件「最高到哪個等級」依 D177 取消）。回應進到平台後，仍由平台檢查、配發 id、計算 lineage、提交。

## 2. 信任邊界

```mermaid
flowchart LR
  subgraph P["平台（平台團隊）"]
    CLI["註冊指令<br/>kmp_dagster register / remove"]
    DAG["Dagster<br/>觸發 sensor、健康檢查 sensor、執行紀錄"]
    PIPE["Pipeline 服務<br/>服務代理、register_service、check_service<br/>內建 plugin（行程內，D160）"]
    CTRL[("控制資料庫<br/>control.services、control.profiles")]
    DATA[("各 data project 的<br/>來源副本、衍生資料")]
    GW["Model gateway"]
    POCR["平台的 OCR 服務<br/>#lt;OCR_HOST#gt;:8765"]
  end
  subgraph S["服務（pipeline 提供者，每個服務各一個邊界）"]
    SVC["kmp-service 範本 + plugin"]
    SLOG[("服務的日誌、暫存")]
  end
  subgraph M["服務自選的 model 與 OCR（位置未知）"]
    SM["KMP_SVC_MODEL_URL<br/>KMP_SVC_OCR_URL"]
  end
  subgraph X["平台外的 model 服務"]
    MS["LLM / VLM"]
  end
  OWN(["內容所屬 project 的負責人"])
  OP(["執行註冊指令的人"])

  OP -->|"S1 註冊資訊"| CLI --> PIPE
  OWN -->|"S8 啟用設定"| PIPE
  PIPE -->|"S2 GET /manifest"| SVC
  PIPE ==>|"S3 POST /run 請求：record、來源檔、asset"| SVC
  SVC ==>|"S4 回應：Draft、blob、models、build"| PIPE
  SVC ==>|"S5 內容"| SM
  SVC -.-> SLOG
  SVC -.->|"S6 影像（tasks 3.2 的做法）"| POCR
  DAG ---|"S7 id、名稱、狀態"| PIPE
  PIPE --- CTRL
  PIPE --- DATA
  PIPE ==>|"S9 內建 plugin 的呼叫（不變）"| GW ==> MS
```

粗線帶知識內容，細線只帶控制資訊。平台與服務之間（S2–S4）、服務與它的 model 之間（S5）的網路拓撲在 repo 裡看不出來，見第 5 節。

### 2.1 元件在哪個邊界內

| 元件 | 邊界 | 持有的憑證 | 依據 |
|---|---|---|---|
| 註冊指令、Pipeline 服務（含服務代理與內建 plugin）、Dagster、控制資料庫、各 project 的儲存、gateway | 平台 | 儲存的讀寫、控制資料庫、gateway 的金鑰 | run-on-dagster design 第 6 點；host-plugin-services design 第 8 節 |
| 內建 plugin | 平台，與 Pipeline 服務同一個行程，沒有隔離 | 行程內可取得 Pipeline 服務的一切 | D160 的代價：「內建 plugin 仍沒有 D74 的隔離」；2026-12-09 起隔離不再是設計目標，改靠平台團隊審核內建 plugin 的程式 |
| 平台的 OCR 服務 | 平台（由平台團隊部署在 `<OCR_HOST>`），但沒有驗證、綁在 `0.0.0.0` | 無 | `deploy/ocr/server.py` 最後一行；`README.md`「OCR 服務」 |
| 範本、plugin、服務的日誌與暫存 | pipeline 提供者 | 服務自己的 model 金鑰；沒有任何平台憑證 | design 第 1、5 節：「請求 MUST NOT 含憑證」 |
| 服務自選的 model 與 OCR | pipeline 提供者選定，可能在公司外 | — | D157 |

### 2.2 跨邊界的資料流

D177 之後平台不依機密等級管控，本表原有的「機密等級」欄改為「是否含知識內容」；原本的「上限」（服務註冊時的 `max_classification`，D158）依 D177 取消（解讀，待確認）。

| # | 內容 | 是否含知識內容 | 方向 | 驗證 | 加密 | 平台端的檢查 |
|---|---|---|---|---|---|---|
| S1 | 服務的 url、所屬 project、逾時、`by` | 不含知識內容 | 執行指令的人 → 平台 | 無；`by` 自填 | 本機指令 | manifest 的檢查（design 第 8 節第 2 步）。提案另有：名稱全平台唯一；url 不得是平台自己的端點，`GET /manifest` 回 3xx 即拒絕；其他 project 已啟用時不得改 url（原有的「或調高上限」依 D177 取消）。註冊者是否為該 project 的負責人不檢查 |
| S2 | 請求：無。回應：manifest、`defaults`（可含提示詞）、build | 不含知識內容 | 平台 → 服務 → 平台；註冊時與每 60 秒一次 | 無 | 無 | 與註冊內容比對，判定 `up`、`down`、`changed`（design 第 9 節）；不跟隨轉址 |
| S3 | 一個處理單位的 `inputs`、`prev`（reviewed view 的整筆 record）、`cfg`、來源檔與 asset 的位元組 | 含；`unit_of_work: project` 的 plugin 一次收到整個 project | 平台 → 服務 | 無 | 無 | 只送啟用它的 project（D158 的啟用部分）；不帶 project 名稱與憑證（design 第 1 節）；不跟隨轉址。原有的「最高等級高於上限時不送（`classification_above_service`）」依 D177 取消 |
| S4 | `outputs`、`dropped`、`proposals`、`checks`、`metrics`、`models`、`version`、`build`、新存的 blob | 含 | 服務 → 平台 | 無 | 無 | version 與 build 相符；出處在輸入內（A1 3.1）；`core/` type 的 schema；`origin` 與 `models` 是否為空（D133）。提案另有（T9–T12）：type 須在 `output_types` 內；`within` 須在上游範圍內；回應上限 64 MB；只存被輸出引用的 blob 並重算 sha256 |
| S5 | 服務送往 model 與 OCR 的內容 | 含 | 服務 → 服務自選的端點 | 由服務決定 | 由服務決定 | 無（D157） |
| S6 | 影像位元組 | 含 | 服務 → 平台的 OCR 服務 | 無 | 無 | 無。不經 gateway，沒有紀錄與快取 |
| S7 | project、plugin、處理單位 id、服務名稱、狀態、check 的 code、筆數 | 不含知識內容 | 平台 ↔ Dagster | 同一部署 | — | Dagster 不保存內容（run-on-dagster design 第 8 點，有測試） |
| S8 | `{<服務名稱>: {enabled: true}}` | 不含知識內容 | 內容所屬 project 的負責人 → 平台 | 無；`by` 自填 | 本機呼叫 | 設定版本記下 `by` 與時間（D122） |
| S9 | 內建 plugin 送往 model 的內容 | 含 | 同架構圖資料流 4 | 同左 | 同左 | 同左 |

架構圖第 3 節的資料流 1、2、5–14 不變。資料流 3 對服務型 plugin 改為 S3、S4；資料流 4 對服務型 plugin 改為 S5、S6，平台不再是把關者。

表中「平台端的檢查」全部是提案的內容，都還沒有實作；現行程式只有內建 plugin 也走的那幾項（出處、`core/` type 的 schema、`origin`）。

### 2.3 Artifact 的部件與 access layer

依據變更 `define-artifact-formats`（D162–D167）與 D178。2026-12-10 起一份成品是若干成品部件（part）的組合，每個部件屬於四種型別之一，各有自己的存放位置；grant 只到成品，部件之間可以互相引用、發佈時由平台檢查（D178，已確認。最小版本已實作，見 `artifact.publish_parts`）。部件的 `label`、引用的表示法 `refs`、`follow` 查法、位置命名是草案（`composite-artifact-impact.md` 第 2 節，Q6–Q17 待確認）。這些流都在平台的信任邊界內，或沿用架構圖的資料流 8 離開平台，沒有新的信任邊界；新的是平台內的讀寫路徑與它們依賴的條件。

| # | 內容 | 是否含知識內容 | 方向 | 平台端的檢查（提案） |
|---|---|---|---|---|
| F1 | Compose 輸出的容器 record（`core/chunk@0`、`core/row@0`、`core/file@0`、`core/graph.node@0`、`core/graph.edge@0`） | 含；`unit_of_work: project` 時一次是整個 project | Compose plugin → Pipeline 服務（服務型 composer 經 S3、S4） | 照常配發 id、lineage、acl；各容器的驗證（識別字、型別一致、路徑、邊的端點）；payload 頂層不得有位置鍵，自訂部分不檢查。D178 草案：payload 頂層另有平台保留鍵 `part`（對到部件的標籤）、`refs`（部件間引用）、`key` |
| F2 | 每筆資料連同必備欄位（`rid`、`review`、`state`、`lineage`、`lineage_ids`；原列的 `classification` 依 D177 不再由平台計算） | 含 | Pipeline 服務 → Milvus collection、PostgreSQL 版本 schema、MinIO 版本前綴（D178：每個部件版本各一個位置） | 有待處理的單位時拒絕發佈；部件間引用指到的鍵不存在時整次拒絕（D178，已確認）；寫完重算快照，不同即整次作廢；所有位置以 project 的 key 開頭（D73） |
| F3 | 已撤回的 id | 不含知識內容 | 衍生資料（`dp_<key>.records`）→ access layer，每次查詢 | 架構圖的資料流 15 |
| F4 | 查詢結果 | 含 | 三個服務 → access layer → 取用方（資料流 7、8） | 排除 `lineage_ids` 與已撤回集合有交集者；只開固定操作（D166）；取用方不得直連儲存（D163） |
| F5 | 安全性撤回的刪除 | — | Pipeline 服務（`artifact.erase`）→ 三個服務的每個未清除版本（D178：每個部件） | 刪除 `lineage_ids` 與指定 id 有交集的資料 |
| F6 | 部件間引用（`refs: [{part, key}]`，草案） | 鍵本身可能是內容（例如機台編號） | 隨 F4 的項目回傳；`follow`（提案，Q11）沿它讀另一個部件 | 只在同一份成品內（Q10，草案）；指向全部看不到的目標的引用從回傳拿掉（Q9，草案）；`follow` 走完整的把關、各記一筆取用紀錄 |

## 3. 威脅清單

分類的依據：

- **這版要做**：第一個服務註冊之後就碰得到，而處置是一兩行的檢查、一條約定，或是在確認 D158 時一併請需求方決定。
- **可以延後**：處置需要 repo 之外的事實（網路、公司規範）或提案明列不在範圍內的機制，而且在目前的部署下有其他條件限制了暴露（例如註冊只能由持有平台資料庫連線的人執行）。
- **需求方已接受**：直接來自 D157「我們就不管他怎麼使用哪些模型和方法」。其他事項需求方沒有表示過意見，不列入這一類。
- **提案已納入**：本文初稿建議的處置已寫進提案的 design、spec 與 tasks（有對應的檢驗），實作後即成立。三個提案都還沒有實作，所以這一類的處置目前都不存在。

各項的「現有緩解」指提案 design 中已寫入的處置（同樣尚未實作）；標「已實作」的才是現行程式的行為。

| # | 威脅 | 分類 |
|---|---|---|
| T1 | 假冒服務 | 可以延後 |
| T2 | 假冒平台呼叫服務 | 可以延後 |
| T3 | 傳輸中被看到或竄改 | 可以延後 |
| T4 | 服務把內容送往平台未核准的 model | 需求方已接受 |
| T5 | 服務留存、記錄或轉用收到的內容 | 這版要做 |
| T6 | 服務自填 `models` | 需求方已接受 |
| T7 | 偽造或不更新版本與建置識別碼 | 可以延後 |
| T8 | 不實或惡意的 payload | 可以延後 |
| T9 | 輸出 manifest 沒有宣告的 type | 提案已納入 |
| T10 | `within` 指到上游範圍之外 | 提案已納入 |
| T11 | 過大的回應 | 提案已納入 |
| T12 | 塞進 blob 的內容 | 提案已納入 |
| T13 | 搶名稱、名稱看似平台的 plugin | 可以延後 |
| T14 | 註冊到別人的 project | 這版要做 |
| T15 | 註冊位址指向內部其他服務（SSRF） | 提案已納入 |
| T16 | 註冊在其他 project 啟用之後被改變 | 提案已納入 |
| T17 | 送往服務的內容沒有依內容的把關 | 這版要做 |
| T18 | 服務不在線或變慢拖住排程 | 可以延後 |
| T19 | 跨 project 的內容在服務內混放 | 這版要做 |
| T20 | 撤回的過濾在混合檢索中失效 | 提案已納入 |
| T21 | 安全性撤回後實體資料仍在磁碟上 | 可以延後 |
| T22 | Access layer 以過寬的資料庫帳號讀衍生資料 | 這版要做 |
| T23 | Compose 回報的依據不完整，撤回排除不到 | 這版要做 |
| T24 | 服務型 Compose 一次收到整個 project | 這版要做 |
| T25 | 部件間引用透露已撤回項目的存在 | 這版要做 |
| T26 | 引用跨到取用方沒有 grant 的內容 | 這版要做 |

分類的數量：初稿為這版要做 10、可以延後 7、需求方已接受 2（共 19）；本版為提案已納入 7、這版要做 7、可以延後 8、需求方已接受 2（共 24）。變動：T9–T12、T15、T16 由「這版要做」改為「提案已納入」；新增 T20（提案已納入）、T21（可以延後）、T22–T24（這版要做）。2026-12-10 依 D178 新增 T25、T26（這版要做），共 26。

### T1 假冒服務

- **情境**：能控制註冊位址的人（服務主機被他人取得、位址被重新指派、或在 S3 的路徑上）回應平台的 `GET /manifest` 與 `POST /run`。`GET /manifest` 沒有驗證，所以他能照抄 version 與 build，通過 design 第 3 節的比對。
- **資產**：S3 的輸入內容；寫進衍生資料的輸出。
- **現有緩解**：無。version 與 build 的比對只偵測不一致，不證明身分。提案把身分驗證列為不在範圍內（proposal「Impact」末項；design Risks 第 2 項）。
- **剩餘風險**：該服務能收到的全部內容外流；假冒者的輸出以正常的 record 提交。
- **建議處置**：確定平台與服務之間的網路（第 5 節第 1 項）後再決定身分驗證的方式。
- **分類**：可以延後。依據：提案明列不在範圍內，且處置依賴網路拓撲這個 repo 外的事實。

### T2 假冒平台呼叫服務

- **情境**：任何連得到服務的人直接送 `POST /run`。請求的 `cfg` 由呼叫方提供，提示詞也在其中，所以服務會以擁有者的 `KMP_SVC_MODEL_KEY` 替他呼叫 model；`blobs` 由呼叫方提供，服務內的 plugin 會解析任意檔案。`GET /manifest` 交出 `defaults`（含提示詞）。
- **資產**：pipeline 提供者的 model 額度與費用；`defaults` 中的提示詞；服務主機本身。服務若自行加了快取或留存（T5），也包括其他 project 的內容。
- **現有緩解**：請求不含任何平台憑證，服務也不連回平台（design 第 1 節），所以拿不到平台內的資料。
- **剩餘風險**：服務被當成 model 的代理使用；檔案解析器的弱點暴露給整個網路。
- **建議處置**：與 T1 一起決定；在那之前，pipeline 提供者以主機的網路設定只讓平台連入（約定）。
- **分類**：可以延後。依據：同 T1；受害的是 pipeline 提供者的資源，不經過平台內的資料。

### T3 傳輸中被看到或竄改

- **情境**：S2–S4、S6 都是明文 HTTP。路徑上的人看到請求中的 record 與來源檔，或改寫回應的 `outputs`、`blobs`。
- **資產**：S3 的內容；衍生資料的正確性。
- **現有緩解**：無。blob 的 sha256 比對只確保名稱與內容一致，改寫者可以一起改名稱。平台現有的 OCR 與 embedding 呼叫（`KMP_OCR_URL`、`KMP_EMBED_URL`，見 `README.md`）也是明文 HTTP，所以這是平台目前的做法，不是新的退步。
- **剩餘風險**：內容外流；竄改的結果以正常 record 提交。
- **建議處置**：確認公司對內網明文傳送內容的規範（第 5 節第 2 項）後再定。D177 之後無法依等級只對部分內容加密，規範若要求加密，就是全部的 S2–S4、S6。
- **分類**：可以延後。依據：提案明列不在範圍內；與現有 OCR 呼叫同一個暴露面，在規範確認前沒有比較的基準。

### T4 服務把內容送往平台未核准的 model

- **情境**：pipeline 提供者把 `KMP_SVC_MODEL_URL` 指向任何 model，包括公司外的服務。
- **資產**：S3 的內容。
- **現有緩解**：只有送不送：服務只收啟用它的 project 的內容（D158 的啟用部分，待確認），是否接受該服務選用的 model 由 pipeline 提供者在啟用時決定（規劃者建議，待決，見 T17）。原本的「上限（D158）限制送進服務的等級」依 D177 取消。Manifest 的 `models` 只是宣告（design「D157 的後果」）。
- **剩餘風險**：內容離開平台，到平台不知道的第三方。D101 的 handling rules 依 D177 取消，服務與 gateway 都沒有依內容的檢查。
- **建議處置**：無新的處置。確認需求方知道「是否啟用」是唯一的控制點，且由 pipeline 提供者決定（T17）。
- **分類**：需求方已接受。依據：D157 原話「不管他怎麼使用哪些模型和方法」；D157 決策列記下的後果包含「服務內的呼叫平台看不到」。

### T5 服務留存、記錄或轉用收到的內容

- **情境**：服務（或它選用的 model 服務）把請求、來源檔、輸出寫進日誌、快取或其他用途。
- **資產**：S3 的內容；撤回的效力。
- **現有緩解**：無。design「D157 的後果」寫明「內容送進服務之後去了哪裡……由 pipeline 提供者負責」。
- **剩餘風險**：平台的撤回與安全性撤回清除（A1 1.6）到不了服務端的副本，這是架構圖第 5 節第 8 項「已經離開平台的內容收不回來」的延伸。
- **建議處置**：確認 D158 時，請需求方明確決定是否接受這一點；接受後改列「需求方已接受」，不接受則需要約定服務不得留存並由誰查核。
- **分類**：這版要做。依據：需求方接受的是「不管模型與方法」，沒有表示接受內容被留存；決定的成本只是確認 D158 時多問一句。

### T6 服務自填 `models`

- **情境**：服務回報任意字串作為 `models`，或沒呼叫 model 卻回報，讓 `origin: ocr`、`model` 的輸出通過 D133 的核對。
- **資產**：`producer.model` 的可信度；下游依 `origin` 決定信任程度的依據（D133）。
- **現有緩解**：無。design 第 4 節寫明「這是服務自己說的，平台不核對」。
- **剩餘風險**：追溯到不了 model 層；`origin` 的核對對服務只剩「有沒有填」。
- **建議處置**：無。
- **分類**：需求方已接受。依據：平台看不到服務內的 model 呼叫是 D157 的直接結果，D157 決策列明記「`producer.model` 改由服務自填、平台不核對」。

### T7 偽造或不更新版本與建置識別碼

- **情境**：pipeline 提供者設了固定的 `KMP_SVC_BUILD` 而換了程式，或回報與實際不符的 build。
- **資產**：`producer.plugin_version` 的可信度；「換建置即重跑」的保證。
- **現有緩解**：build 併入 plugin 版本與輸入指紋（design 第 3 節）；每次回應比對 version 與 build；健康檢查比對整份 manifest，manifest 變了標為 `changed`（design 第 9 節）。
- **剩餘風險**：全部是服務自報。程式換了而 build 沒換時，舊輸出仍被視為有效，record 記的建置是錯的（design Risks 第 4 項）。
- **建議處置**：在範本的說明中規定以映像檔部署時必須把映像的 digest 填入 `KMP_SVC_BUILD`（約定）。
- **分類**：可以延後。依據：沒有不靠服務自報的做法，屬約定；影響的是追溯與重跑，不是內容外流。

### T8 不實或惡意的 payload

- **情境**：服務產出捏造的文字或數字，或在 payload 中放入針對下游 model 或 agent 的指令（提示詞注入）。
- **資產**：衍生資料與發佈內容的正確性；下游 plugin 與 agent 的行為。
- **現有緩解**：出處不變量、交代不變量、`core/` type 的 schema、`native` 必須帶 locator（`pipeline._execute`）；warning 送審（A1 3.5）。
- **剩餘風險**：A1 3.3 的數字比對尚未實作（`pipeline.py` 的 `ponytail` 註記），且 Extract 本來就不適用。內建 plugin 讀來源檔時也有同樣的提示詞注入問題。
- **建議處置**：無新的處置；依靠審核疊加層。
- **分類**：可以延後。依據：與內建 plugin 的暴露相同，不是服務化帶來的新問題。

### T9 輸出 manifest 沒有宣告的 type

- **情境**：服務回傳的 Draft 的 type 不在 manifest 的 `output_types` 中，例如其他 plugin 的 type、或其他階段的階段內部 type。
- **資產**：依 type 推導的執行順序與循環檢查（A1 5.1 同階段串接）；階段內部 type 的隔離（D130）；Dagster 上的上下游。
- **現有緩解**：提案已納入（design 第 11 節、tasks 2.8）：服務型 plugin 輸出的 type 不在 `output_types` 內時，該筆不提交，記 error `undeclared_output_type`，其餘照常。已實作的 `pipeline._execute` 不做這個比對；非 `core/` 的 type 在 type registry 實作前不驗證（A1 2.3）。
- **剩餘風險**：實作前，註冊時的循環檢查與 `_check_internal` 只看 manifest，實際輸出可以繞過。內建 plugin 不做這項檢查（design 第 11 節刻意如此）。
- **建議處置**：照提案實作。
- **分類**：提案已納入。

### T10 `within` 指到上游範圍之外

- **情境**：服務在 support 的 `within` 填入上游 record 範圍以外的位置，使 `lineage.locators` 指向來源中與內容無關的地方。
- **資產**：出處的正確性（A1 1.3 `within`：「只能縮小」）。
- **現有緩解**：提案已納入（design 第 11 節、tasks 2.9）：`within` 的 region 與 range 須在上游 locator 的範圍內，不符的 support 移除並記 warning `within_out_of_range`，移除後沒有 support 時記 `empty_support`、不提交。已實作的 `pipeline._locators` 仍不檢查（程式註記寫明「plugin 來自不受信任的來源時要加」）。
- **剩餘風險**：實作前，使用者看到的出處可被誤導。只對服務型 plugin 檢查。
- **建議處置**：照提案實作。
- **分類**：提案已納入。

### T11 過大的回應

- **情境**：服務回傳極大的 `outputs` 或 `blobs`，或回應不結束。
- **資產**：平台行程的記憶體；同一個行程內其他處理單位（`driver.run_pipeline` 之下）。
- **現有緩解**：讀取逾時（design 第 7 節，預設 600 秒）。提案已納入（design 第 1、6 節、tasks 2.10）：回應大小上限，平台常數，先定 64 MB；讀到上限即停止，該單位記為失敗（`response_too_large`），不提交。
- **剩餘風險**：64 MB 是暫定值，要等 tasks 3.2、3.5 量到實際大小再調；請求一側沒有上限，`unit_of_work: project` 的請求大小與 project 成正比（T24）。
- **建議處置**：照提案實作；量測後確認上限。
- **分類**：提案已納入。

### T12 塞進 blob 的內容

- **情境**：服務在回應的 `blobs` 放入名稱正確但沒有任何輸出引用的檔案，或放入針對下游解析器（影像解碼、PDF 解析）設計的檔案。
- **資產**：該 project 的儲存空間；下游內建 plugin 與平台 OCR 服務的行程。
- **現有緩解**：提案已納入（design 第 2 節、spec「未被引用的 blob」、tasks 2.2）：只存被本次輸出 payload 的 `asset` 引用的 blob，未被引用的丟棄；被引用的重算 sha256，名稱不符時這次的輸出全部不提交（`blob_name_mismatch`）。blob 在回應內，受 T11 的大小上限限制。blob 存在該 project 自己的儲存，不跨 project。
- **剩餘風險**：惡意檔案的風險與使用者上傳惡意文件相同。
- **建議處置**：照提案實作。
- **分類**：提案已納入。

### T13 搶名稱、名稱看似平台的 plugin

- **情境**：先註冊者取得一個名稱；或以 `core.` 開頭的名稱註冊，在 Dagster 介面與 record 的 `producer.plugin` 上看似平台的 plugin。
- **資產**：審核者與內容負責人判斷來源的依據。
- **現有緩解**：名稱不得與內建 plugin 相同，`.` 換成 `_` 後不得撞名（design 第 8 節第 2 步）。
- **剩餘風險**：A1 2.1 只保留 type 的 `core/` namespace，plugin 名稱的 `core.` 沒有保留。
- **建議處置**：服務的名稱不得以 `core.` 開頭。
- **分類**：可以延後。依據：只影響辨識，不改變內容流向；內容流向由 D158 的啟用控制。

### T14 註冊到別人的 project

- **情境**：註冊時 `--project` 填了別人的 data project。依 D158，服務在註冊它的 project 預設啟用，所以那個 project 的待處理內容從下一次 sensor 起就送往這個服務。
- **資產**：被填入的 project 的全部內容。
- **現有緩解**：無。只記 `by`，不檢查權限；control plane 沒有負責人欄位（design Open Questions 第 2 項；proposal「Impact」末項）。註冊只能經 `kmp_dagster register` 或 `pipeline.register_service`，需要平台資料庫的連線，所以實際能註冊的人限於持有平台設定的人。
- **剩餘風險**：誤填或刻意填錯時，內容立即外送，且沒有人被告知。
- **建議處置**：約定註冊只由平台團隊執行，執行前確認申請人是該 project 的負責人。
- **分類**：這版要做。依據：預設啟用讓錯誤立即生效；處置是約定，不需要新機制。

### T15 註冊位址指向內部其他服務（SSRF）

- **情境**：註冊的 url 指向平台網段內的其他服務（gateway、OCR、embedding、儲存的 HTTP 介面，或其他團隊的內部服務）。平台在註冊與每 60 秒的健康檢查時對它送 `GET /manifest`，在執行時送 `POST /run`，請求本文是 S3 的內容。
- **資產**：S3 的內容（送到一個會記錄請求的內部服務即外流）；內部服務的可用性。
- **現有緩解**：請求不帶任何憑證（design 第 1 節），所以無法借平台的身分操作內部服務。`GET /manifest` 的回應必須通過 manifest 檢查才會註冊成功。提案已納入（design 第 6、8 節、tasks 2.11）：註冊、健康檢查、`POST /run` 一律不跟隨轉址（註冊時 3xx 即拒絕，執行時 3xx 記 `unexpected_status`）；url 的主機（解析後的位址）與埠和平台自己的端點（`KMP_GATEWAY_URL`、`KMP_OCR_URL`、`KMP_EMBED_URL`、PostgreSQL、MinIO、Milvus、Dagster 的介面）相同時拒絕註冊。
- **剩餘風險**：拒絕清單只含平台自己的端點；指向平台網段內其他團隊的服務、或一個轉送請求的代理（不是 3xx 轉址）仍可註冊，只要它回應合法的 manifest。是否需要白名單取決於網路拓撲（第 5 節第 1 項）。註冊時解析的位址與之後實際連線的位址可能不同（DNS 改變），提案沒有說每次連線是否重新比對。
- **建議處置**：照提案實作；網路拓撲確定後再決定是否改成允許清單。
- **分類**：提案已納入。剩下的部分依賴 repo 外的事實，與 T1 一起處理。

### T16 註冊在其他 project 啟用之後被改變

- **情境**：project B 依服務當時的 url 啟用了它，之後：(1) 註冊的 project 以同一個名稱重新註冊，換了 url（design 第 8 節「同一個名稱由同一個 project 再註冊即為更新」）；或 (2) 服務被移除後，有人以同一個名稱重新註冊。B 的設定 `{<名稱>: {enabled: true}}` 仍在，`profile.effective` 依名稱取值，所以 B 的內容送往新的位址。
- **資產**：B 的內容；D158「由內容的 owner 決定」的前提。
- **現有緩解**：提案已納入（design 第 8 節、tasks 2.6、2.7）：名稱全平台唯一，其他 project 以同名註冊被拒（`name_taken`）；已有其他 project 啟用時，改 `url` 的重新註冊被拒（`consent_required`，列出已啟用的 project；提案原本也擋調高 `max_classification`，依 D177 取消）；`remove_service` 在同一個交易內把這個名稱從每個 project 的現行設定刪除（各存一個新版本），所以之後同名的新服務在其他 project 從「不啟用」開始。與初稿建議的「移除過的名稱不得再註冊」不同，提案以清掉啟用達到同樣的效果。
- **剩餘風險**：B 仍不會被告知（責任表第 3 節第 5 項）。只換建置不算重新註冊，服務的程式可以在不改 url 的情況下完全換掉（T7）。
- **建議處置**：照提案實作。
- **分類**：提案已納入。

### T17 送往服務的內容沒有依內容的把關

- **情境**：D177 之後平台不依機密等級管控，原本的等級上限（D158 的 `max_classification`）取消（解讀，待確認）。平台決定送不送只看該 project 是否啟用這個服務（D158 的啟用部分，待確認），不看內容是什麼：(1) D158 的啟用部分未被採用時，服務一註冊就對所有 project 生效；(2) 某個 project 啟用了一個服務，之後上傳的任何文件都會送進去，包括 pipeline 提供者當初沒有想到的文件；(3) 服務的實際環境（T4、T5、T19）是否適合處理這些內容，沒有人查核。
- **資產**：送進服務的內容。
- **現有緩解**：啟用是 project 層級的明確動作，設定版本記下 `by` 與時間（D122，已實作）；預設只對註冊的 project 啟用（D158 的啟用部分，提案）。原有的「請求中最高等級高於上限時不送」（design 第 8 節、tasks 2.12）依 D177 不再是緩解。
- **剩餘風險**：同一個 project 內無法讓部分文件不送進某個服務；要分開只能拆成不同的資料管理 project（待決：`design-notes.html` 第 12 節「D177 後續：同一 project 內不同開放範圍」）。啟用者是否有權決定，平台不檢查（沒有負責人欄位）。
- **建議處置**：**待決**（`design-notes.html` 第 12 節「D177 後續：送往服務與外部 model 的把關」）：內容送到 plugin 服務（以及服務再送往的外部 model）由誰把關。規劃者建議：由內容所屬 project 的 pipeline 提供者在為 project 啟用某個服務時決定，啟用即代表接受該服務的環境、model 選擇與資料保存方式；確認 D158 的啟用部分時一併請需求方決定。
- **分類**：這版要做。依據：D157 之後「送給誰」是平台唯一的內容控制點，D177 又拿掉了依內容的判斷，剩下的是需求方的決定。

### T18 服務不在線或變慢拖住排程

- **情境**：(1) 服務掛住（接受連線但不回應）時，已排進 Dagster 佇列的執行每個都等滿逾時（預設 600 秒），而 `deploy/dagster/dagster.yaml` 的同時執行數只有 2（run-on-dagster design 第 9 點），其他 project 的內建 plugin 也排在後面；逾時記為失敗（host-plugin-services design 第 6 節），這些單位不會自動重跑。(2) 某份輸入使服務崩潰而由主機立刻重啟，健康檢查從沒看到它不在線。(3) 在 `driver.run_pipeline` 之下，`ServiceUnavailable` 由 `run_units` 在其他單位提交後丟出，整輪迴圈中止。
- **資產**：所有 project 的處理進度。
- **現有緩解**：提案已納入（host-plugin-services design 第 6、9 節；run-on-dagster design 第 4、5 點）：健康檢查每 60 秒、`GET /manifest` 逾時 5 秒，掛住的服務會變成 `down`，觸發 sensor 不再為它送新的執行；連不上（連線被拒、連線逾時、回應讀完前中斷、502–504）時不提交，代理同時把服務設為 `down`，健康檢查再看到在線時 `up_since` 改變、run key 隨之改變，每個未提交的單位自動再觸發一次，所以 (2) 也接得起來；同一單位以同一指紋連不上滿 3 次記為失敗，不會無限重試。服務有回應但回應無效（無法解析、超過大小上限、其他非 200）改為記為失敗，不再停在「不提交、也不再觸發」的狀態。
- **剩餘風險**：一個服務的問題影響其他 project；(1) 的逾時單位與連不上滿 3 次的單位要人在介面上一格一格重跑；(3) 不變。
- **建議處置**：以 Dagster 既有的依標籤限制同時執行數，把服務型 plugin 的執行與內建 plugin 分開；註冊時依服務實際的耗時設定逾時。
- **分類**：可以延後。依據：影響可用性不影響機密性；pilot 只有少數服務；同時呼叫數上限已被提案列為不在範圍內，是否以標籤另設上限待需求方確認（run-on-dagster design 第 9 點）。有第二個 project 的服務上線前應先做。

### T19 跨 project 的內容在服務內混放

- **情境**：project B 啟用了 A 註冊的服務。服務在同一個行程、同一份日誌、同一個 model 帳號下處理 A 與 B 的內容。`POST /run` 的請求沒有獨立的 project 欄位（design 第 1 節「不傳 project 名稱」），但請求中每筆 `inputs` 與 `prev` 都是完整的 record，帶有 `acl.project`（A1 1.4；`pipeline.upload` 寫入、下游由框架沿用），所以服務**做得到**依 project 分開存放；分不分開、怎麼分，由 pipeline 提供者自行決定，平台無從檢查。服務若加了快取而不以 `acl.project` 區分，可能把 A 的內容放進 B 的輸出或 `checks` 的 `detail`。
- **資產**：D73、D106「資料端的儲存不混放」；B 的內容。附帶：服務因此得知每筆輸入所屬 project 的名稱。
- **現有緩解**：平台端仍分開：回應存進該 project 自己的儲存，lineage 由平台計算。D158（待確認）預設只對註冊的 project 啟用，B 要明確啟用才會送出。
- **剩餘風險**：服務端是否分開只能靠約定，平台看不到，也無法撤回。舊版本節寫「服務即使想分開也做不到」，對照提案後更正為「做得到，但不由平台強制」：風險的性質從協定限制變成 pipeline 提供者的責任（[responsibilities.md](responsibilities.md)「服務內的資料去向與保存」）。原「現有緩解」中「classification 由平台計算」一項，依 D177 不再列為緩解。
- **建議處置**：確認 D158 時請需求方決定：其他 project 啟用別人的服務，是否即代表接受內容在服務內與其他 project 混放；若不接受，把「服務以 `acl.project` 分開存放與快取」列為範本的預設行為與 pipeline 提供者的約定。
- **分類**：這版要做。依據：D73 是已確認的 one-way door，D157 沒有涵蓋儲存；啟用他人服務是 D158 新開的路徑，上線前要有決定。

### T20 撤回的過濾在混合檢索中失效

- **情境**：Access layer 在 Milvus 以 `not ARRAY_CONTAINS_ANY(lineage_ids, [...])` 排除已撤回的資料（define-artifact-formats design 第 5 節）。官方文件沒有寫這個否定能否用於 `hybrid_search` 的 `AnnSearchRequest`；不行而沒有發現時，已撤回的內容仍從混合檢索回傳。
- **資產**：已撤回的內容；撤回「立即及於所有版本」的保證（D163）。
- **現有緩解**：提案已納入（tasks 2.1）：實作前先確認 v2.6.27 的行為。
- **剩餘風險**：確認結果不行時，提案沒有寫替代做法。
- **建議處置**：照 tasks 2.1 檢驗；不行時改為在程式中排除，並在檢驗結果中記下。
- **分類**：提案已納入。

### T21 安全性撤回後實體資料仍在磁碟上

- **情境**：`artifact.erase` 從每個版本刪除受影響的資料（define-artifact-formats design 第 5 節）。Milvus 的刪除是邏輯刪除，實體資料在背景 compaction 時才清掉（design 引用的是 2022 年針對 2.0 的說明，目前版本未確認）。
- **資產**：A1 1.6 安全性撤回「須清除 payload」的保證。
- **現有緩解**：查詢經 access layer，已撤回的資料不會被回傳（T20 成立時）。提案已納入量測（tasks 6.2），必要時從快照重建 collection（design Risks）。
- **剩餘風險**：能直接讀 Milvus 資料檔的人在 compaction 前仍讀得到。
- **建議處置**：照 tasks 6.2 量測後決定。
- **分類**：可以延後。依據：處置依賴量測結果；查詢路徑已經排除，暴露限於能直接存取儲存的人。

### T22 Access layer 以過寬的資料庫帳號讀衍生資料

- **情境**：撤回的過濾要讀 `dp_<key>.records` 中已撤回的 id（第 2.3 節 F3；原本另讀來源目前的 classification，依 D177 取消）。D116 記下 schema 只是邏輯分隔、同一個資料庫帳號讀得到全部 schema。Access layer 若沿用平台現在的帳號，就能讀到所有 project 未審核、未發佈的 record。
- **資產**：未發佈的內容；架構圖第 5 節第 5 項「access layer 不越過發佈邊界」。
- **現有緩解**：無。提案只規定 access layer 讀哪些欄位，沒有規定用什麼權限讀。
- **剩餘風險**：Access layer 是面對所有取用方的元件，它的缺陷可讀出整個資料端。
- **建議處置**：Access layer 用只能讀撤回狀態（id、state）與各版本 serving 位置的資料庫角色；或由 Pipeline 服務在撤回時把已撤回的 id 寫到 access layer 可讀的位置。
- **分類**：這版要做。依據：實作 F3 時就碰得到；處置是一個唯讀角色或一張表，且要在決定 D116 的帳號設計前講清楚。

### T23 Compose 回報的依據不完整，撤回排除不到

- **情境**：每筆資料的 `lineage_ids` 是沿 support 走到的上游 id（define-artifact-formats design 第 4 節）。Compose 由 pipeline 提供者撰寫（D164），出處不變量只檢查 support 在輸入內、不為空，不檢查是否完整。Compose 把甲文件的內容寫進一筆只引用乙文件的資料（例如合併成一個 graph 節點的 `props` 或一張 RDB 寬表的欄），撤回甲時這筆資料仍可見。
- **資產**：撤回的效力；這筆資料的出處正確性。
- **現有緩解**：出處不變量（已實作）。同一個 `key` 可有多筆節點、各自帶 lineage，不合併 `props`（D167），平台本身不會造成混合。
- **剩餘風險**：撤回的正確性取決於 pipeline 提供者的 Compose；服務型 composer 時平台連程式都看不到。
- **建議處置**：請需求方確認：撤回的正確性依賴 pipeline 提供者的 Compose 如實回報依據，由 pipeline 提供者負責（與 D164 一併記下）。
- **分類**：這版要做。依據：平台無法機械檢查完整性；決定的成本是一句確認。

### T24 服務型 Compose 一次收到整個 project

- **情境**：Compose 是 `unit_of_work: project`。服務型 composer 的一次 `POST /run` 帶整個 project 的 reviewed view 與上次的全部輸出（`prev`）（define-artifact-formats design 第 12 節）。
- **資產**：整個 project 的內容。
- **現有緩解**：只有送不送：該 project 沒有啟用這個服務就不送（D158 的啟用部分，待確認）。原本的「等級上限以整個請求的最高者判斷」依 D177 取消，現在沒有任何依內容擋下整個單位的機制。提案已納入量測請求大小（host-plugin-services tasks 3.5）。
- **剩餘風險**：T5、T19 的暴露從一份文件擴大到整個 project；請求沒有大小上限。
- **建議處置**：確認 D158 的啟用部分時一併說明：為 project 啟用一個服務型 Compose，等於把整個 project 交給它，由 pipeline 提供者決定（T17 的規劃者建議）。
- **分類**：這版要做。依據：併入 D158 的確認，不需要新機制。

### T25 部件間引用透露已撤回項目的存在

- **情境**：一筆看得到的項目帶 `refs` 指向另一個部件的鍵（例如 `communities` 的摘要指向 `entities` 的節點 `tool:T-01`）。目標的來源被撤回後，目標本身依 `lineage_ids` 被排除（D163），但引用方的來源沒被撤回、仍看得到；若 `refs` 照原樣回傳，取用方從鍵就知道被撤回的項目曾經存在，鍵本身也可能就是內容。`follow` 沿這個引用查時若回「找不到」以外的訊息，也會透露。
- **資產**：撤回「立即及於所有版本」的效力（D163）；被撤回項目的存在與它的鍵。
- **現有緩解**：無（D178 尚未實作，草案未寫進提案）。發佈時的引用檢查只保證發佈當下目標存在，不處理之後的撤回。Graph 部件內的邊已有同樣的規則：一條邊只在另一端看得到時才回傳（D168，提案）。
- **剩餘風險**：引用方的內容（例如摘要文字）若直接寫著被撤回項目的內容，過濾 `refs` 也擋不到，這與 T23 相同，由 pipeline 提供者的 Compose 負責。
- **建議處置**：草案 Q9 (a)：取用時把目標全部看不到的引用從回傳的 `refs` 拿掉；`follow` 對看不到的目標回空結果，與不存在無法區分。在 `define-artifact-formats` 改寫時寫進 design 5 與 spec「撤回的套用條件」，並加一個檢驗（撤回目標後引用方的 `refs` 不含該鍵）。
- **分類**：這版要做。依據：一實作引用就碰得到；處置是查詢時的一個過濾，待 Q9 確認。

### T26 引用跨到取用方沒有 grant 的內容

- **情境**：Grant 只到成品（D178 第 (2) 點，已確認）。若允許一份成品的部件引用另一份成品的部件，有 A 的 grant、沒有 B 的 grant 的取用方從 A 的 `refs` 看到 B 的鍵，`follow` 若不重新檢查 B 的 grant 就讀得到 B。兩份成品各自發佈時（Q5 選 (ii)），引用也可能指向另一個時點的內容。
- **資產**：B 的內容與存在（「不透露未上目錄的成品存在」，A1 7.3 第 3 點）。
- **現有緩解**：無（尚未實作）。草案 Q10 (a) 不允許跨成品引用，發佈時的引用檢查只在同一份成品的本次宣告中找目標，跨成品的引用會讓整次發佈被拒。
- **剩餘風險**：同一批紀錄可被兩份成品的部件各自選到（Q7，草案）；這不是引用，各自依自己的 grant 讀取，不受影響。
- **建議處置**：確認 Q10 (a)；`follow` 只在請求的那一份成品內解析，走完整的把關（`access-four-formats` design 5）。
- **分類**：這版要做。依據：處置是發佈檢查的範圍與 `follow` 的範圍各一條規則，待 Q10 確認。

### D177 之後的緩解歸類

原本的緩解含機密等級、或文字以等級為前提的威脅，在 D177（解讀，待確認）之後靠什麼緩解。「pipeline 提供者決定」指內容所屬 project 的 pipeline 提供者在為 project 啟用某個服務時決定（規劃者建議，待決：`design-notes.html` 第 12 節「D177 後續：送往服務與外部 model 的把關」）。

| # | 原本靠等級的部分 | 現在的歸類 |
|---|---|---|
| T3 | 依等級決定哪些內容須加密傳送 | 待決：依網路拓撲與公司規範（第 5 節第 1、2 項）；決定前為殘餘風險 |
| T4 | 上限限制送進服務的等級 | pipeline 提供者決定（啟用即接受服務的 model 選擇）；其餘為需求方已接受的殘餘風險（D157） |
| T16 | 擋下「調高上限」的重新註冊 | 等級部分已不存在；改 url 仍由提案擋下，B 是否繼續用由 pipeline 提供者決定 |
| T17 | 原本以等級上限擋下不該送的內容 | 待決（`design-notes.html` 第 12 節「D177 後續：送往服務與外部 model 的把關」）；規劃者建議由 pipeline 提供者決定 |
| T19 | 「classification 由平台計算」 | pipeline 提供者決定（啟用是否等於接受混放，待需求方決定）；服務端為殘餘風險 |
| T22 | 讀來源目前的 classification | 等級部分已不存在；帳號權限待決（D116） |
| T23 | Compose 依據不完整時等級算錯 | 等級部分已不存在；撤回的部分為殘餘風險，由 pipeline 提供者負責（待確認） |
| T24 | 有一份高於上限就整個單位不送 | pipeline 提供者決定（啟用服務型 Compose 即交出整個 project）；沒有依內容擋下的機制，為殘餘風險 |
| — | 取用方取用（資料流 7、8；第 2.3 節 F4） | grant：誰能取用只由 pipeline 提供者簽核的 grant 決定（D177），不再另以等級限制 |

## 4. 既有保證對服務型 plugin 不再成立

「內建」欄說明對 `plugins/` 下、在平台行程內執行的 plugin 是否仍成立（D160）。

| 既有保證 | 出處 | 服務型 plugin | 內建 plugin |
|---|---|---|---|
| Plugin 不得存取網路、檔案系統、資料庫，由環境強制 | A1 5.2「Plugin 不得」段；D74；D115 | 不成立：服務在擁有者的環境，平台無法強制（D156 的代價） | 不由環境強制：在平台行程內執行。2026-12-09 起隔離不再是設計目標，改靠平台團隊審核內建 plugin 的程式 |
| Model 與 OCR 呼叫一律經 gateway，計量、audit、記錄送出的內容 | A1 5.2 handle 表；D69；D107；驗收測試 7 | 不成立（D157） | 成立：計量已有（`control.gateway_log`）；依 project 的內容紀錄屬 M2，尚未實作（`gateway.py` 開頭） |
| 未列在 manifest `models` 的 model 與引擎由 gateway 拒絕 | A1 5.1；A1 5.2 `ctx.ocr.*` | 不成立：只是宣告 | 成立（`gateway.call`、`gateway._recognize`） |
| 呼叫結果以 project 為界快取；強制重跑不讀快取 | A1 5.2「呼叫結果的快取」；D125 | 不成立：重跑只是再呼叫一次服務 | 成立 |
| `producer.model` 由 gateway 回報，plugin 不得自填；`origin` 核對 | A1 1.5 第 3 點；D133 | 不成立：服務自填（T6） | 成立 |
| Handling rules 在 gateway 有檢查點 | A1 1.4 第 5 點；D101 | 不適用：依等級的處理規則依 D177 取消（解讀，待確認）；S5 本來就不經 gateway | 不適用：同左（規則表原本就是空的） |
| 對外呼叫的平行度由框架限制 | A1 5.2 `ctx.map`；D151 | 不成立：服務內由擁有者決定（run-on-dagster design 第 9 點） | 成立 |
| 資料端的儲存不混放兩個 project 的內容 | A1 1.4 第 1 點；D73；D106 | 平台端成立；服務端不由平台保證（T19） | 成立 |
| 撤回與安全性撤回清除使內容不可見 | A1 1.6 | 平台內成立；已送入服務的副本不受影響（T5） | 成立；已送往 model 服務的內容同樣不受影響（架構圖第 5 節第 8 項） |
| Plugin 不得保存跨次呼叫的狀態 | A1 5.2「Plugin 不得」段 | 不成立：只能靠約定 | 靠約定與平台團隊的審核 |
| Plugin 的程式由平台團隊審核後才能換部件 | D122「換部件屬寫程式，須平台團隊審核」 | 不成立：負責人註冊服務即可取代選用的內建 plugin（tasks 3.2 的做法） | 成立 |
| 介面為函式簽名 | D97 | 對 plugin 作者成立；平台與服務之間另有行程間協定（D156） | 成立 |
| `ctx.blob.read` 只讀本次輸入的來源副本或 asset，並記入實際輸入集合 | A1 5.2；D87 | 成立，且更窄：只讀請求帶的 blob（design 第 2 節） | 成立（任何 `assets/*`） |
| id、lineage、acl 由框架填寫 | A1 1.1、1.4、5.3 | 成立：在平台端計算 | 成立。classification 依 D177 不再由框架計算（解讀，待確認；現行程式仍計算，架構圖 README G11） |
| Dagster 不保存內容 | D112 | 成立；服務端的日誌不在 Dagster | 成立 |

## 5. 需要確認的事實

以下無法從 repo 確認，本文沒有假設答案。

1. 平台與各服務之間的網路拓撲：服務是否都在公司內網、是否與平台同網段、是否可能在內部主機之外（design Open Questions 第 3 項）。T1–T3、T15 的嚴重度取決於此。
2. 公司對內網明文傳送內容、以及內容送往公司外服務的規範。T3、T4、T17 的處置取決於此；D177 之後平台不分等級，規範只能整體套用。
3. 公司是否有強制的機密分級政策（例如文件上必須帶等級標示）。有的話，平台是否仍須保存並顯示 `classification` 標籤（D177 待確認點 (d)）；平台不據以管控。原本的「各等級可以送往哪些環境的定義」依 D177 不再需要。
4. 註冊指令實際由誰執行：平台團隊代為執行，或交給 pipeline 提供者（需要給他平台資料庫的連線設定）。T14 的處置以前者為前提。
5. pipeline 提供者與內容所屬 project 的負責人能否使用 Dagster 的介面。健康檢查只寫在 sensor 紀錄中（run-on-dagster design 第 5 點），看不到就不會被發現。
6. 服務所在的主機能否連到平台的儲存（PostgreSQL、MinIO）與 gateway。`deploy/compose.yaml` 只綁本機，是開發用設定，正式環境未知。
7. 平台的 OCR 服務（`deploy/ocr/`）是否開放給服務直接使用。它的說明寫「只由平台的 gateway 呼叫」，tasks 3.2 則讓服務直接呼叫它；若開放，它的容量與紀錄由誰負責。
8. 需求方是否接受 T5（服務留存內容）與 T19（服務內混放）。
9. Milvus 的 `not ARRAY_CONTAINS_ANY` 能否用於 `hybrid_search`（T20；define-artifact-formats tasks 2.1）。
10. Milvus v2.6.27 刪除後多久實際清除（T21；tasks 6.2）。
11. 正式環境的資料庫帳號與角色如何劃分（D116 待 M2 決定）。T22 的處置取決於此。
