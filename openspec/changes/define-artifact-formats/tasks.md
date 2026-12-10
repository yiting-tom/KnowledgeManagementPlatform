檢驗一律用 `deploy/compose.yaml` 的三個儲存與 `samples/` 的合成樣本，plugin 只用不呼叫 model 的（`tests/acceptance/plugins/alt_extract`、`densify_basic`、`compose_chunks` 與 `tests/plugins/` 下的測試用 composer），不跑端到端問答。測試寫在 `tests/test_artifact_formats.py`，沿用 `tests/test_platform.py` 的 `stores` 做法。撤回以測試內直接寫入一個 `tombstoned` 的新 rev 模擬（`withdraw` 屬 M3）。

## 1. 共通：宣告、快照、一起發佈

- [ ] 1.1 Control plane 依 design 10 加欄位與表；`collection` 改名 `location`，`artifact.resolve`、`access.query`、`access.trace` 改讀 `location`；既有列補 `retrieval`、`core.compose.chunks`。檢驗：`tests/test_platform.py` 全部照舊通過；在已有舊表的資料庫上執行 `control.init()` 兩次不出錯
- [ ] 1.2 `artifact.define`：格式只能是四種之一、名稱須以 `<project>/` 開頭；`<project>/chunks` 視為已宣告。檢驗：宣告 `vector` 格式、名稱屬於其他 project 時各被拒絕；未宣告任何 artifact 的 project 發佈 `sample-02` 後只有 `<project>/chunks` 一個新版本
- [ ] 1.3 快照：`dp_<key>.snapshots`、快照 id 的算法。檢驗：同一個狀態算兩次 id 相同；上傳 `sample-02-v2.pptx` 並跑完 pipeline 後 id 改變；表中的 `(id, rev)` 數等於現行 record 數
- [ ] 1.4 `artifact.publish(project)` 依 design 8 的五步；`artifact.check`。檢驗：有待處理單位時拒絕且沒有建立任何位置；以 monkeypatch 在第 3、4 步之間提交一筆輸出時整次作廢、位置被刪、`current` 不變；正常發佈後各版本的 `snapshot`、`composer`、`cfg` 有值且 `check` 通過

## 2. 檢索索引（Milvus）

- [ ] 2.1 先確認 v2.6.27 的行為：`not ARRAY_CONTAINS_ANY(lineage_ids, [...])` 用於 `search` 與 `hybrid_search` 的 `AnnSearchRequest`；`ARRAY<VARCHAR>` 的容量上限；量 `sample-02` 每筆 chunk 的 `lineage_ids` 長度最大值。檢驗：結果與數字寫進 design 的 Context，若不支援則改為多取再於程式中排除，並在 design 記下
- [ ] 2.2 `core/chunk@0` 的 schema（`text` 必填，其餘鍵不限）加入 `kmp.types`；發佈時寫入 `lineage_ids`；envelope 的 `content` 為整個 payload。檢驗：`compose_chunks` 的輸出照舊通過驗證；缺 `text` 的測試 composer 輸出記 `payload_schema`
- [ ] 2.3 `access.query` 套用撤回過濾（原本的 classification 取高已移除，D177）。檢驗：`sample-01`、`sample-02` 同一個 project，把 `sample-02` 的來源寫成 `tombstoned` 後，以 `sample-02` 的事實查詢跟隨與鎖定舊版都沒有它的結果，以 `sample-01` 的事實查詢不受影響

## 3. RDB（PostgreSQL）

- [ ] 3.1 `core/row@0` 的 schema 與名稱規則；測試用 composer `tests/plugins/rows_demo`（讀頁單元，每頁輸出 `pages` 表一列：`chars` 整數、`first_line` 字串）。檢驗：不合規的表名與欄名各記 `payload_schema`
- [ ] 3.2 發佈寫入：版本 schema、`items`、依值推得型別的 `t_<table>`；型別不一致時拒絕。檢驗：`sample-02` 發佈後 `t_pages` 有 10 列、`chars` 為 `bigint`；以 monkeypatch 讓一列的 `chars` 為字串時發佈被拒絕且錯誤指出表、欄與兩種型別
- [ ] 3.3 `formats.visible_rows(location, table, hidden)`：以 `items` 與 `lineage_ids &&` 排除隱藏的列（供 access layer 之後使用）。檢驗：同 2.3 的兩份樣本，撤回 `sample-02` 後只剩 `sample-01` 的列

## 4. 檔案系統（MinIO）

- [ ] 4.1 `core/file@0` 的 schema 與路徑規則；測試用 composer `tests/plugins/files_demo`（每份文件一個目錄、每頁一個 `.md`，再引用一張頁面影像的 `asset`）。檢驗：`..`、開頭 `/`、空段、`index.json` 各被拒絕
- [ ] 4.2 發佈寫入：物件、複製 `asset`、`index.json`；路徑重複時拒絕。檢驗：`sample-02` 發佈後前綴下物件數等於檔案數加一，`index.json` 每項帶必備欄位；兩筆同路徑時發佈被拒絕
- [ ] 4.3 `formats.visible_files(location, prefix, hidden)`。檢驗：撤回 `sample-02` 後列出的路徑只剩 `sample-01` 的，目錄也只剩 `sample-01` 的

## 5. Graph（PostgreSQL）

- [ ] 5.1 `core/graph.node@0`、`core/graph.edge@0` 的 schema；測試用 composer `tests/plugins/graph_demo`（每份文件一個 `document` 節點、每頁一個 `page` 節點、`has_page` 邊；兩份文件標題相同的頁共用一個 `topic` key）。檢驗：缺 `key` 的節點記 `payload_schema`
- [ ] 5.2 發佈寫入 `items`、`nodes`、`edges`；懸空的邊拒絕發佈；同 key 多列不合併。檢驗：`sample-01`、`sample-02` 發佈後節點與邊的數目符合預期；移除一個節點的測試版本發佈被拒絕並列出懸空的邊
- [ ] 5.3 `formats.traverse(location, start, direction, kinds, depth, hidden)`：`WITH RECURSIVE … CYCLE`，遞迴中排除隱藏的列，深度上限 5。檢驗：撤回 `sample-02` 後由共用的 `topic` key 出發，只走得到 `sample-01` 的頁；人為加一條成環的邊時查詢會結束
- [ ] 5.4 以 `host-plugin-services` 的範本把 `graph_demo` 啟動成服務並註冊，再發佈一次（該 change 實作後才做）。檢驗：`nodes`、`edges` 的列（不含 `rid`）與行程內的版本相同；記下該次 `POST /run` 的請求大小與其中 `prev` 所佔的大小，寫進 design 第 12 節（project 單位的請求大小，見 `host-plugin-services` tasks 3.5；只記錄，不設門檻）

## 6. 安全性刪除與清除

- [ ] 6.1 `artifact.erase(project, ids)`：四種容器、所有未清除的版本。檢驗：對 `sample-02` 的來源執行後，各容器所有版本以 `lineage_ids` 都查不到它，`index.json` 不再列出對應路徑
- [ ] 6.2 量測 Milvus 刪除後的實體清除：記錄 `erase` 後 collection 的資料檔何時不再含該文字（手動觸發 compaction 與不觸發各一次）。檢驗：結果寫進 design 的 Risks
- [ ] 6.3 `artifact.purge(name, version)`。檢驗：發佈兩次後清除第一版，三種服務中該位置都不存在，`name@<第一版>` 回 `purged`；清除 `current` 被拒絕

## 7. 文件

- [ ] 7.1 `spec/A1-contract-and-interfaces.md`：第 2 節加五個容器 type；第 6 節加格式、宣告、一起發佈、`location`；註明撤回的判斷依發佈時的 lineage 而非 `inputs`（與 1.6 第 2 點的關係）
- [ ] 7.2 `docs/data-model/data-model.md`：第 1、9、10 節與第 13 節第 10 點
- [ ] 7.3 `design-notes.html`：D162–D167 的狀態，與 2.1、6.2 量到的結果
- [ ] 7.4 全部單元測試通過；`openspec validate --all --strict` 通過
