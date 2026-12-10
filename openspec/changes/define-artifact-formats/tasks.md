檢驗一律用 `deploy/compose.yaml` 的三個儲存與 `samples/` 的合成樣本，plugin 只用不呼叫 model 的（`tests/acceptance/plugins/alt_extract`、`densify_basic`、`compose_chunks` 與 `tests/plugins/` 下的測試用 composer），不跑端到端問答。測試寫在 `tests/test_artifact_formats.py`，沿用 `tests/test_platform.py` 的 `stores` 做法。撤回以測試內直接寫入一個 `tombstoned` 的新 rev 模擬（`withdraw` 屬 M3）。

**2026-12-10 依 D178 重新編排**：artifact 是成品部件的組合。任務編號沿用原本的（其他 change 與文件引用了 1.1、1.2、1.4、2.1、2.3、3、4、5.1–5.4、6.2），新增的任務接在各組之後。標「〔待確認：Qn〕」的任務依 D178 的待確認點寫成（`docs/archive/composite-artifact-impact.md` 第 5 節），需求方的答覆與建議不同時先改 design 再做；沒有標的任務只依已確認的決定。

**本期範圍〔待確認：Q14〕**：建議 (a)：第 1、2、6、7 組（共通部分加檢索索引型別）；第 3、4、5 組等第一個要用的資料負責人。若需求方指定 GraphRAG 為第一個成品（(b)），第 3、5 組與 5.5 一起進本期，第 4 組仍等。引用檢查在 (a) 之下以兩個檢索索引部件互相引用驗證（1.6）；跨型別的引用要到 5.5 才驗證得到。

## 1. 共通：宣告、快照、一起發佈、引用檢查

- [ ] 1.1 Control plane 依 design 10：新表 `control.artifact_parts`、`control.artifact_part_versions`，`artifact_versions` 加 `snapshot`、`purged_at`；依 Migration Plan 把既有 `<project>/chunks` 補成一個部件 `chunks`、既有版本的 `collection`、`embed_model` 搬到部件版本表；`artifact.resolve`、`versions`、`access.query`、`access.trace` 改讀部件版本的 `location`。檢驗：`tests/test_platform.py` 全部照舊通過；在已有舊表與舊版本的資料庫上執行 `control.init()` 兩次不出錯，舊版本以 `name@version` 查詢的結果不變〔待確認：Q15、Q17、Q18〕〔2026-12-10 GraphRAG 示範（`docs/interfaces/graphrag-end-to-end.md`）部分完成：新表 `control.artifact_part_versions` 只有最小欄位（name、version、part、type、location、composer 名稱、label），`artifact_versions.collection` 改為可空；`artifact.parts(ref)` 由它解析部件位置，`access.trace` 略過沒有 collection 的版本。未做：`artifact_parts`、`snapshot`、`purged_at`、舊 chunks 的搬移、`access.query` 改讀部件版本〕
- [ ] 1.2 `artifact.define(project, name, parts=[…])`（design 7）：名稱須以 `<project>/` 開頭；至少一個部件；部件名符合 `^[a-z][a-z0-9_]{0,23}$` 且不重複；型別只能是四種之一；composer 須已安裝；同一個 artifact 內（composer、型別、`label`）不得重複；`<project>/chunks` 視為已宣告。檢驗：宣告 `vector` 型別、名稱屬於其他 project、兩個部件同名、兩個部件的（composer、型別、`label`）相同時各被拒絕，`control.artifact_parts` 不變；未宣告任何 artifact 的 project 發佈 `sample-02` 後只有 `<project>/chunks` 一個新版本、一個部件 `chunks`〔待確認：Q6、Q17、Q18〕〔2026-12-10 GraphRAG 示範（`docs/interfaces/graphrag-end-to-end.md`）部分完成：沒有 `define`，部件清單在發佈時傳入 `artifact.publish_parts(project, name, parts)`，由它檢查名稱前綴、部件名規則與不重複、型別、（composer、型別、`label`）不重複；未檢查 composer 是否已安裝〕
- [ ] 1.3 快照：`dp_<key>.snapshots`、快照 id 的算法。檢驗：同一個狀態算兩次 id 相同；上傳 `sample-02-v2.pptx` 並跑完 pipeline 後 id 改變；表中的 `(id, rev)` 數等於現行 record 數
- [ ] 1.4 `artifact.publish(project)` 依 design 8 的六步（逐部件選紀錄、驗證與引用檢查、逐部件寫入）；`artifact.check`。檢驗：有待處理單位時拒絕且沒有建立任何位置；以 monkeypatch 在第 4、5 步之間提交一筆輸出時整次作廢、全部部件的位置被刪、`current` 不變；正常發佈後各版本的 `snapshot` 有值、每個部件版本的 `composer`、`cfg`、`location` 有值且 `check` 通過；同一 project 宣告兩個 artifact 時，兩者的新版本 `snapshot` 相同〔後一項待確認：Q5〕〔2026-12-10 GraphRAG 示範（`docs/interfaces/graphrag-end-to-end.md`）部分完成：`publish_parts` 逐部件選紀錄、引用檢查、逐部件寫入新位置（命名照 design 9），寫入或登記失敗時刪掉已建的位置；`<project>/chunks` 的 `publish` 只取 `core.compose.chunks` 的紀錄，同階段其他 Compose 的輸出不再混進來。未做：待處理單位的檢查、快照與 S1/S2 比對、跨 artifact 一起換版、`check`〕
- [ ] 1.5 紀錄對到部件（design 2）：部件有 `label` 時只取 payload 的 `part` 等於標籤者，沒有時只取不帶 `part` 者。測試用 composer `tests/plugins/refs_demo`（每頁輸出一筆不帶 `part`、帶 `key` 的段落，每份文件輸出一筆 `part: "summaries"` 的摘要）。檢驗：宣告 `passages`（無 `label`）與 `summaries`（`label: "summaries"`）兩個檢索索引部件後發佈，兩個 collection 的筆數分別等於頁數與文件數；另一個 artifact 只宣告 `passages` 時，兩個 artifact 的 `passages` 有相同的 `rid` 集合〔待確認：Q6、Q7〕〔2026-12-10 GraphRAG 示範（`docs/interfaces/graphrag-end-to-end.md`）已實作 `artifact._select`（有 `label` 只取 `part` 相同者、沒有時只取不帶 `part` 者），以 `passages`（`core.compose.chunks`，無 label）與 `communities`（`core.compose.graphrag`，label）驗證（`tests/test_graphrag.py`）；未做：`refs_demo` 與 Q7 的兩個 artifact 共用紀錄〕
- [ ] 1.6 部件間引用的檢查（design 13）：`refs` 的形狀驗證（不符記 `payload_schema`）；發佈時每個引用的部件須在這次宣告中、目標部件本次要發佈的紀錄中至少一筆是該鍵；不合格整次拒絕。檢驗：`refs_demo` 的摘要以 `refs` 指向本文件各頁段落的 `key`，正常發佈通過；以 monkeypatch 讓一個引用的 `key` 不存在、或 `part` 不在宣告中時，發佈被拒絕、錯誤列出（來源部件、record id、目標部件、鍵），沒有建立任何位置，所有 `current` 不變；引用指向另一個 artifact 的部件名時同樣被拒絕〔表示法與「存在」的條件待確認：Q8；跨 artifact 待確認：Q10〕〔2026-12-10 GraphRAG 示範（`docs/interfaces/graphrag-end-to-end.md`）部分完成：發佈時的存在性檢查（部件不在宣告中、目標部件沒有該鍵）整次拒絕、不建任何位置、`current` 不變，錯誤列出來源部件、record id、目標部件、鍵；以 `tests/test_graphrag.py` 改壞一個摘要的引用驗證。`refs` 的形狀在寫入位置時由 `formats` 驗證，提交時未記 `payload_schema`；未驗證跨 artifact〕
- [ ] 1.7 宣告的變更與空部件（design 7）。檢驗：發佈一次後移除 `summaries`、新增一個 composer 沒有輸出的部件再發佈，新版本的部件清單與宣告相同、空部件的位置存在且 0 筆；`name@<第一版>` 仍解析到原本的兩個部件〔待確認：Q13、Q16〕

## 2. 檢索索引（Milvus）

- [ ] 2.1 先確認 v2.6.27 的行為：`not ARRAY_CONTAINS_ANY(lineage_ids, [...])` 用於 `search` 與 `hybrid_search` 的 `AnnSearchRequest`；`ARRAY<VARCHAR>` 的容量上限；量 `sample-02` 每筆 chunk 的 `lineage_ids` 長度最大值。檢驗：結果與數字寫進 design 的 Context，若不支援則改為多取再於程式中排除，並在 design 記下〔2026-12-10 部分完成：以本機 Milvus v2.6.27 確認 `not ARRAY_CONTAINS_ANY(lineage_ids, {h})` 以 `filter_params`／`expr_params` 帶值，可用於 `search`、`hybrid_search` 的 `AnnSearchRequest`、`query` 與 `delete`（`tests/test_formats.py`）；`lineage_ids` 欄設 `max_capacity=4096`。未做：量 `sample-02` 的最大長度、寫進 design 的 Context〕
- [ ] 2.2 `core/chunk@0` 的 schema（`text` 必填；保留鍵 `part`、`refs` 與選填 `key` 依 design 2 驗證；其餘鍵不限）加入 `kmp.types`；發佈時寫入 `lineage_ids`、`key`（純量欄）與 `meta` 中的 `refs`；envelope 的 `content` 為整個 payload（其中的 `refs` 在取用時依可見性過濾，屬 `access-four-formats`）。檢驗：`compose_chunks` 的輸出照舊通過驗證；缺 `text`、`refs` 不是陣列的測試 composer 輸出各記 `payload_schema`〔保留鍵待確認：Q6、Q8〕〔2026-12-10 部分完成：五種容器 record type 的 schema 放在 `kmp.types.CONTAINER_SCHEMAS`（保留鍵集中在 `_RESERVED`），由 `kmp_platform.formats.write` 驗證；`artifact.publish` 改經 `formats.write("retrieval", …)`，collection 多了 `lineage_ids`、`key` 欄，`refs` 隨 payload 在 `meta`。未做：pipeline 提交時以這些 schema 記 `payload_schema`（目前只驗 `SCHEMAS`）〕
- [ ] 2.3 `access.query` 套用撤回過濾（原本的 classification 取高已移除，D177）。檢驗：`sample-01`、`sample-02` 同一個 project，把 `sample-02` 的來源寫成 `tombstoned` 後，以 `sample-02` 的事實查詢跟隨與鎖定舊版都沒有它的結果，以 `sample-01` 的事實查詢不受影響

## 3. 表格（PostgreSQL）〔本期與否待確認：Q14〕

- [ ] 3.1 `core/row@0` 的 schema（含選填 `key`）與名稱規則；測試用 composer `tests/plugins/rows_demo`（讀頁單元，每頁輸出 `pages` 表一列：`chars` 整數、`first_line` 字串），宣告成一個 `rdb` 部件。檢驗：不合規的表名與欄名各記 `payload_schema`〔2026-12-10 部分完成：schema 與名稱規則（`kmp.types`）、`formats.write("rdb", …)` 拒絕不合規的表名與欄名；未做：`rows_demo`、提交時記 `payload_schema`〕
- [ ] 3.2 發佈寫入：部件版本 schema、`items`（含 `key`、`refs`）、依值推得型別的 `t_<table>`；型別不一致時拒絕。檢驗：`sample-02` 發佈後 `t_pages` 有 10 列、`chars` 為 `bigint`；以 monkeypatch 讓一列的 `chars` 為字串時發佈被拒絕且錯誤指出部件、表、欄與兩種型別〔2026-12-10 型別層已做：`formats.write("rdb", location, items)` 建 schema、`items`（含 `key`、`refs`）、依值推得型別的 `t_<table>`，型別不一致整次拒絕且不留 schema（`tests/test_formats.py`）；未做：經 `artifact.publish` 與 `sample-02` 的檢驗〕
- [ ] 3.3 `formats.visible_rows(location, table, hidden)`：以 `items` 與 `lineage_ids &&` 排除隱藏的列（供 access layer 之後使用）。檢驗：同 2.3 的兩份樣本，撤回 `sample-02` 後只剩 `sample-01` 的列〔2026-12-10 型別層已做：沒有獨立的 `visible_rows`，可見過濾寫在 `formats.select`／`describe`／`get` 的 WHERE（`not (lineage_ids && hidden)`）；以合成資料驗證，未用兩份樣本〕

## 4. 檔案目錄（MinIO）〔本期與否待確認：Q14〕

- [ ] 4.1 `core/file@0` 的 schema 與路徑規則；測試用 composer `tests/plugins/files_demo`（每份文件一個目錄、每頁一個 `.md`，再引用一張頁面影像的 `asset`），宣告成一個 `files` 部件。檢驗：`..`、開頭 `/`、空段、`index.json` 各被拒絕〔2026-12-10 部分完成：schema 與路徑規則（`kmp.types.PATH`），`..`、開頭 `/`、空段、`index.json` 被 `formats.write("files", …)` 拒絕；未做：`files_demo`、提交時記 `payload_schema`〕
- [ ] 4.2 發佈寫入：物件、複製 `asset`、`index.json`（每項含選填的 `refs`）；路徑重複時拒絕。檢驗：`sample-02` 發佈後部件前綴下物件數等於檔案數加一，`index.json` 每項帶必備欄位；兩筆同路徑時發佈被拒絕〔2026-12-10 型別層已做：`formats.write("files", "<bucket>/<前綴>", items)` 寫物件、複製 `asset`、最後寫 `index.json`；路徑重複、asset 不存在時整次拒絕不留物件；未做：經 `artifact.publish` 與 `sample-02` 的檢驗〕
- [ ] 4.3 `formats.visible_files(location, prefix, hidden)`。檢驗：撤回 `sample-02` 後列出的路徑只剩 `sample-01` 的，目錄也只剩 `sample-01` 的〔2026-12-10 型別層已做：`formats.list_files`、`read_file`（目錄只由可見路徑推得）；以合成資料驗證，未用兩份樣本〕

## 5. 關係圖（PostgreSQL）〔本期與否待確認：Q14〕

- [ ] 5.1 `core/graph.node@0`、`core/graph.edge@0` 的 schema（節點可帶 `refs`，邊不可）；測試用 composer `tests/plugins/graph_demo`（每份文件一個 `document` 節點、每頁一個 `page` 節點、`has_page` 邊；兩份文件標題相同的頁共用一個 `topic` key），宣告成一個 `graph` 部件。檢驗：缺 `key` 的節點、帶 `refs` 的邊各記 `payload_schema`〔2026-12-10 部分完成：schema（節點可帶 `refs`、邊不可）由 `formats.write("graph", …)` 驗證；未做：`graph_demo`、提交時記 `payload_schema`〕
- [ ] 5.2 發佈寫入部件版本 schema 的 `items`、`nodes`、`edges`；懸空的邊拒絕發佈；同 key 多列不合併。檢驗：`sample-01`、`sample-02` 發佈後節點與邊的數目符合預期；移除一個節點的測試版本發佈被拒絕並列出懸空的邊〔2026-12-10 型別層已做：`formats.write("graph", …)` 寫 `items`、`nodes`、`edges`，懸空的邊整次拒絕並列出 record id，同 key 多列不合併；未做：經 `artifact.publish` 與樣本的檢驗〕
- [ ] 5.3 `formats.traverse(location, start, direction, kinds, depth, hidden)`：`WITH RECURSIVE … CYCLE`，遞迴中排除隱藏的列，深度上限 5。檢驗：撤回 `sample-02` 後由共用的 `topic` key 出發，只走得到 `sample-01` 的頁；人為加一條成環的邊時查詢會結束〔2026-12-10 型別層已做：`formats.traverse(location, start, hidden, direction, edge_kinds, node_kinds, depth)`，遞迴的每一步只經可見的節點與邊，深度 1–5；終止靠深度上限加 `UNION` 去重，未用 `CYCLE` 子句；成環與截斷以合成資料驗證〕
- [ ] 5.4 以 `host-plugin-services` 的範本把 `graph_demo` 啟動成服務並註冊，再發佈一次（該 change 實作後才做）。檢驗：`nodes`、`edges` 的列（不含 `rid`）與行程內的版本相同；記下該次 `POST /run` 的請求大小與其中 `prev` 所佔的大小，寫進 design 第 12 節（project 單位的請求大小，見 `host-plugin-services` tasks 3.5；只記錄，不設門檻）
- [ ] 5.5 小型 GraphRAG：擴充 `graph_demo`，同一個 composer 另輸出 `tools` 表的列（帶 `key`）與每個 `topic` 一筆帶 `part: "communities"` 的摘要；宣告一個 artifact，含 `entities`（`graph`）、`attributes`（`rdb`）、`passages`（`retrieval`，`core.compose.chunks`）、`communities`（`retrieval`，`label`）四個部件，摘要引用節點、節點引用列。檢驗：發佈通過，四個部件各一個位置且 `snapshot` 相同；以 monkeypatch 刪掉一列後，指向它的節點引用使整次發佈被拒絕〔依賴第 3、5 組；待確認：Q6、Q8、Q14、Q15〕〔2026-12-10 GraphRAG 示範（`docs/interfaces/graphrag-end-to-end.md`）部分完成：改用內建的 `plugins/compose_graphrag`（`core.compose.graphrag`）由 `sample-01`、`sample-02` 的頁單元以規則產生 `entities`、`attributes`、`communities`、`sources`（`files`，另加，使四種型別都用到），`passages` 用 `core.compose.chunks`；五個部件各一個位置；引用壞掉時整次被拒。未做：`snapshot`（第 1.3 組）〕

## 6. 安全性刪除與清除

- [ ] 6.1 `artifact.erase(project, ids)`：每個未清除版本的全部部件。檢驗：對 `sample-02` 的來源執行後，各部件的所有版本以 `lineage_ids` 都查不到它，`index.json` 不再列出對應路徑（第 4 組未做時只檢驗已實作的型別）〔2026-12-10 型別層已做：`formats.erase(kind, location, ids)` 對單一位置實際刪除（Milvus 以過濾式刪除、PostgreSQL 刪 `items` 並 cascade 到資料表、MinIO 刪物件並改寫 `index.json`）；未做：`artifact.erase` 逐版本、逐部件呼叫它〕
- [ ] 6.2 量測 Milvus 刪除後的實體清除：記錄 `erase` 後 collection 的資料檔何時不再含該文字（手動觸發 compaction 與不觸發各一次）。檢驗：結果寫進 design 的 Risks
- [ ] 6.3 `artifact.purge(name, version)`：刪除該版本全部部件的位置。檢驗：一個含兩個部件的 artifact 發佈兩次後清除第一版，該版本每個部件的位置都不存在，`name@<第一版>` 回 `purged`；清除 `current` 被拒絕

## 7. 文件

- [ ] 7.1 `spec/A1-contract-and-interfaces.md`：0.13-draft 已依 D178 加註第 2、6、7 節（部件、保留鍵、版本的 `parts`、引用檢查）；實作時依需求方對 Q5–Q19 的答覆把「提案中」改為條文或刪除，並更新「實作現況」；註明撤回的判斷依發佈時的 lineage 而非 `inputs`（與 1.6 第 2 點的關係）
- [ ] 7.2 `docs/data-model/data-model.md`：第 1、9、10 節與第 13 節第 10 點，加 `artifact_parts`、`artifact_part_versions` 與 `items` 的 `key`、`refs`
- [ ] 7.3 `design-notes.html`：D162–D167、D178 的狀態，與 2.1、6.2 量到的結果
- [ ] 7.4 全部單元測試通過；`openspec validate --all --strict` 通過
