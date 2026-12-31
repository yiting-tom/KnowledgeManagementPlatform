# 資料模型

- **這份回答**：每種資料存在哪裡、有哪些欄位、id 與指紋怎麼算、每個狀態與檢查代碼是什麼意思。
- **給誰讀**：修改平台的工程師，以及需要查欄位或代碼的 pipeline 提供者。
- **先讀哪一份**：[01-overview.md](01-overview.md)。這份是查詢用的參考，不必從頭讀到尾。

| 要查什麼 | 節 |
|---|---|
| 資料存在哪個儲存 | 1 |
| 紀錄的欄位、id、位置 | 2 |
| pipeline 的 `payload` 型別 | 3、4 |
| artifact 的 `payload` 型別 | 5 |
| 資料表 | 6、7、8 |
| 指紋、快取、狀態 | 9 |
| 檢查代碼 | 10 |
| 和 A1 契約不同的地方 | 11 |

欄位以程式為準：

| 內容 | 程式 |
|---|---|
| 紀錄的形狀 | `packages/kmp-sdk/src/kmp/contract.py` |
| `payload` 的 schema | `packages/kmp-sdk/src/kmp/types.py` 的 `SCHEMAS` 與 `CONTAINER_SCHEMAS` |
| project 的資料表 | `packages/kmp-platform/src/kmp_platform/storage.py` 的 `create_project` |
| 共用的資料表 | `packages/kmp-platform/src/kmp_platform/control.py` 的 `DDL` |
| part 的位置 | `packages/kmp-platform/src/kmp_platform/formats.py` |

## 1. 存放位置

`<key>` 是 project 名稱的 SHA-1 前 12 碼。`<h>` 是 10 碼雜湊，通常取自加工步驟的 `step_key`。

| 儲存 | 位置 | 內容 |
|---|---|---|
| PostgreSQL | schema `control` | 全平台共用的 project、權限、版本、服務註冊 |
| PostgreSQL | schema `dp_<key>` | 一個 project 的紀錄、執行狀態、呼叫快取 |
| PostgreSQL | schema `dp_<key>_<h>` | 一個 `rdb` 或 `graph` part，或 `retrieval` part 的出處 |
| MinIO | `dp-<key>/sources/<來源 id>` | 上傳檔案的原樣副本 |
| MinIO | `dp-<key>/assets/<sha256>` | pipeline 產生的圖片。內容相同時只存一份 |
| MinIO | `dp-<key>/snapshots/<sha1>.jsonl` | 一個內容版本的快照。雜湊取自 `<artifact 名稱>@<內容版本>` |
| MinIO | `dp-<key>/artifacts/<h>/` | 一個 `files` part 與它的 `index.json` |
| Milvus | collection `dp_<key>_<h>` | 一個 `retrieval` part 的文字與向量 |

加工的位置寫完後不再修改。內容相同的步驟共用同一個位置，所以一個位置可能屬於多個版本。

`drop_project` 刪掉 `dp_<key>` schema 與整個 bucket。它不刪 Milvus 的 collection，也不刪 part 的 schema。要先對每份 artifact 執行 `artifact.drop`。兩者只供示範與測試。

## 2. 紀錄

紀錄是 plugin 輸出的一筆資料，程式裡叫 `Record`。

| 欄位 | 內容 | 誰填 |
|---|---|---|
| `id` | 見第 2.1 節 | 平台 |
| `type` | 型別名稱與大版本，例如 `core/unit.fact@0` | plugin |
| `payload` | 內容 | plugin |
| `lineage.support` | 依據的清單 `[{id, rev, locator?, within?}]` | plugin |
| `lineage.inputs_fp` | 這次執行的輸入 id 清單的雜湊。清單存在 `input_sets`（D195） | 平台 |
| `lineage.locators` | 原檔位置，見第 2.2 節 | 平台 |
| `acl.project` | 所屬的 project | 平台 |
| `acl.classification` | 機密等級，見第 2.4 節 | 平台 |
| `version.rev` | 同一個 id 的修訂號，從 1 開始 | 平台 |
| `version.at` | 寫入時間 | 平台 |
| `version.producer` | `plugin`、`plugin_version`、`cfg`（設定的雜湊）、`model` | 平台。服務型 plugin 自己回報 `model` |
| `version.fingerprint` | 內容指紋，見第 9.1 節 | 平台 |
| `state` | `active` 或 `stale`。型別也允許 `tombstoned`，但現在沒有程式寫入它 | 平台 |

舊紀錄可能有 `lineage.inputs`，而沒有 `inputs_fp`。它是完整的輸入 id 清單。來源的紀錄也使用 `inputs`，值是空清單。

### 2.1 id

| 種類 | 格式 | 例子 |
|---|---|---|
| 來源 | `v_` 加 12 碼隨機值 | `v_c8c6d82b1cd7` |
| 一份來源的紀錄 | `<來源 id>/<階段碼>-<雜湊>` | `v_c8c6d82b1cd7/u-1a2b3c4d` |
| 整個 project 的紀錄 | `p_<key>/<階段碼>-<雜湊>` | `p_b70d32d12d78/a-198858c7` |
| 平台加工的項目 | `p_<key>/<part>-<雜湊前 16 碼>` | `p_b70d32d12d78/rag_chunks-04113a0ab1997b59` |

| 階段 | Extract | Densify | Cluster | Synthesize | Compose |
|---|---|---|---|---|---|
| 階段碼 | `n` | `u` | `r` | `k` | `a` |

雜湊取 SHA-256 的前 32 碼（128 bit），輸入是 `type`、`payload` 與排序後的依據 id。同一次輸出有內容完全相同的紀錄時，平台在後面加 `.2`、`.3`。所以內容或依據改變時，id 就會改變。程式是 `pipeline.record_hash`。

以前的 id 只取前 8 碼（32 bit）。資料多時，兩筆不同的紀錄可能得到同一個 id。同一個範圍有 30,000 筆時，機率約 10%。D274 之後的規則是：

- 重跑後 `type`、`payload` 與依據都相同時，沿用舊的 8 碼 id。所以同一個 project 可能同時有兩種長度。上表的例子是 8 碼的 id。
- 8 碼的舊紀錄內容不同時，新內容用 32 碼的 id。平台不改寫舊紀錄。
- 32 碼的 id 相同而內容不同時，整個單位失敗，記 error `record_id_collision`。現行的輸出留著。輸入或設定改變之前，平台不會自動重跑這個單位。

限制：同一輪平行執行的兩個 plugin 看不到對方還沒提交的紀錄。這時 32 碼的 id 相撞不會報錯。以前因為撞號而遺失的內容，要重跑那個單位才會補回。

### 2.2 位置

位置在程式裡叫 locator。Extract 在 `support` 寫 `locator`。平台沿依據把它帶到下游的 `lineage.locators`。

| 欄位 | 內容 |
|---|---|
| `source` | 來源 id。只在 `lineage.locators` 出現 |
| `page` | 頁、投影片或 sheet 的序號，從 1 開始。必填 |
| `kind` | `page`、`slide`、`sheet`、`document` |
| `region` | `[x0, y0, x1, y1]`，值在 0 到 1 之間 |
| `range` | 儲存格範圍，例如 `B2:D9` |
| `order` | 頁內的閱讀順序 |
| `anchor` | 原格式的定位，例如 `shape:11`。平台不解讀 |
| `label` | 給人看的位置說明，例如 `第 120 行起` |
| `grid` | 表格的格線位置 `{xs, ys}` |
| `line` | 線條的起點與終點 |

`pipeline._locators` 的合併規則：

- 同一頁只有一個位置時，保留全部細節。
- 同一頁有多個不同位置時，只留 `source`、`page`、`kind`、`label`。
- `support` 帶 `within` 時，用它把位置縮小到上游的一部分，例如表格的一列。

位置不能寫在 `payload`。schema 會拒絕 `page`、`bbox`、`region`、`shape_id`、`locator` 這些鍵。

### 2.3 重跑與 `rev`

| 情況 | 結果 |
|---|---|
| 同一個 id，依據、權限與 producer 都相同 | 保留舊紀錄，`rev` 不變 |
| 同一個 id，上列任一項不同 | 寫入新的 `rev` |
| 這次沒有再產生的舊紀錄 | `live` 設為 false，不刪除 |

### 2.4 機密等級

`pipeline.upload` 要求 `classification`，值是 `A`、`B`、`C`、`property`，由高到低。輸出取這次全部輸入中最高的等級。平台不用它控管存取（D177）。誰能讀，設計上只由 grant 決定。

## 3. pipeline 的 `payload` 型別

### 3.1 型別、產生者與讀取者

下表列出內建 plugin。名稱省略 `core.` 開頭。

| 型別 | 意思 | 產生者 | 讀取者 |
|---|---|---|---|
| `core/source@1` | 一份上傳的檔案 | `pipeline.upload` | 各格式的 Extract plugin。其他階段的 plugin 在 `input_types` 寫出它時也讀得到（D295） |
| `core/node.text@0` | 一段文字 | `extract.pptx`、`pdf`、`text`、`sheet`、`image` | 其他 Extract、Densify |
| `core/node.table@0` | 一張表 | `extract.pptx`、`pdf`、`text`、`sheet`、`table_image` | 其他 Extract、Densify |
| `core/node.chart@0` | 有資料的統計圖 | `extract.pptx`、`sheet` | 其他 Extract、Densify |
| `core/node.picture@0` | 一張圖片 | `extract.pptx`、`pdf`、`text`、`sheet`、`image` | `extract.ocr`、`figure_type`、`figure`、`table_image` 等 |
| `core/node.container@0` | 頁、投影片、sheet 或文件本身 | 各格式的 Extract | 沒有內建 plugin 讀它 |
| `core/node.page_image@0` | 整頁的影像 | `extract.render`、`pdf`、`image` | `extract.pptx`、`ocr`、`page`、`marks` |
| `core/node.ocr@0` | OCR 讀到的文字 | `extract.ocr` | `extract.figure`、`page`、`table_image`、Densify |
| `core/node.figure_type@0` | 圖片的分類 | `extract.figure_type` | `extract.figure`、`table_image` |
| `core/node.figure@0` | 圖片的描述 | `extract.figure`、`page` | `extract.page`、Densify |
| `core/node.structure@0` | 元素之間的關係 | `extract.blocks`、`marks`、`highlight`、`page` | `extract.figure`、`highlight`、`page`、Densify |
| `core/unit.page@0` | 一頁的可讀文字與表格 | `densify.basic` | Cluster、Synthesize、Compose |
| `core/unit.fact@0` | 一句可以單獨閱讀的事實 | `densify.facts` | Cluster、Synthesize、`compose.chunks`、`compose.knowledge` |
| `core/relation@1` | 一個主題與它的成員 | `cluster.topics` | `synthesize.topics`、`compose.knowledge` |
| `core/knowledge.insight@0` | 一句綜合出的知識 | `synthesize.topics` | `compose.knowledge` |

`pptx/connector@0` 與 `pptx/shape@0` 是 pptx 的連接線與圖形。它們宣告為 `internal_types`，只有 Extract 階段讀得到。

`core/source@1`、`core/unit.page@0` 與兩個 `pptx/` 型別沒有 schema，平台不檢查它們的 `payload`。其他型別在提交前要通過 schema。

### 3.2 共用欄位

有 schema 的型別都有下列欄位：

| 欄位 | 必填 | 值 |
|---|---|---|
| `origin` | 是 | `native`（取自原檔）、`ocr`、`model`、`program`（程式推導） |
| `visibility` | 否 | `visible` 或 `retained` |
| `retained_as` | `retained` 時必填 | `hidden_container`、`notes`、`comment`、`revision`、`hidden_range` |
| `template` | 否 | `master`、`layout`、`placeholder`。每頁重複的範本內容，一份文件只存一筆 |

平台會核對 `origin`：

- `native` 的每筆依據都要有 `locator`。
- `ocr` 與 `model` 要在這次執行中真的呼叫過 model。

### 3.3 各型別的欄位

「必填」以外的欄位都是選填。

| 型別 | 必填 | 選填 |
|---|---|---|
| `core/node.text@0` | `text`、`role` | `level`、`spans` |
| `core/node.table@0` | `rows`、`cols`、`header_rows`、`cells`、`text` | `layout`、`total_rows`、`hidden_rows` |
| `core/node.picture@0` | 無 | `asset`、`media_type`、`alt`、`name`、`standalone`、`cell` |
| `core/node.chart@0` | `text` | `kind`、`title`、`axes`、`series` |
| `core/node.container@0` | `kind` | `title`、`name`、`width`、`height` |
| `core/node.page_image@0` | `asset`、`media_type`、`width`、`height` | `standalone` |
| `core/node.ocr@0` | `target`、`lines`、`text` | `target_type` |
| `core/node.figure_type@0` | `target`、`figure_type` | 無 |
| `core/node.figure@0` | `target`、`text` | `figure_type`、`unsupported` |
| `core/node.structure@0` | `kind`、`members` | 見下方 |
| `core/unit.fact@0` | `text` | `topic`、`derived` |
| `core/relation@1` | `kind`、`members` | `label`、`note` |
| `core/knowledge.insight@0` | `kind`、`statement`、`topic` | `note`、`derived` |

沒有 schema 的型別：

| 型別 | 欄位 |
|---|---|
| `core/source@1` | `blob`、`filename`、`sha256`、`owner`、`supersedes`（被取代的來源 id，或 null） |
| `core/unit.page@0` | `text`、`tables`（選填）。每張表有 `node`、`headers`、`rows`。試算表另有 `layout`、`sheet`、`range`，可能有 `values`、`total_rows`、`hidden_rows` |

各欄位的值：

| 欄位 | 值 |
|---|---|
| `text.role` | `title`、`heading`、`body`、`list_item`、`caption`、`footnote`、`header`、`footer`、`note`、`comment` |
| `text.spans` | `[{start, end, marks, color?, highlight?, link?}]` |
| `spans.marks` | `sup`、`sub`、`strike`、`bold`、`italic`、`underline`、`color`、`highlight`、`link` |
| `table.layout` | `list`（資料清單）或 `report`（報表）。只有試算表有 |
| `table.cells` | 必填 `row`、`col`、`text`。選填 `rowspan`、`colspan`、`header`、`fill`、`spans`、`formula`、`value`、`date`、`hidden` |
| `cells.value` | 原始的數字、布林或文字。`text` 是畫面上的寫法。`date` 是 true 時，值是 ISO 8601 日期 |
| `table.total_rows` | 表被截斷時，原檔的資料列數 |
| `picture.standalone` | 圖片是單獨上傳的影像檔 |
| `container.kind` | `page`、`slide`、`sheet`、`document` |
| `ocr.lines` | `[{text, bbox, confidence}]` |
| `ocr.target`、`figure.target` | 被解讀的紀錄 id |
| `figure.unsupported` | 描述中找不到依據的數值與代號 |
| `structure.kind` | `flow`、`group`、`contain`、`cell`、`caption_of`、`emphasis`、`order`、`section`、`mark` |
| `relation.kind` | `same`、`related`、`conflict`、`supersede`。內建 plugin 只產生 `related` |
| `insight.kind` | `summary`、`point`、`conflict` |
| `derived` | `ocr`、`figure`、`chart_estimate`。表示內容取自 OCR、圖片描述或估讀的圖表值 |

`core/node.structure@0` 的選填欄位：

| 欄位 | 用途 |
|---|---|
| `note`、`container` | 說明與所屬的容器 |
| `edges` | 流程的連線 `[{from, to}]` |
| `cells` | 儲存格的位置 `[{row, col}]` |
| `mark` | `check`、`cross`、`circle`、`frame`、`underline`、`arrow`、`highlight`、`other` |
| `target_text`、`cell` | 標記所指的文字或儲存格 |
| `checked`、`unchecked` | 方格選項中勾選與沒有勾選的項目 |
| `color`、`shape` | 對象旁邊或底下的圖形的顏色與形狀，例如 `綠`、`圓點`。`mark` 是 `other` |
| `like` | 圖例中同色的圖形旁邊的文字。沒有圖例時不寫 |
| `meaning`、`signal` | 強調的意義與標示方式 |
| `basis`、`evidence` | 意義的依據。`basis` 是 `legend` 時，`evidence` 必填 |

`core/relation@1` 的規則：

- `related` 可以只有一個成員。其他種類至少兩個。
- `cluster.topics` 把還沒有主題的內容放進固定的主題「其他內容」。
- `note` 只給 `cluster.topics` 自己用。它不發佈，也不送進 `synthesize.topics`。
- 主題失去成員時，`note` 會清空。文件被取代或移除時就會這樣。

## 4. 哪些紀錄現在有效

`records` 保留舊紀錄。讀取時有三層條件：

| 條件 | 意思 |
|---|---|
| `live` | plugin 最近一次執行仍產生這筆 |
| `state` | 來源被取代或移除時，來源的紀錄寫入 `stale` 的新 `rev` |
| 來源仍有效 | 衍生的紀錄不改 `state`。平台讀取時用 `pipeline.inactive` 濾掉停用來源的紀錄 |

例如 `v_1` 被 `v_2` 取代。`v_1` 的來源紀錄變成 `stale`。`v_1/u-1a2b3c4d` 的 `state` 仍是 `active`，但 Cluster 不會再讀到它。

取代與移除都不刪資料，也不改變已 publish 的版本。操作方法見 [05-operate-and-test.md](05-operate-and-test.md)。

## 5. artifact 的 `payload` 型別

Compose 輸出下列型別。它們的 schema 是 `CONTAINER_SCHEMAS`，由 `formats.check` 在 publish 時檢查。pipeline 提交時不檢查它們。

| 型別 | meta type | 必填 | 選填 |
|---|---|---|---|
| `core/chunk@0` | `retrieval` | `text` | `key`、`part`、`refs`，以及任意其他鍵 |
| `core/row@0` | `rdb` | `table`、`values` | `key`、`labels`、`part`、`refs` |
| `core/file@0` | `files` | `path`、`media_type`，加上 `text` 或 `asset` 其中一個 | `part`、`refs` |
| `core/graph.node@0` | `graph` | `key`、`kind` | `props`、`part`、`refs` |
| `core/graph.edge@0` | `graph` | `from`、`to`、`kind` | `props`、`part`。不能有 `refs` |

| 欄位 | 規則 |
|---|---|
| `part` | 對應 publish 宣告的 `label`。它把同一個 plugin 的紀錄分到不同 part |
| `refs` | `[{part, key}]`。指到的 part 與鍵必須存在 |
| part 名稱 | 小寫英文開頭，只用小寫英文、數字、底線，最長 24 個字元 |
| `table` 與 `values` 的欄名 | 規則同上，最長 48 個字元。表名不能是 `items`，欄名不能是 `rid` |
| `labels` | 欄的顯示名稱，每個最長 256 個字元。同一欄在各列要一致 |
| `path` | 相對路徑，最長 512 個字元。不能有空的段、`.` 或 `..`。`index.json` 保留 |
| `asset` | `assets/<sha256>` |

`formats.check` 另外檢查：

- 同一張表的同一欄，各列的型別要一致。
- 同一個 part 的檔案路徑不能重複。
- 邊的兩端要有節點。
- `asset` 要存在。
- `retrieval` 的 id、鍵與每個上游 id 不超過 512 位元組。

### 5.1 平台補上的欄位

publish 時，`artifact.item` 把每筆紀錄變成一個項目。快照的一行是一個項目，另加 `part`：

| 欄位 | 內容 |
|---|---|
| `rid` | 紀錄 id。MCP 把它回傳成 `item_id` |
| `type`、`payload` | 同紀錄 |
| `source_project`、`classification`、`state`、`locators` | 取自紀錄 |
| `review` | `human-reviewed` 或 `auto-passed`。沿 `support` 往上，每一條路都先遇到人看過的紀錄時是 `human-reviewed`（D288）。先遇到 `producer` 有 `model` 而沒有人看過的紀錄時，是 `auto-passed`（D291） |
| `lineage` | `{records: [{id, type, rev}], sources: [{source, locator}]}`。全部上游紀錄與來源 |
| `lineage_ids` | 自己與全部上游的 id，供日後撤回時尋找 |
| `retained` | 選填。上游中「不在畫面上」的種類 |

平台加工的項目可能來自多筆。這時 `classification`、`review`、`state` 取最嚴格的值，`retained` 取聯集。

## 6. project 的資料表

每個 project 一個 schema `dp_<key>`。資料庫沒有宣告外鍵。圖中的關係由程式維護。

```mermaid
erDiagram
  runs ||--o{ records : "plugin 與 unit"
  input_sets ||--o{ records : "inputs_fp"
  records }o--o{ records : "lineage.support"
  records ||--o{ reviews : "target_id"
  records {
    text id PK
    int rev PK
    text plugin
    text unit
    boolean live
    jsonb doc
  }
  runs {
    text plugin PK
    text unit PK
    text input_fp
    text status
    jsonb checks
  }
  input_sets {
    text fp PK
    jsonb ids
  }
  reviews {
    bigint seq PK
    jsonb doc
  }
  call_cache {
    text key PK
    jsonb response
  }
```

**`records`**：紀錄的全部修訂。主鍵是 `(id, rev)`。

| 欄位 | 型別 | 內容 |
|---|---|---|
| `seq` | bigserial | 寫入順序 |
| `id`、`rev` | text、int | 紀錄 id 與修訂號 |
| `stage`、`plugin`、`unit` | text | 哪個階段、plugin 與處理單位產生它 |
| `live` | boolean | 是不是最近一次執行的輸出 |
| `doc` | jsonb | 整筆紀錄 |

**`runs`**：每個 plugin 在每個處理單位的最近一次執行。主鍵是 `(plugin, unit)`。

| 欄位 | 型別 | 內容 |
|---|---|---|
| `stage` | text | 階段 |
| `input_fp` | text | 輸入指紋，見第 9.2 節 |
| `status` | text | `ok`、`failed`、`unavailable` |
| `checks` | jsonb | 檢查結果 `[{level, code, target, detail?}]` |
| `at` | timestamptz | 這次執行讀取輸入的時間，不是完成時間 |

**`input_sets`**：一次執行的輸入 id 清單。`fp` 是清單的雜湊，`ids` 是清單。

**`reviews`**：人的決定（D288）。`doc` 是 `ReviewRecord`：`{target_id, fingerprint, action, value?, reason, reviewer, at}`。平台只新增，不改也不刪。同一個目標以 `seq` 最大的為準。第一次提交決定時才建這張表，所以沒有決定的 project 沒有它。人補上的內容在 `records`，`plugin` 是 `human`，沒有對應的 `runs` 列。

**`call_cache`**：model、OCR 與 embedding 的回應。欄位是 `key`、`response`、`at`。每個 project 最多 50,000 筆。

`storage.commit` 在同一個交易裡更新 `records`、`runs`、`input_sets`。所以輸出與檢查結果會一起生效。

## 7. `control` 的資料表

這個 schema 全平台只有一份。它也沒有宣告外鍵。

### 7.1 project 與權限

```mermaid
erDiagram
  access_projects ||--o{ members : "有成員"
  access_projects ||--o{ grants : "取得許可"
  artifacts ||--o{ grants : "被授權"
  data_projects ||--o{ artifacts : "擁有"
  data_projects ||--o{ profiles : "設定版本"
  data_projects ||--o{ services : "註冊"
  access_projects ||--o{ audit : "取用"
```

| 表 | 主鍵 | 其他欄位 |
|---|---|---|
| `users` | `name` | 無。沒有其他表參照它 |
| `data_projects` | `name` | `key`（唯一）、`catalog_listed`（是否公開在目錄） |
| `access_projects` | `name` | 無。它是取用方的授權單位 |
| `members` | `access_project`、`principal` | 無 |
| `grants` | `access_project`、`artifact` | 無。寫入時不檢查 artifact 是否存在 |
| `profiles` | `project`、`version` | `overrides`（這個 project 的設定）、`base`（當時的預設值）、`changed`、`by`、`at`。審核政策也在 `overrides`，鍵是 `review_policy`（D291）。它不是 plugin 名稱，不算進輸入指紋 |
| `services` | `name` | 見下表 |
| `audit` | `seq` | `at`、`principal`、`access_project`、`on_behalf_of`、`operation`、`status`、`items` |
| `gateway_log` | `seq` | `at`、`project`、`model`、`cached` |

- 平台沒有移除成員與撤銷 grant 的函式。
- 只有 `access.query` 與 `access.trace` 寫 `audit`。MCP 不寫。
- `gateway_log.project` 是呼叫者的名稱。它可能是資料的 project，也可能是取用方的授權單位，MCP 的呼叫寫 `mcp`。

`services` 的欄位：

| 欄位 | 內容 |
|---|---|
| `url`、`timeout` | 服務位址與逾時 |
| `project` | 註冊它的 project |
| `manifest`、`defaults`、`build` | 註冊時的 plugin 宣告、預設設定與程式版本 |
| `status` | `up`、`down`、`changed`。`changed` 表示服務回報的內容和註冊時不同 |
| `up_since` | 從什麼時候開始可用 |
| `by`、`at` | 註冊者填的名稱與時間 |

服務的行為見 [03-write-a-pipeline.md](03-write-a-pipeline.md)。

### 7.2 artifact 的版本

```mermaid
erDiagram
  artifacts ||--o{ artifact_versions : "內容版本"
  artifact_versions ||--|{ artifact_part_versions : "part 宣告"
  artifact_versions ||--o{ artifact_builds : "加工版本"
  artifact_builds ||--|{ artifact_build_parts : "每個 part 一步"
  artifact_builds ||--o{ artifact_releases : "release 紀錄"
  artifacts {
    text name PK
    text current
    text released
    int released_build
  }
```

`<project>/chunks` 沒有 `artifact_part_versions` 與 `artifact_build_parts` 的列。

**`artifacts`**：每份 artifact 一列。

| 欄位 | 內容 |
|---|---|
| `name` | `<project>/<名稱>`，主鍵 |
| `project` | 擁有它的 project |
| `current` | 最新 publish 的內容版本 |
| `released`、`released_build` | 取用方讀的內容版本與加工編號。null 表示還沒有 release |
| `last_version` | 版本號的計數器 |

**`artifact_versions`**：每次 publish 一列。主鍵是 `(name, version)`。

| 欄位 | 內容 |
|---|---|
| `at` | publish 時間 |
| `snapshot` | 快照在 bucket 裡的名稱。null 表示不能再加工 |
| `collection`、`embed_model` | 只有 `<project>/chunks` 使用 |

**`artifact_part_versions`**：publish 時宣告的 part。主鍵是 `(name, version, part)`。

| 欄位 | 內容 |
|---|---|
| `type` | meta type |
| `composer`、`label` | 哪個 Compose plugin 的哪些紀錄 |
| `location`、`embed_model` | 只有舊版本有值 |

這張表只記 plugin 的名稱，不記它的版本與設定。那些資料在紀錄的 `producer`。

**`artifact_builds`**：每次加工一列。主鍵是 `(name, version, build)`。

| 欄位 | 內容 |
|---|---|
| `at`、`completed_at` | 開始與完成時間。`completed_at` 是 null 時，表示沒有完成 |
| `notes` | 沒有轉換的資料與原因，以及 graph part 有 0 個節點的警告 |

**`artifact_build_parts`**：加工的每一步。主鍵是 `(name, version, build, part)`。

| 欄位 | 內容 |
|---|---|
| `type`、`location` | meta type 與寫入的位置 |
| `embed_model` | 有建向量時的 model |
| `step_key` | 這一步的輸入的雜湊。相同時沿用位置 |
| `completed_at` | 寫完的時間 |

**`artifact_releases`**：release 紀錄，只新增。欄位是 `seq`、`name`、`version`、`build`、`by`、`at`。`by` 是 `migration` 的列由資料表升級時補上，不是人的操作。

例如 `demo/knowledge` 目前 publish 了 `2026-12-28.2`，但取用方仍讀前一版：

| 表 | 值 |
|---|---|
| `artifacts` | `current = 2026-12-28.2`、`released = 2026-12-28.1`、`released_build = 1` |
| `artifact_builds` | `2026-12-28.1` 的 1、`2026-12-28.2` 的 1 |
| `artifact_releases` | `2026-12-28.1`、`build = 1` |

### 7.3 資料表怎麼升級

`control.init` 執行 `DDL`，並為舊 project 補上 `input_sets`。`reviews` 不在這裡補：一個交易為幾千個 project 建表會用完 PostgreSQL 的鎖。它可以重複執行。整段是一個交易，並用鎖避免兩個行程同時升級。加欄位時，另寫一段並先檢查欄位是否存在。原因寫在 `DDL` 的註解。

## 8. part 的位置

### 8.1 `retrieval`

Milvus collection 的欄位：

| 欄位 | 型別 | 內容 |
|---|---|---|
| `id` | VARCHAR(512) | 項目 id，主鍵 |
| `text` | VARCHAR(65535) | 索引用的文字，最多 60,000 位元組。使用中文斷詞 |
| `sparse` | 稀疏向量 | 由 `text` 算出的 BM25 |
| `dense` | 浮點向量 | 選填。有建向量時才有 |
| `key` | VARCHAR(512) | 選填的鍵 |
| `meta` | JSON | 回傳給取用方的整筆內容，最多 65,536 位元組 |
| `lineage_ids` | ARRAY | 上游 id，最多 4096 個 |

PostgreSQL 有同名的 schema。它的表 `lineage` 有 `rid`、`lineage`、`lineage_ids`（D194）。較早的 collection 把出處放在 `meta`，`formats.lineage` 兩種都讀。

### 8.2 `rdb` 與 `graph`

```mermaid
erDiagram
  items ||--o| t_table : "rdb 的一列"
  items ||--o| nodes : "graph 的節點"
  items ||--o| edges : "graph 的邊"
  items {
    text rid PK
    text key
    jsonb refs
    jsonb lineage
  }
  nodes {
    text rid PK
    text key
    text kind
    jsonb props
  }
  edges {
    text rid PK
    text from
    text to
    text kind
  }
```

這兩種 part 各用一個 schema。每個 schema 都有 `items`，每筆項目一列：

| 欄位 | 內容 |
|---|---|
| `rid` | 項目 id，主鍵 |
| `key`、`refs` | 鍵與引用 |
| `classification`、`source_project`、`review`、`state`、`locators`、`retained` | 共用欄位 |
| `lineage`、`lineage_ids` | 出處 |

| meta type | 其他表 |
|---|---|
| `rdb` | 圖中的 `t_table` 代表 `t_<表名>`。一張表一個，欄位取自 `payload.values`。欄的顯示名稱存成欄註解 |
| `graph` | `nodes` 有 `key`、`kind`、`props`。`edges` 有 `from`、`to`、`kind`、`props` |

這些表的 `rid` 有外鍵指到 `items`。刪掉 `items` 的一列時，對應的列也會刪掉。

`rdb` 的欄型別由值推得：`text`、`bigint`、`double precision`、`boolean`、`jsonb`。全部是空值時用 `text`。

### 8.3 `files`

檔案存在 `dp-<key>/artifacts/<h>/<path>`。`index.json` 最後才寫入，所以它存在就表示寫完。`index.json` 的 `files` 每筆有共用欄位與出處，另有 `path`、`media_type`、`size`、`binary`、`key`、`refs`。`key` 等於 `path`。

`asset` 會複製到這個目錄。所以 part 不依賴 `assets/` 的原檔。

### 8.4 完成標記

`formats.exists` 用下列標記判斷位置是平台寫好的：

| meta type | 標記 |
|---|---|
| `retrieval` | collection 的說明是 `kmp:retrieval` |
| `rdb`、`graph` | schema 的註解是 `kmp:rdb` 或 `kmp:graph` |
| `files` | `index.json` 存在 |

加工另外看 `artifact_build_parts.completed_at`。行程中斷可能留下有標記但沒寫完的 collection。

`formats` 也有刪除的函式。`drop` 刪掉整個位置，`discard` 連沒寫完的位置也清掉。`erase` 依上游 id 刪除項目，但還沒有流程呼叫它。

## 9. 指紋、快取與狀態

### 9.1 內容指紋

| 對象 | 算法 |
|---|---|
| 來源 | 檔案內容的 SHA-256 |
| 其他紀錄 | `payload`、上游紀錄的指紋與 `type` 的 SHA-256。來源的指紋不算入 |

內容指紋不含位置。程式是 `pipeline.fingerprint`。

### 9.2 輸入指紋

輸入指紋決定一項工作要不要重跑。它由下列項目算出：

1. plugin 的名稱與版本。
2. 生效設定的雜湊。
3. 每筆輸入的 `id`、`rev` 與內容指紋，排序後計算。

所以改設定、改 plugin 版本或改輸入都會觸發重跑。改 plugin 的程式而不改版本時，**不會**重跑。embedding model 不在輸入指紋裡。

### 9.3 呼叫快取

| 呼叫 | 快取鍵 |
|---|---|
| LLM | model、訊息與選項 |
| OCR | 引擎、影像的雜湊與媒體類型。表格與文件的辨識另加端點 |
| embedding | model 與文字。一段文字一筆 |

重跑時相同的呼叫不會再送出。`run_unit(..., refresh=True)` 略過讀取快取，但仍寫入新的回應。

### 9.4 處理單位

| `unit_of_work` | 單位 | 單位 id |
|---|---|---|
| `document` | 一份來源 | 來源 id |
| `project` | 整個 project | `p_<key>` |

型別還有 `group`，但**未實作**。Extract 與 Densify 用 `document`，其他階段用 `project`。

### 9.5 工作的狀態

`pipeline.plan` 為每項工作算出一個狀態：

| 狀態 | 意思 | 會不會執行 |
|---|---|---|
| `ok` | 完成，輸入沒有改變 | 不會 |
| `pending` | 沒有執行過，輸入改變，或服務中斷後等待補跑 | 會 |
| `wait` | 等同一階段中排在前面的 plugin | 前面的完成後 |
| `failed` | 同樣的輸入已失敗 | 不會。改變輸入或指定重跑才會 |
| `dead` | 同一階段中排在前面的必要 plugin 失敗 | 不會 |

上游階段的必要 plugin 還沒成功時，`plan` 不列出下游的工作。必要 plugin 是 manifest 沒有寫 `optional: true` 的 plugin。

狀態由 `runs` 與輸入指紋算出，沒有存在資料表。服務中斷時 `runs.status` 是 `unavailable`，它不算失敗（D253）。補跑的時間與次數見 [05-operate-and-test.md](05-operate-and-test.md) 第 6 節。

```mermaid
stateDiagram-v2
  [*] --> wait
  wait --> pending: 前面的完成
  wait --> dead: 前面的失敗
  pending --> ok: 執行成功
  pending --> failed: 執行失敗
  pending --> pending: 服務中斷
  ok --> pending: 輸入改變
  failed --> pending: 輸入改變
```

### 9.6 檔案的狀態

處理報告為每個檔列出狀態（`report.build`）：

| 狀態 | 意思 |
|---|---|
| `complete` | 全部工作都成功，而且沒有 error |
| `partial` | 選用的 plugin 失敗，或有 error |
| `failed` | 必要的 plugin 失敗，有 plugin 失敗而且 Extract 沒有任何輸出，或直接讀這個檔的 plugin 失敗 |
| `pending` | 還有工作沒做 |
| `unclaimed` | 沒有 plugin 處理這個副檔名，也沒有 project 層的 plugin 直接讀它 |
| `rejected_format` | 上傳前就被 `run.py` 擋下 |
| `skipped_duplicate` | 內容和已有的檔相同，沒有上傳 |

最後兩個狀態由 `samples/pipeline/run.py` 加入，沒有存在資料庫。

## 10. 檢查代碼

檢查結果存在 `runs.checks`。`target` 是有問題的紀錄或處理單位。

| 級別 | 意思 |
|---|---|
| `error` | 有內容遺失，或這項工作失敗 |
| `warning` | 內容可能不完整，請人確認 |
| `info` | 只供參考 |

plugin 回報 `error` 不一定使工作失敗。是否失敗看 `runs.status`。

### 10.1 平台發出的代碼

| 代碼 | 級別 | 意思 |
|---|---|---|
| `support_not_in_inputs` | warning | 依據指到不在輸入裡的紀錄。平台移除那筆依據 |
| `empty_support` | error | 輸出沒有任何有效依據。平台丟掉它 |
| `payload_schema` | error | `payload` 不符合 schema。平台丟掉它 |
| `record_id_collision` | error | 兩筆內容不同的紀錄得到同一個 id。整個單位失敗，現行的輸出留著（D274） |
| `origin_mismatch` | error | `origin` 和實際情況不符。平台丟掉它 |
| `input_unaccounted` | warning | 輸入沒有被引用，也沒有列入捨棄。Cluster 不檢查這項 |
| `undeclared_output_type` | error | 服務輸出了沒有宣告的型別。平台丟掉它 |
| `within_out_of_range` | warning | 服務給的位置超出上游的範圍。平台移除那筆依據 |
| 例外類別的名稱 | error | plugin 丟出例外。工作失敗 |
| `ServiceUnavailable` | error | 服務中斷。工作等待補跑。另記 `count`、`service`、`at`，可能有 `slow` |
| `plugin_ServiceUnavailable` | error | plugin 自己丟出同名的例外。平台把它當成一般失敗 |
| `service_recovered` | info | 中斷後已補完 |
| `supersede_accepted` | info | 有人接受了沒有完全成功的新版 |
| `source_removed` | info | 有人移除了來源 |

服務型 plugin 失敗時，代碼來自 `services.ServiceError`：

| 代碼 | 意思 |
|---|---|
| `unexpected_status` | HTTP 狀態不在約定內 |
| `response_too_large` | 回應超過大小上限 |
| `bad_response` | 回應不是約定的格式 |
| `build_mismatch` | 服務的程式版本和註冊時不同 |
| `blob_name_mismatch` | 檔案內容和它的雜湊不符 |
| 服務自己的代碼 | 服務以 HTTP 500 回傳的 `error` |

### 10.2 處理報告的代碼

這些代碼只在報告出現，不在 `runs`：

| 代碼 | 級別 | 意思 |
|---|---|---|
| `source_unclaimed` | warning | 沒有 plugin 處理這個檔 |
| `source_read_directly` | info、warning | 這個檔沒有經過 Extract，由列出的 plugin 直接讀。那個 plugin 失敗或有 error 時是 warning，並列出代碼 |
| `supersede_waiting` | warning | 新版還沒有取代舊版 |
| `near_duplicate_of` | info | 和另一份來源的相似度至少 0.7 |
| `unsupported_format` | warning | 副檔名不支援，沒有上傳 |
| `duplicate_of` | info | 內容和已有的來源相同，沒有上傳 |

### 10.3 拒收檔案的代碼

Extract 不能安全讀取檔案時，拒收整份檔案。工作失敗，代碼就是原因：

| 代碼 | 原因 |
|---|---|
| `empty_file` | 沒有可讀的內容 |
| `corrupt_file` | 檔案損壞或結構不合規則 |
| `encrypted` | 有開啟密碼 |
| `format_mismatch` | 內容和副檔名不符 |
| `text_encoding_unknown` | 判斷不出文字編碼 |
| `xml_dtd` | XML 含不允許的 DTD |
| `strict_ooxml` | 檔案是 Strict OOXML |
| `json_not_aas` | JSON 不是 AAS，或是沒有型別的 Value-only 寫法 |
| `aas_v2_unsupported` | 是 AAS metamodel V2 |
| `aas_invalid` | 是 AAS，但結構不合 V3 |
| `json_duplicate_key`、`json_invalid_number`、`json_too_deep` | JSON 有重複的 key，有 NaN 或 Infinity，巢狀太深 |
| `image_mode_unsupported`、`image_too_large` | 影像的色彩模式不支援，或影像太大 |
| `converter_missing` | 找不到 LibreOffice |
| `conversion_failed`、`conversion_timeout` | 舊格式轉檔失敗或逾時 |
| `too_large`、`zip_limits`、`too_many_pages`、`too_many_rows`、`too_many_cols`、`too_many_cells`、`too_many_elements`、`too_many_tables`、`too_much_text`、`too_many_ids` | 超過大小或數量的上限 |

### 10.4 Extract 的代碼

**pptx**（`extract.pptx`）

| 代碼 | 級別 | 意思 |
|---|---|---|
| `excluded_off_canvas`、`excluded_hidden`、`excluded_occluded` | info | 沒有讀看不到的元素：在畫面外、被隱藏、被遮住 |
| `partly_occluded` | warning | 元素部分被遮住 |
| `group_rotated` | warning | 群組有旋轉，位置可能不準 |
| `unsupported_smartart`、`unsupported_embedded`、`unsupported_graphic`、`unsupported_equation`、`unsupported_animation`、`unsupported_comment`、`unsupported_image` | warning | 有這種內容，但沒有讀 |

**pdf**（`extract.pdf`）

| 代碼 | 級別 | 意思 |
|---|---|---|
| `pdf_page_not_parsed` | warning | 這一頁沒有解析成功 |
| `unsupported_comment` | warning | 有註解，沒有讀 |
| `excluded_invisible` | info | 沒有讀看不見的文字 |
| `pdf_permissions_only` | info | 只有權限密碼，照常處理 |

**文字**（`extract.text`）

| 代碼 | 級別 | 意思 |
|---|---|---|
| `text_truncated` | warning | 超過頁數上限，只處理前面的部分 |
| `paragraph_split`、`block_over_page_max` | info | 段落或區塊太長，被切開或單獨成頁 |
| `looks_like_log` | info | 內容像 log |
| `image_reference_not_loaded`、`external_link` | info | 沒有載入外部的圖片或連結 |
| `control_chars_removed` | info | 移除控制字元 |

**試算表**（`extract.sheet`）

| 代碼 | 級別 | 意思 |
|---|---|---|
| `sheet_truncated` | warning | 超過列數或欄數上限，只讀前面的部分 |
| `large_report` | warning | 報表的列數很多 |
| `csv_ragged` | warning | 有些列的欄數和其他列不同 |
| `unsupported_sheet`、`unsupported_image`、`unsupported_chartex`、`unsupported_smartart`、`unsupported_embedded`、`unsupported_cell_image` | warning | 有這種內容，但沒有讀 |
| `chart_no_values` | warning | 讀不到圖表的數值 |
| `legacy_recalculated` | warning | 轉檔時重算了公式，值可能不同 |
| `table_layout` | info | 表判定為清單或報表的理由 |
| `header_guessed`、`no_data_rows`、`csv_preamble`、`csv_dialect_guessed`、`csv_quote_lenient` | info | 表頭與 csv 格式的判斷 |
| `hidden_sheet_skipped`、`hidden_rows_skipped`、`hidden_cols_skipped`、`hidden_comments_skipped`、`hidden_objects_skipped` | info | 沒有讀隱藏的內容 |
| `formula_without_cache`、`cache_may_be_stale` | info | 公式沒有儲存的值，或值可能過期 |
| `date_out_of_range`、`number_format_fallback` | info | 日期或數字格式讀不懂，改用原值或一般格式 |
| `has_macro`、`macro_sheet_skipped`、`external_link`、`pivot_cache_not_read` | info | 沒有執行巨集、沒有連線、沒有讀樞紐快取 |
| `comments_excluded`、`conditional_format_ignored`、`unsupported_sparkline`、`unsupported_background`、`empty_sheet`、`control_chars_removed` | info | 其他沒有讀或略過的內容 |

**AAS 的 JSON**（`extract.aas`）

| 代碼 | 級別 | 意思 |
|---|---|---|
| `unknown_model_type` | warning | 不認識的 modelType，或沒有 modelType。元素仍有一列 |
| `submodel_missing` | warning | AAS 參照的 submodel 不在檔內 |
| `duplicate_id`、`duplicate_id_short` | warning | 識別碼重複，或同一層的 idShort 重複。元素都保留 |
| `missing_id_short` | warning | 元素沒有 idShort，用位置命名 |
| `submodel_without_asset`、`submodel_empty` | info | 沒有 AAS 參照這個 submodel，或 submodel 沒有元素 |
| `concept_missing` | info | `semanticId` 指到的概念不在檔內，所以沒有它的單位與定義 |
| `table_split` | info | AAS 的元素表太大，分成數張。總覽的 `table` 欄寫每個 submodel 在哪一張 |
| `value_not_numeric` | info | 值不合 `valueType`，`number` 留空，`value` 照原文 |
| `value_like_null` | info | 值是「-」這類空值的寫法，rdb 存成 NULL |
| `names_only_in_semantics` | info | 名稱或單位太長，或語言太多，只在 `semantics` 表 |
| `control_chars_removed` | info | 移除控制字元 |

**影像檔**（`extract.image` 與 `kmp/images.py`）

| 代碼 | 級別 | 意思 |
|---|---|---|
| `pages_truncated` | warning | 超過頁數上限，只處理前面的頁 |
| `image_too_small` | warning | 影像太小，不輸出 |
| `animation_frames_ignored` | warning | 只取第一格，而且第一格多半透明 |
| `svg_render_failed`、`svg_render_empty`、`svg_font_missing` | warning | SVG 轉圖失敗、空白或缺字型。文字仍會輸出 |
| `animation_first_frame`、`image_downscaled`、`image_tiled`、`image_tiles_downscaled`、`image_rescaled`、`image_flattened`、`svg_rendered_by_libreoffice` | info | 影像做過的處理 |
| `exif_orientation_ignored`、`icc_ignored` | info | 讀不出方向或色彩設定 |

**舊版 Office 檔**（`kmp/office.py`）

| 代碼 | 級別 | 意思 |
|---|---|---|
| `office_outdated` | warning | LibreOffice 的版本太舊 |
| `converted_from_legacy` | info | 由舊格式轉檔後讀取 |
| `has_macro` | info | 有巨集，沒有執行 |

**圖片的解讀**

| 代碼 | 級別 | plugin | 意思 |
|---|---|---|---|
| `ocr_failed` | warning | `extract.ocr` | OCR 服務拒絕這張圖 |
| `ocr_low_confidence` | warning | `extract.ocr` | 辨識的信心低 |
| `figure_not_seen` | error | `extract.figure` | model 沒有看到圖 |
| `figure_without_ocr` | warning | `extract.figure` | 沒有 OCR 結果可以核對 |
| `ocr_not_covered` | warning | `extract.figure` | 留下的描述漏掉 OCR 讀到的數字或英數詞 |
| `figure_number_unsupported` | warning | `extract.figure` | 留下的描述有 OCR 讀不到的數值或代號 |
| `figure_values_unpaired` | warning | `extract.figure` | 圖表的描述有數值，但沒有寫出屬於哪個名稱。這些值不會配對 |
| `table_not_read`、`table_ocr_not_covered` | warning | `extract.table_image` | 圖中的表沒有讀出，或漏掉文字 |
| `render_skipped` | info | `extract.render` | 沒有需要看畫面的頁，沒有轉圖 |
| `render_unavailable` | warning | `extract.render` | 沒有 LibreOffice 或轉檔失敗，沒有轉圖。其他內容不受影響 |
| `mark_unresolved` | warning | `extract.marks` | 找不到標記所指的元素 |
| `highlight_unresolved` | warning | `extract.highlight` | 強調的意義沒有通過核對 |
| `highlight_unknown` | info | `extract.highlight` | 判斷不出強調的意義 |
| `layout_bad_ref` | warning | `extract.page` | 關係引用了不存在的元素 |
| `page_not_read` | info | `extract.page` | 這一頁沒有做整頁解讀 |

### 10.5 Densify、Cluster 與 Synthesize 的代碼

| 代碼 | 級別 | plugin | 意思 |
|---|---|---|---|
| `table_failed` | warning | `extract.table_image` | OCR 服務拒絕這張圖，沒有轉成表格。其他圖照常 |
| `table_header_unclear` | warning | `densify.facts` | 判斷不出表頭，整張表留成一筆事實 |
| `fact_rejected` | warning | `densify.facts` | 事實沒有通過核對，被丟掉 |
| `fact_content_skipped` | warning | `densify.facts` | model 重問後仍略過這段內容 |
| `fact_content_lost` | warning | `densify.facts` | 重問後仍沒有對應的事實，程式用原文補上 |
| `no_fact` | error | `densify.facts` | 有內容，但沒有任何事實通過核對 |
| `fact_reply_invalid` | error | `densify.facts` | model 的回覆格式不對 |
| `fact_marks_joined` | info | `densify.facts` | 一頁的標記超過 20 句，其餘的每 10 句合成一筆。內容沒有減少 |
| `fact_refs_repaired` | info | `densify.facts` | 程式補上正確的依據 |
| `unit_clipped` | warning | `cluster.topics`、`synthesize.topics` | 單筆太長，送給 model 的文字被截短 |
| `prompt_too_long` | warning | 同上 | 提示超過上限，沒有送出 |
| `reply_invalid` | warning | 同上 | 回覆兩次都不是合格的 JSON |
| `model_calls` | info | 同上 | 呼叫 model 的次數 |
| `unit_not_grouped`、`units_not_grouped` | warning | `cluster.topics` | 歸類失敗的內容與合計。內容放進「其他內容」 |
| `merge_rounds_reached` | warning | `cluster.topics` | 合併到達輪數上限，仍有相似的主題 |
| `topics_reorganized` | info | `cluster.topics` | 舊主題也重新比對並合併 |
| `provisional_regrouped` | info | `cluster.topics` | 只有一個來源的主題，因為別的來源有相近的新事實而重新分 |
| `outdated_label_regrouped` | info | `cluster.topics` | 主題失去成員，名稱有現有成員沒有的數字或代號，所以重新分 |
| `topic_sources`、`single_source_topics`、`propose_share` | info | `cluster.topics` | 主題與來源的統計 |
| `insight_rejected` | warning | `synthesize.topics` | 知識沒有通過核對，被丟掉 |
| `summary_skipped` | warning | `synthesize.topics` | 內容太長，沒有產生摘要 |
| `conflict_pairs_truncated` | info | `synthesize.topics` | 衝突的候選配對太多，只問前面的 |
| `series` | info | `synthesize.topics` | 由程式彙整的同類紀錄數 |
| `knowledge_outdated` | warning | `compose.knowledge` | 知識引用的紀錄已經不在，沒有發佈。只在執行紀錄，不在處理報告 |

處理報告會把 Cluster 指到某個檔的 warning 與 error 列到那個檔，例如 `unit_not_grouped`。說明文字取自 manifest 的 `check_notes`。

### 10.6 Compose 的代碼

| 代碼 | 級別 | plugin | 意思 |
|---|---|---|---|
| `column_as_text` | info | `compose.sheets` | 一欄混有不同型別，改存成文字 |
| `okf_duplicate_label`、`rag_duplicate_label` | error | `compose.okf_any`、`rag_any` | 兩筆設定的 `label` 相同，後一筆不轉換 |
| `okf_skipped`、`rag_skipped` | warning | 同上 | 有資料沒有轉換 |
| `okf_unplaced`、`rag_unplaced` | warning | 同上 | 沒有轉換的筆數與原因 |
| `okf_empty`、`rag_empty` | warning | 同上 | 來源沒有紀錄 |
| `okf_unknown_type`、`rag_unknown_type` | warning | 同上 | 型別不認得 |
| `okf_violation` | warning | `compose.okf_any` | 頁不符合 OKF 規則 |
| `okf_lineage` | warning | `compose.okf_any` | 依據太多，可能超過上限 |
| `rag_too_big` | warning | `compose.rag_any` | 段落太大，不輸出 |

平台加工不使用這些代碼。它把同類的說明寫進 `artifact_builds.notes`。

## 11. 和 A1 契約不同的地方

[`spec/A1-contract-and-interfaces.md`](../../spec/A1-contract-and-interfaces.md) 是契約。下列部分程式還沒有照契約實作：

| A1 的規定 | 程式現在的行為 |
|---|---|
| 平台檢查輸出的數字出現在依據裡，不通過時讓 plugin 重試一次 | 平台不檢查。部分內建 plugin 自己核對 |
| `StageResult` 的 `proposals`、`metrics` | 平台不讀，也不保存 |
| `ctx.log`、`ctx.metric` 記錄訊息與指標 | 呼叫後不做任何事 |
| gateway 記錄送出的內容 | `gateway_log` 只記 project、model 與是否命中快取 |
| artifact 版本記下 plugin 的版本與設定 | 只記 plugin 名稱 |
| 審核動作 `adjudicate` 與審核狀態 `flagged` | 沒有使用。提交 `adjudicate` 時拒絕 |
| `state` 的 `tombstoned` | 沒有程式寫入 |

下列資料表只在提案裡，程式還沒有：

| 提案 | 會增加什麼 |
|---|---|
| [`record-access-usage`](../../openspec/changes/record-access-usage/) | schema `access_log`，記錄每次取用（D174、D175） |
| [`review-before-publish`](../../openspec/changes/review-before-publish/) | 成員的角色、版本狀態。審核紀錄已由 D288 實作 |
| [`define-artifact-formats`](../../openspec/changes/define-artifact-formats/) | 清除舊版本的時間，以及現行的 part 宣告 |
