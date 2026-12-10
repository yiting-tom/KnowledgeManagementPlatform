依賴順序：本 change 的第 1 組需要 `define-artifact-formats` 的 tasks 1.1、1.2、1.4（宣告、`location`、一起發佈）與 2.3（檢索的撤回過濾）；第 2、3、4 組各需要該 change 對應格式的整組（RDB 的 3、檔案系統的 4、graph 的 5.1–5.3），三組之間互不依賴，可依該 change 的完成順序各自進行；第 5 組在 1–4 之後。該 change 的 5.4（服務型 graph）與 6（安全性刪除）不是前提。

檢驗一律用 `deploy/compose.yaml` 的三個儲存、`samples/` 的合成樣本（`sample-01.pptx` 9 頁、`sample-02.pptx` 10 頁）與 `define-artifact-formats` 規劃的測試用 composer（`tests/plugins/rows_demo`、`files_demo`、`graph_demo`），plugin 只用不呼叫 model 的，不跑端到端問答。兩份樣本放在同一個 project 發佈；撤回以測試內直接寫入 `tombstoned` 的新 rev 模擬（`withdraw` 屬 M3）。測試寫在 `tests/test_access_formats.py`，沿用 `tests/test_platform.py` 的 `stores` 做法。

## 1. 共通：分派、把關順序、合成項目、分頁、時限

- [ ] 1.1 `access.query` 依 `op` 分派（沒有 `op` 為 `search`）；`op` 與格式不符、`search` 以外指定的 artifact 不是恰好一個時回 `bad_request`；`search` 的 `artifacts` 為空時只取 `retrieval`。檢驗：對 `rdb` artifact 送 `{text}` 回 `bad_request`；既有 `tests/test_platform.py` 與 `agents/qa` 的查詢結果不變
- [ ] 1.2 把關順序（design 5）的共用部分：grant → 版本（含 `purged`）→ 參數驗證 → 隱藏集合與審核狀態 → … → audit（原有的 handling rules 檢查點已移除，D177）；紀錄的操作名稱改為 `query.<op>`，被拒與錯誤也記；寫入的對象依 D174 改為取用紀錄（`record-access-usage`）。檢驗：沒有 grant 的呼叫者對已上 catalog 的 artifact 用不存在的欄名查詢時回 `no_grant` 且回應不含欄名；未上 catalog 時回應與查一個不存在的 artifact 逐字相同；每種情況取用紀錄各多一筆（D174；依 `record-access-usage`）
- [ ] 1.3 合成項目的組裝（design 4）：`item_id`、`classification` 為 `null`（D177）、review 取最低、state、locators 合併去重、`based_on` 最多 1000 與 `based_on_count`；`trace` 對它回 `not_found`。檢驗：以單元測試餵 1500 個假的參與者（`classification` 混 B、C，一個 `stale`），確認各欄；同一請求呼叫兩次 `item_id` 相同
- [ ] 1.4 分頁與 cursor（design 7）：`limit` 預設 20、上限 100；cursor 含版本、位移、請求雜湊；請求不同時 `bad_request`。檢驗：單元測試確認 cursor 解回的版本與位移正確、請求改了一個鍵時回 `bad_request`；實際翻頁在 2.2 檢驗
- [ ] 1.5 時限與大小：PostgreSQL `set local statement_timeout = '10s'`、Milvus `timeout=10`；回應超過 1 MB 回 `too_large`。檢驗：以 monkeypatch 讓查詢函式丟出逾時時回 `timeout` 且有取用紀錄；把上限暫時改成 1 KB 時一次 `search` 回 `too_large` 且沒有項目
- [ ] 1.6 檢索沿用：`review` 參數生效（排除 `flagged`；`human-reviewed` 時只留它）；`top_k` 上限 50；`describe` 回筆數與自訂鍵。檢驗：測試內把一筆 chunk 的 `review` 改為 `flagged` 後查不到它；`top_k: 51` 回 `bad_request`；`describe` 的筆數等於該版本的 chunk 數，撤回 `sample-02` 後減少為 `sample-01` 的筆數

## 2. RDB（依賴 `define-artifact-formats` 第 3 組）

- [ ] 2.1 `select` 的參數驗證：名稱對該版本 schema 的實際欄位、運算子與聚合函式的列舉、`jsonb` 欄只能 `is_null`、有 `aggregate` 時不得有 `columns`；值一律以參數帶入。檢驗：`rows_demo` 發佈 `sample-01`、`sample-02` 後，不存在的欄回 `bad_request` 且 `error` 指出欄名；值為 `"x'; drop table t_pages; --"` 時回 0 筆且 `t_pages` 仍在
- [ ] 2.2 逐列查詢與分頁：可見集合（`formats.visible_rows`）在子查詢中，條件、排序（補 `rid`）、分頁在其上。檢驗：`t_pages` 共 19 列，`limit: 5` 依序翻頁拿到 19 個不重複的 `item_id` 後沒有 `next_cursor`；第一頁後再發佈一次，第二頁的 `artifact.version` 與第一頁相同；改了 `where` 再帶舊 cursor 回 `bad_request`；第一頁後撤銷 grant，第二頁回 `no_grant` 或 `not_found`
- [ ] 2.3 分組與聚合在過濾之後。檢驗：撤回 `sample-02` 後 `count` 為 9，以 `name@<舊版>` 鎖定時也是 9；以 `group_by` 依文件分組時只剩一組
- [ ] 2.4 聚合結果的出處（原「等級取參與者最高」已移除，D177）。檢驗：全表 `count` 的合成項目 `classification` 為 `null`、`based_on_count` 為 19、`locators` 含兩份來源；（原「以測試用 agent 讀這個結果後 `emit`」隨 D173 拿掉）
- [ ] 2.5 `describe`。檢驗：列出 `pages` 表、`chars` 為 `bigint`、`first_line` 為 `text`、列數 19；以測試 composer 額外產生一個只含 `sample-02` 列的表，撤回 `sample-02` 後該表不在 `tables` 中

## 3. 檔案系統（依賴 `define-artifact-formats` 第 4 組）

- [ ] 3.1 `list`：該層的檔案與由可見路徑推得的子目錄（合成項目）；依路徑排序、分頁。檢驗：`files_demo` 發佈兩份樣本後根目錄有兩個目錄項目，`files` 數分別為各樣本的頁數；撤回 `sample-02` 後只剩一個；`prefix` 含 `..` 回 `bad_request`
- [ ] 3.2 `read`：文字一次最多 100,000 字元、`offset`、`total`；`asset` 檔只回中繼資料。檢驗：以測試 composer 產生一個 150,000 字元的檔，兩次讀取接起來等於原文；頁面影像的 `asset` 檔回 `binary: true` 且沒有內容；撤回 `sample-02` 後讀它的檔，回應與讀一個不存在的路徑相同（`ok`、沒有項目）
- [ ] 3.3 `describe`。檢驗：`files` 等於可見檔案數，撤回 `sample-02` 後減少

## 4. Graph（依賴 `define-artifact-formats` 第 5 組 5.1–5.3）

- [ ] 4.1 `match`：依 `kind` 與 `props` 包含比對，排除不可見的列，分頁。檢驗：`graph_demo` 發佈兩份樣本後 `kind: "page"` 的數目為 19；撤回 `sample-02` 後為 9；`props` 為 `{"no": 1}` 時（若 composer 寫了頁序）只回對應的頁
- [ ] 4.2 `traverse`：起點為該 key 的所有可見列；只經過可見的節點與邊；邊的另一端沒有可見節點時不回傳；深度 1–5；元素上限 200 與 `truncated`。檢驗：撤回 `sample-02` 後由共用的 `topic` key 以深度 2 出發，結果中沒有任何 `lineage_ids` 含 `sample-02` 來源的元素；`depth: 6` 回 `bad_request`；把上限暫時改為 3 時回 3 個元素與 `truncated: true`；人為加一條成環的邊時查詢會結束
- [ ] 4.3 `describe`。檢驗：`node_kinds` 有 `document`、`page`、`topic`，`edge_kinds` 有 `has_page` 且 `from_kinds` 為 `document`；撤回 `sample-02` 後數目與只發佈 `sample-01` 時相同

## 5. Discover、工具定義、agent template

- [ ] 5.1 `discover(filter)`：有 grant 的與已上 catalog 的 artifact，`{artifact, format, source_project, granted}`；`format`、`text` 篩選；寫 audit。`kmp.access.CatalogEntry` 補欄位。檢驗：兩個資料管理 project（一個上 catalog、一個沒有）各發佈四種格式，只對其中一個 artifact 有 grant 的調取 project 看到 1 筆 `granted: true` 與上 catalog 那邊的其餘 `granted: false`，看不到未上 catalog 的
- [ ] 5.2 （待需求方確認，D171、D173）`kmp.access.TOOLS` 與 `to_call`（design 6）：九個工具，固定順序；`to_call` 拒絕不在 `properties` 中的鍵（不引入新依賴，以 `inputSchema.properties` 比對）。檢驗：每個工具的 `inputSchema` 與 `outputSchema` 是合法的 JSON Schema 2020-12（測試中以平台已有的 `jsonschema` 檢查）；名稱符合 `^[A-Za-z0-9_.-]{1,128}$`；沒有任何 schema 含 `principal`、`access_project`、`on_behalf_of`；1–4 組的每個檢驗中實際回傳的結果都通過對應工具的 `outputSchema`；多一個 `access_project` 鍵時 `to_call` 被拒
- [ ] 5.3 **不做**（2026-12-09 規劃者的判斷，需求方尚未明說）：agent 已移出本平台範圍（D173），需求方 2026-12-09 決定既有 agent 程式（含 `agent_runtime`）先保留不動，所以不擴充它；`discover` 的檢驗改由 5.1 直接呼叫 access layer 完成。原內容：`agent_runtime`：`ctx.knowledge.discover`；`query` 照傳 `review`；合成項目進已讀集合。檢驗：`tests/` 下的測試用 agent 依序 `discover` → `describe` → `select` 聚合 → `emit` 引用聚合結果；audit 依序有 `discover`、`query.describe`、`query.select`，principal 為該 agent、on_behalf_of 為提問的人；輸出的 classification 為已讀集合最高者
- [ ] 5.4 規格與紀錄：`spec/A1-contract-and-interfaces.md` 7.1（選填的 `based_on`、`based_on_count`）、7.3 第 2 點（各格式的 `request`、回傳形狀與 `status`、`discover` 的形狀）、8.2（進入邊界加 `discover`；第 8 節已隨 D173 劃出範圍，待確認）、10 節新增一項；`docs/data-model/data-model.md` 的 access 部分；`design-notes.html` D168–D172 的狀態；D174 後 7.3 第 6 點的 audit 改為取用紀錄
- [ ] 5.5 全部單元測試通過；`openspec validate --all --strict` 通過
