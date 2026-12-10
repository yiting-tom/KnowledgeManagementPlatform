## Context

已確認（D174，2026-12-09）：

| 項目 | 需求方原話 |
|---|---|
| 要有這個容器；位置與 access layer 並列；用途是取用的用量與未來分析 | 「要增加一個container 類似access layer位置 但專門記錄access狀況 以供access用量與未來分析」 |
| 只記一份，不與 audit 並行；這一版只做記錄 | 「那不用了 只要記錄就好可能未來可以在這裡做一個cache」（規劃者的解讀：取用只記一份，access layer 不再寫 `control.audit`，`control.audit` 留給 control plane 自己的管理操作；需求方 2026-12-09 回覆「都沒問題」，已確認） |
| 記錄查詢內容（查詢文字、條件值） | 「要」 |
| 存在 RDB | 「RDB」 |

現有程式：

- `access.query` 在算完結果後呼叫 `control.audit(principal, access_project, on_behalf_of, "query", status, item_ids)`；`access.trace` 記 `"trace"`。兩者是 `control.audit` 僅有的寫入者。
- `control.audit` 是同步 `insert`；失敗時例外往上丟，查詢不回傳。所以現在的 audit 等於「寫不進去就取用失敗」。
- `control.gateway_log` 是另一份紀錄（每次 model 呼叫一筆：project、model、cached，不記內容），與本 change 無關，不動。
- `trace` 只讀發佈的 lineage，不讀 audit（D109），不受影響。

D178（2026-12-10，已確認方向）之後，一個 artifact 由若干成品部件組成，一次 `search` 可查多個部件，同一筆紀錄可以出現在兩個部件或兩個 artifact（Q7，提案）。下表的 `resolved` 與 `items` 依此改寫（提案，待需求方確認）；原本記「格式」，現在記部件名與型別。

「未來分析」的內容需求方沒說；本 change 只記欄位，不為分析加任何機制。

## Goals / Non-Goals

**Goals:**
- 每次 access layer 呼叫都在取用紀錄容器留一筆，涵蓋原 audit 的欄位，加上用量所需的筆數、大小、耗時與查詢內容。
- Access layer 不再寫 `control.audit`。

**Non-Goals:**
- 統計、分析、報表、讀取介面。
- Cache。需求方提到「未來可以在這裡做一個cache」，只記為方向：既然記了查詢內容，日後做 cache 所需的資料已在這裡；但回傳快取的結果會與「收緊立即生效」（D79、D163）及「每次請求即時查 grant」（D94）衝突，留待日後。這一版不設計、不為它加欄位。
- 讀取權限、保留期限（仍待需求方決定，D175 第（6）項）。
- 另立資料庫帳號（部署設定）。

## Decisions

### 1. 容器的形態：資料儲存，不另起服務（D175 第（1）項，已確認）

選項：(a) PostgreSQL 中的一個 schema，access layer 直接寫入；(b) 另起一個服務行程，access layer 把紀錄送給它，由它寫入。

建議 (a)，需求方 2026-12-09 回覆「都沒問題」，已確認。這一版只做記錄；(b) 只多一跳網路與一個必須同時存活的元件（第 4 點選「寫不進去就失敗」時，它停機即 access layer 停機）。C4 的資料庫本身就是一個容器。日後要做 cache 或讀取介面時再拆成服務。

### 2. 每筆記什麼（D175 第（3）項，已確認）

表 `access_log.records`，每次呼叫一列，只追加：

| 欄 | 型別 | 內容 | 為何要 |
|---|---|---|---|
| `seq` | `bigserial` | 主鍵 | 順序 |
| `at` | `timestamptz` | 呼叫時間 | 用量依時間 |
| `principal` | `text` | 呼叫者（人或 agent） | 原 audit 欄位；用量依消費端 |
| `access_project` | `text` | 調取 project | 原 audit 欄位；計量單位（D70） |
| `on_behalf_of` | `text` | 被代表的人，沒有時為 null | 原 audit 欄位（D103） |
| `operation` | `text` | `query`（日後 `query.<op>`）、`discover`、`trace` | 用量依操作 |
| `artifacts` | `jsonb` | 請求的 artifact 參照，原樣（含 `@version`） | 用量依 artifact |
| `resolved` | `jsonb` | 解析到的 `[{name, version, part, type}…]`，每個實際查到的成品部件一項（原為 `{name, version, format}`，D178 之後改寫，提案）；未通過 grant 時為空 | 版本會移動，當下不記就查不回；部件與型別供依部件、依型別統計 |
| `request` | `jsonb` | 請求本身，原樣：查詢文字、條件值、`top_k` 等；`trace` 為 `{"item_id": …}` | 需求方要求記錄查詢內容 |
| `status` | `text` | `ok`、`no_grant`、`not_found`，日後 `access-four-formats` 的其他值 | 原 audit 欄位 |
| `items` | `jsonb` | 回傳項目的 `item_id` 陣列；`resolved` 不只一項時（例如 `search` 一次查多個部件）改記 `[{artifact, part, item_id}…]`（D178 之後，提案，Q7） | 原 audit 欄位；事後以 `trace` 追回內容。同一個 `item_id` 可在兩個部件或兩個 artifact，只記 id 分不出來源 |
| `item_count` | `int` | 回傳筆數 | 用量；查無結果的次數 |
| `bytes` | `int` | 回應序列化後的位元組數 | 用量 |
| `duration_ms` | `int` | 耗時 | 用量 |

不記：

- **回傳的內容本身**（D175 第（5）項，已確認）。選項：(a) 不記；(b) 記。建議 (a)，需求方 2026-12-09 回覆「都沒問題」，已確認：內容一記就成為不受撤回影響的副本（D79、A1 1.6 的安全性撤回清除不到這裡），且各資料管理 project 的內容共存於一張表，違反 D73。有 `items` 已可事後以 `trace` 追回出處。
- 回應的錯誤文字（`access-four-formats` 的 `error` 可能含欄名）、憑證與 token。
- 回傳項目的等級分布（原 `classifications` 欄位）：已移除（D177，2026-12-09：平台不再處理機密等級，存取只靠 grant；移除這個欄位是 D177 的解讀，待確認）。

記了查詢內容的後果：查詢文字與條件值可能含機密內容與人名，且一張表記著各調取 project 對各資料管理 project 的查詢。D73 管的是資料管理 project 的內容，查詢由呼叫者寫，但條件值可能抄自內容；是否視同混放待需求方確認。紀錄本身因此帶有機密與個人資訊的性質，讀取權限與保留期限見 Open Questions。

### 3. 放在哪個 schema（D175 第（2）項，已確認）

選項：(a) 放進 `control`；(b) 另立 `access_log`。

建議 (b)，需求方 2026-12-09 回覆「都沒問題」，已確認。`control` 由 control plane 與 pipeline 服務讀寫，而紀錄含查詢內容；另立 schema 才能日後以不同帳號隔開讀者（D116 記下目前同一個資料庫帳號讀得到全部 schema，這一版不改帳號）。這也與 `dp_<key>` 一種讀者一個 schema 的慣例一致。

### 4. 寫入方式與失敗時的行為（D175 第（4）項，已確認）

寫入方式：access layer 在回傳之前同步 `insert` 一列，與現在的 `control.audit` 相同位置；耗時從進入函式算到寫入之前。

選項：(a) 寫不進去時該次取用失敗、不回傳（與現在的 audit 相同）；(b) 照常回應，只在日誌記下失敗。

建議 (a)，需求方 2026-12-09 回覆「都沒問題」，已確認。取用只記這一份（D174），(b) 之下會有沒有紀錄的取用，2.3 的「audit 不可關閉」不成立。代價是資料庫寫不進去時 access layer 全部失敗——與現在相同，且紀錄與 serving store 的 RDB 在同一個 PostgreSQL，資料庫停機時取用本來就受影響。

### 5. `control.audit` 的去留

表保留，不刪不改；access layer 不再寫入。D18 的成員異動 audit 屬 control plane，日後實作時寫在這裡，不受本 change 影響。

## Risks / Trade-offs

- [分工解讀錯誤：需求方其實要 audit 與取用紀錄並存] → 回復只要讓 access layer 同時寫兩處；`control.audit` 表沒有刪。（需求方 2026-12-09 已確認解讀正確，此風險已排除，保留作為紀錄。）
- [紀錄含查詢內容，任何讀得到 `access_log` 的帳號都看得到] → 這一版與其他 schema 同一個帳號；讀取權限待需求方確認後以帳號隔開。
- [每次取用多記 `request`，表增長快] → 保留期限待確認；這一版不清除。
- [寫不進去即取用失敗] → 與現況相同。
- [「只能 insert 的帳號」本版不成立（2026-12-09 加註）] D175 (1) 與 A1 7.3 第 6 點寫「access layer 以只能 insert 的帳號寫入」，但本 change 這一版不另立帳號（Context、第 3 點）：`access_log` 與其他 schema 同一個資料庫帳號，任何讀得到其他 schema 的程式都讀得到查詢內容，D175 (2) 以另立 schema 隔開讀者的理由在帳號分離前也不成立。是否本版就分離帳號待需求方決定（選項：本版就做／延後並明講限制；建議本版至少分成存取層與 Pipeline 兩個角色），見 `design-notes.html` 第 12 節。
- [取用紀錄無限增長，且與其他資料同一個 PostgreSQL（2026-12-09 架構審查）] 每次取用一列、含原樣的請求，沒有清除；寫不進去即取用失敗，所以磁碟寫滿時整個平台（pipeline 與取用）一起停擺。紀錄也沒有防竄改（同一個帳號可改可刪）。→ 建議與 D175 (6) 一起定保留期限，表依月分區，到期整區刪除；見 `design-notes.html` 第 12 節「架構審查（2026-12-09）」第 11 項。

## Migration Plan

1. 建 `access_log` schema 與表（`init()` 中 `create … if not exists`）。
2. `access.query`、`access.trace` 改寫 `access_log.records`；`driver.access_audit` 改讀它。
3. 既有的 `control.audit` 資料不搬：開發環境的測試資料，沒有保留需求。
4. 回復：access layer 改回呼叫 `control.audit`。

## Open Questions

- ~~「那不用了」的解讀是否正確（D174）~~：已確認（需求方 2026-12-09 回覆，原話：「都沒問題」）。
- ~~D175 第（1）–（5）項的建議~~：照建議採用（同上）。
- 誰能讀這些紀錄（只列為待確認，不設計）。
- 保留多久（只列為待確認，不設計）。
- 記錄查詢內容是否視同 D73 的混放。
- 本版是否就分離資料庫帳號（Risks 的加註；`design-notes.html` 第 12 節）。
- `resolved` 記部件名與型別、`items` 在多部件時帶部件（D178 之後的提案，依 Q7；`docs/artifact/composite-artifact-impact.md` 第 5 節）。
- 保留期限與分區方式（Risks；與 D175 (6) 一起定）。
- ~~2.3「不可關閉」在第 4 點的選擇下是否仍成立~~：第 4 點已確認為 (a)，仍成立。
