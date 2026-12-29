# 平台流程：從 pipeline 結束到 release（2026-12-23 的方向）

| | |
|---|---|
| 狀態 | 方向已定（2026-12-23，2026-12-25 補充）。**已實作**：publish 與 release 分開（D236），內容版本與加工版本兩層（D235，階段 3a），以及加工時做 OKF 轉換與 chunking（D237，階段 3b）。ontology 與人工校驗的交接還沒實作 |
| 讀者 | 平台開發者。想知道 artifact 到平台之後會經過哪些步驟的 pipeline 提供者與取用方 |
| 決策 | `design-notes.html` D215、D218、D216、D233–D237（已確認）、D217 與 D219（已取代） |
| 相關 | [`../interfaces/ontology-dictionary.md`](../interfaces/ontology-dictionary.md)（字典第 1、2 期）、[`../interfaces/generic-okf-compose.md`](../interfaces/generic-okf-compose.md)（現在的 OKF 轉換）、[`artifact-management.md`](artifact-management.md)（artifact 管理的現況） |

這一頁分三種內容。每一節的標題寫明它屬於哪一種：

- **已定的方向**：需求方在 2026-12-23 定的事。
- **預設的現況**：設計者提出的預設，以及需求方是否已確認。
- **還沒實作**：規劃中的工作。程式裡還沒有。

## 0. 名詞

- pipeline：把文件一段一段處理成 artifact 的流程。
- plugin：pipeline 裡做一件事的程式。
- Compose：pipeline 的最後一個階段。Compose 把紀錄組成 artifact 的 part。
- artifact：pipeline 產出、給取用方讀的資料。artifact 有版本。
- part：artifact 的組成部分。
- meta type：part 的四種型別：retrieval（可搜尋的 chunk）、rdb（表格）、graph（關係圖）、files（檔案目錄）。
- chunk：retrieval part 裡的一段文字。
- OKF：一種知識檔案的格式。平台用 `kmp.okf_any` 把任何 artifact 轉成 OKF。
- unified OKF artifact：平台把一份 artifact 轉成 OKF 格式之後的 artifact。它由 meta type 的 part 組成。
- publish：平台把 artifact 的一個版本寫進 storage 的動作。
- release：data provider 選擇 Agent 讀哪個版本的動作。平台把 release 指標指到那個版本。
- 內容版本：校驗通過並 publish 的內容。內容改變時才有新的內容版本。
- 加工版本：從一個內容版本做出的 unified OKF、chunk、embedding 與 ontology 標註。寫法是 `v3 / build 2`。程式裡的版本字串是 `<內容版本>-b<N>`，例如 `2026-12-25.3-b2`。
- embedding：把文字轉成向量，供向量檢索用。
- ontology：一個領域裡有哪些事、彼此有什麼關係的定義。平台用 ontology 字典表示它。
- concept：字典裡的一件事。
- alias：同一個 concept 的一種寫法。
- annotation：記下原文某一段字對到哪個 concept 的紀錄。
- MCP：Agent 連接平台的標準介面。
- Agent：向平台查資料的 AI 程式。
- query：向平台查資料的一次請求。
- grant：取用許可。誰能讀哪份 artifact 由它決定。
- project：平台上一組資料與 pipeline 設定的單位。

## 1. 已定的方向

需求方在 2026-12-23 定了這些事（D215）：

1. 所有 artifact 都轉成 unified OKF artifact 的格式。平台做這件事。
2. pipeline 結束後，產生第一階段的 artifact。第一階段的 artifact 由 meta type 的 part 組成。
3. 第一階段的 artifact 到平台之後，經人工驗證通過，再 publish。
4. publish 之後，平台把它轉成 unified OKF artifact，再做 embedding 管理與 ontology 管理，最後 release。
5. unified OKF 是一份 artifact，由 meta type 的 part 組成。它不是一種新的 meta type。
6. 平台對每份 artifact 都做 OKF 轉換。之前的做法是 Compose plugin 做轉換，由 pipeline 提供者決定要不要轉。
7. ontology 管理要實作。之前的提案是「量過效果再決定做不做 annotation」（D212）。新方向取代這個條件。
8. 這次要實作的範圍是 publish 之後的三件事：轉成 unified OKF、embedding 管理、ontology 管理。另外要擴增 meta type 的 MCP。
9. release 之後的事不在這次範圍。

### 1.1 2026-12-25 的補充

需求方補充了完整流程：

1. data provider 提供資料，選擇 pipeline，並選擇建立新 artifact 或合併至已有的 artifact。
2. pipeline 執行，產生 artifact。
3. data provider 校驗並 publish。
4. 平台轉成 unified OKF，並套用 chunking、embedding、ontology。
5. data provider 選擇 release 哪個版本。
6. Agent 經 MCP 讀取 released 的 artifact。

人工校驗平台由另一個團隊開發。我們保證交出與收回的紀錄都屬於 meta type。

需求方也同意了這些做法：

| 決策 | 做法 |
|---|---|
| D233 | 合併時，內容與依據都相同的紀錄自動沿用校驗結果。其他紀錄由人確認或重新校驗 |
| D234 | 我們判斷沿用。校驗平台顯示紀錄並收集決定。格式見 [`../interfaces/validation-handoff.md`](../interfaces/validation-handoff.md) |
| D235 | 版本分兩層：內容版本與加工版本 |
| D236 | release 是指標，指向一個完成的加工版本 |

### 1.2 加工改變時要重做什麼

輸入沒變的步驟可以跳過。

| 改變的項目 | 重做 | 人工校驗 |
|---|---|---|
| 已 publish 的內容 | 全部 | 要，產生新的內容版本 |
| OKF 轉換程式 | 轉換，以及輸入有變的後續步驟 | 不用。文字有變時抽查 |
| chunking | chunking、embedding、重新對應標註 | 不用，跑檢索測試 |
| embedding model | embedding | 不用，跑檢索測試 |
| 字典新增 concept 或 alias | 對所有紀錄比對新詞 | 抽查 |
| 字典只改 concept 的顯示名稱 | 不用，標註存的是 concept id | 不用 |
| 字典合併 concept，只有一個後繼 | 更換 concept id | 不用 |
| 字典廢止 concept，後繼不明確 | 標出受影響的標註 | 只校驗這些標註 |

產生新的加工版本後，data provider 要再選一次 release。

`artifact.build` 每次都重做轉換與 chunking（3,000 列的表約 0.2 秒）。輸出相同、轉換規則的版本也相同時，平台不重寫 part，也不重算向量。

### 1.3 流程圖

```mermaid
flowchart LR
  P[pipeline 結束] --> A1[第一階段 artifact<br/>meta type 的 part]
  A1 --> PF[到平台]
  PF --> HV{人工校驗<br/>另一個團隊的平台}
  HV -- 通過 --> PUB[publish]
  HV -- 不通過 --> X[不 publish]
  PUB --> OKF[平台轉成<br/>unified OKF artifact]
  OKF --> EMB[embedding 管理]
  EMB --> ONT[ontology 管理]
  ONT --> REL[data provider<br/>選擇 release]
  REL --> MCP[Agent 經 MCP 讀取]
  DICT[(ontology 字典<br/>artifact)] -. 參考版本 .-> ONT
  MODEL[(embedding model)] -. 參考版本 .-> EMB
```

圖裡的步驟順序已定。publish、release 與「Agent 經 MCP 讀取」已實作。OKF 轉換、chunking 與 embedding 在 `artifact.build` 做。人工校驗與 ontology 管理還沒實作（第 3 節）。

## 2. 四個預設的現況

下列四項是設計者在 2026-12-23 提出的預設。最後一欄是 2026-12-25 的結果。

| # | 預設 | 決策 | 結果 |
|---|---|---|---|
| 1 | 第一階段的 artifact 與 unified OKF artifact 是同一份。unified OKF artifact 保留第一階段的全部 part。release 的只有它 | D216 | 已確認。artifact 只有一份（D235），Agent 也讀得到第一階段的 part。平台產生的 part 用 `okf_` 或 `rag_` 開頭（D237） |
| 2 | 人工驗證做成最簡單的核准動作與紀錄。不接簽核系統，不做審核介面 | D217 | 被 D234 取代 |
| 3 | embedding 從 publish 裡面拆出來，和 ontology 管理用同一個模式。換 model 時不用重新 publish | D218 | 已確認，做法見 D235 |
| 4 | release 在這次範圍裡只做「標成已 release」的狀態。MCP 只讓 Agent 讀到已 release 的版本 | D219 | 被 D236 取代 |

每一項的選項與理由在 `design-notes.html`。下面是會受影響的地方：

- 預設 1：平台產生的 part 是 `okf_bundle`、`okf_links`、`okf_catalog`、`rag_chunks`。`okf_` 與 `rag_` 開頭保留給平台。第一階段的 part 用這些開頭時，publish 拒絕（D237，已實作）。
- 預設 2：`openspec/changes/review-before-publish/` 有一份審核提案（D146，提案）。審核頁改由校驗團隊做（D234）。候選版本與保存決定仍由我們做。這份提案還沒有依 D234 改寫。
- 預設 3：D127（已確認）規定 publish 時建向量，model 記在版本上。預設 3 改變建向量的時間點。
- 預設 4：publish 與 release 已經分開。MCP 只讀 release 過的版本（第 4 節）。

## 3. 還沒實作：四個工作包

工作包 3.1 的 release 指標與兩層版本已實作。工作包 3.2 已實作。工作包 3.3 的 embedding 已從 publish 拆出。其他都還沒實作。

### 3.1 artifact 版本的狀態與流程

- 內容版本：候選 → 已 publish 或已退回。
- 加工版本：加工中 → 完成。完成後不再修改。
- release 指標：指向一個完成的加工版本。只有 data provider 能移動它。每次移動都記錄。
- 撤回：撤回後不能恢復。release 指標指向它時，平台清空指標。

版本號由計數器產生，不重複使用。清理舊版本時，保留 released 的版本與處理中的版本。

第一階段已實作（`artifact.release`）：

- `control.artifacts` 有 `current`（最新發佈的版本）、`released`（取用方讀的版本）與 `last_version`（版本號的計數器）。
- `control.artifact_releases` 記錄每次 release：名稱、版本、誰、時間。
- 取用方以 `名稱@版本` 讀取時，只讀得到至少 release 過一次的版本。
- 之前已發佈的版本都記成 release 過，記錄的 `by` 是 `migration`。

兩層版本已實作（階段 3a，D235）：

- `artifact.publish_parts` 產生內容版本。它檢查引用與型別，再把全部項目寫成一份內容快照（JSONL），存在 MinIO 的 `dp-<key>/snapshots/`。它不建位置，不呼叫 embedding 服務。提供者的圖部件沒有節點時，它照常發佈並顯示警告（D277）。
- `artifact.build(名稱, 內容版本)` 產生加工版本，回傳 `<內容版本>-b<N>`。它只讀內容快照，不讀 pipeline 的紀錄。
- 每個部件是一步，平台部件也是。步驟的鍵由輸入、程式版本與 embedding model 算出。平台部件的鍵另加轉換規則的版本。鍵相同而且寫完的步驟，跨加工版本沿用。
- 沒有步驟改變時，`build` 回傳現有的加工版本。
- `build` 中途失敗時，這個加工版本讀不到，也不能 release。再執行一次會用新的編號，並沿用寫完的步驟。
- `artifact.release` 接受 `<內容版本>-b<N>`。只給內容版本時，它取最新完成的加工版本。
- `名稱@<內容版本>` 讀到該內容版本最近一次 release 的加工版本。`名稱@<內容版本>-b<N>` 鎖定一個加工版本。
- 之前已發佈的版本都記成完成的加工版本 1。它們沒有內容快照，所以不能再加工，要重新發佈。
- `<project>/chunks` 不分兩步。`artifact.publish` 在發佈時就做完加工版本 1。

還沒實作：版本的狀態（候選、已退回）、撤回、清理舊版本、檢查誰能 release。

這個工作包也包含交接：產生套件、保存歷次決定、判斷沿用、檢查交回的結果（D233、D234）。

### 3.2 轉成 unified OKF

已實作（階段 3b，D237）。`artifact.build` 對每份由 part 組成的 artifact 都做，不由 pipeline 提供者設定。輸入只有內容快照。

| 平台 part | meta type | 內容 | 規則 |
|---|---|---|---|
| `okf_bundle` | files | OKF 的頁、附件與各層 `index.md` | `kmp.okf_any` |
| `okf_links` | graph | 頁之間的連結 | `kmp.okf_any` |
| `okf_catalog` | rdb | 頁的目錄，表名 `concepts` | `kmp.okf_any` |
| `rag_chunks` | retrieval | 全部內容的檢索段落。只有它建向量 | `kmp.chunking` |

- 每份 artifact 都有這四個 part。沒有可以轉換的內容時，它們是空的。
- 平台從 part 清單產生轉換設定。沒有 `conversions`，也沒有 `title` 與 `skip` 提示。
- 處理報告 `report` 不轉換，因為它由平台產生。
- 不產生 OKF 的 `search`。
- 超過 200 列的表不逐列切段（D243）。`rag_chunks` 只有一段欄位說明，寫明列數與用 `select` 查。OKF 的表頁照樣有全部的列（超過 50 列的部分在 CSV 附件）。
- `rag_chunks` 的項目以 `refs` 指回第一階段的項目。`okf_links` 與 `okf_catalog` 的項目以 `refs` 指到 `okf_bundle` 的頁。加工時平台檢查這些 `refs`，不成立時加工失敗。
- 一個平台項目可能來自多筆。它的 `classification` 取最嚴格的值，`review` 取最不可信的值，`retained` 取聯集。它的 lineage 含全部來源，也含只提供標題或欄名的來源。
- 項目的 id 由內容與來源算出。同樣的輸入得到同樣的 id。
- 沒有轉換的資料與原因、空的圖部件的警告（D277）記在 `control.artifact_builds.notes`，用 `artifact.notes(名稱@版本)` 讀。`run.py` 的 `build` 與 `rebuild` 也印出來。
- 內容快照的欄位夠用。階段 3a 的快照可以直接加工。快照裡的 part 用了保留的開頭時，`build` 報錯，要改名再發佈。
- 階段 3b 之前的加工版本沒有平台 part，照樣讀得到。

已知的限制：頁之間連結的路徑含目標頁的 `kind` 與鍵。連結的那一頁不會因為目標頁的分級較嚴而提高分級。

### 3.3 embedding 管理與 ontology 管理

兩者用同一個模式：

- 對（artifact 版本，參考版本）執行一個動作。
- 這個動作可以重複執行。同一對輸入執行多次，結果相同。
- embedding 的參考是 model。ontology 的參考是字典 artifact 的版本。
- 參考換版時，平台重跑這個動作。

embedding 已照這個模式實作：換 model 後再執行 `artifact.build`，平台只重算 `rag_chunks`，並產生新的加工版本。平台還不會自動重跑。embedding 服務一次只提供一個 model。換掉服務的 model 之後，建向量時用舊 model 的加工版本只能用關鍵字查。

ontology 管理就是 annotation。平台比對 alias，把結果寫進 part 旁邊的附表。原文不動。

研究紀錄對這個模式有幾項建議，需求方還沒有逐項決定：冪等的鍵要加 annotation 程式的版本、寫完再切換生效的版本、向量過濾要用 ARRAY 欄位。見 [`../experiments/ontology-research.md`](../experiments/ontology-research.md)。

### 3.4 擴增 meta type 的 MCP

現有的 query 操作加一個 concept 選項。回應列出展開的 concept 與 alias。

現在 Agent 要自己呼叫 `kmp.dictionary.expand`，再用每個 alias 各送一次 query（[`../interfaces/ontology-dictionary.md`](../interfaces/ontology-dictionary.md) 第 6 節）。加了 concept 選項後，平台可以用 annotation 找出 part 裡對到該 concept 的項目。參數的名稱、哪些操作加、怎麼過濾都還沒設計。

## 4. 現況對照表

下表對照每個步驟現在誰做、在哪一步，以及新方向要改成什麼。「現在」一欄依 2026-12-23 的程式。publish、版本的狀態、embedding 與 release 四列依 2026-12-25 的程式。

| 步驟 | 現在誰做、在哪一步 | 新方向要改成什麼 |
|---|---|---|
| 產生第一階段的 artifact | pipeline 的 Compose plugin 產生紀錄。呼叫方用 `artifact.publish_parts` 指定 part 清單，一次發佈 | 不變 |
| 人工驗證 | 沒有。publish 時每個項目的審核狀態寫死為 `auto-passed`（`artifact.py`）。審核提案 `review-before-publish` 沒有實作 | publish 之前要有核准動作與紀錄（D234） |
| publish | `artifact.publish_parts` 存內容快照，記下內容版本，把 `current` 指到它。它不建 part 的位置，也不動 `released`（已實作）。data provider 接著呼叫 `artifact.build` 做加工版本 | publish 之後由平台接著加工 |
| 版本的狀態 | 內容版本沒有狀態欄位。加工版本有完成時間，沒有完成的讀不到（`control.artifact_builds`）。版本號與加工版本的編號都不重複使用（已實作） | 每個版本有狀態，依流程前進（工作包 3.1） |
| OKF 轉換 | `artifact.build` 對每份 artifact 都轉（已實作，D215、D237）。輸入是內容快照。結果是同一份 artifact 的四個平台 part。Compose plugin `core.compose.okf_any` 與 `core.compose.rag_any` 還在，規則相同，預設 pipeline 不再用它們 | 不變 |
| embedding | 在 `artifact.build` 裡面做，不在 publish（已實作）。只對 `rag_chunks` 建向量（D237）。第一階段的 retrieval part 只有關鍵字索引。model 記在加工版本的 part 上（`artifact_build_parts.embed_model`）。換 model 時做新的加工版本，不用重新 publish | 參考換版時自動重跑 |
| ontology 管理 | 沒有 annotation。字典第 1、2 期只做字典 artifact 與 SDK 的 `expand`，由 Agent 在 query 時展開 | 平台對（artifact 版本，字典版本）做 annotation，寫進 part 旁邊的附表（工作包 3.3） |
| release | data provider 呼叫 `artifact.release` 移動 `released`，每次移動都記錄。MCP 與 `access.py` 預設讀 `released`，`名稱@版本` 只接受 release 過的版本。指標指向完成的加工版本（D236，已實作）。平台沒有檢查呼叫者是誰 | 撤回時清空指標 |
| MCP 的 concept 選項 | 沒有。MCP 有 10 個操作：`discover`、`describe`、`search`、`select`、`list`、`read`、`match`、`traverse`、`follow`、`trace`。這些操作都沒有 concept 參數 | query 操作加 concept 選項（工作包 3.4） |
| MCP 的 grant 檢查 | 沒有。`mcp_server.py` 寫明只供本機示範、沒有權限把關，只走 stdio | 不在這次的四個工作包裡。release 過濾不等於 grant 檢查 |

### 4.1 讀程式時發現的其他差異

1. **grant 檢查只在舊的路徑上。** `access.py` 的 `query` 與 `trace` 會查成員與 grant，也寫 audit。但是它們只讀舊式的 chunk set（一個版本一個 collection）。由 part 組成的 artifact 只經 `mcp_server.py` 讀，那一條路徑沒有 grant 檢查。
2. **撤回過濾沒有接上。** `mcp_server.py` 的 `HIDDEN` 是空的。撤回的項目在 MCP 上仍讀得到。
3. **D181 的理由會受影響。** D181 不選「發佈後轉換」，因為平台缺少掃描已發佈 part 的操作。已解決：`artifact.build` 讀內容快照，不讀已發佈的 part（工作包 3.2）。
4. **OKF 的 `search` part 不產生。** 全文檢索只用 `rag_chunks`（D237）。檢索的比較見 [`../experiments/rag-conversion.md`](../experiments/rag-conversion.md) R7。需求方已決定不保留（D242）。接上 embedding 服務後再比較一次。
5. **embedding 的快取不清。** `gateway.embed` 把每段的向量存進 project 的快取，不清（D211）。換 model 重跑時，舊 model 的快取仍留著。
6. **`current` 曾是唯一的指標。** 2026-12-25 已加上 `released` 欄位與 `control.artifact_releases` 表，分開「最新 publish」與「已 release」。
7. **字典也是 artifact。** 字典 artifact 也會經過同一個流程。字典自己要不要轉 unified OKF、要不要做 ontology 管理，還沒定。

## 5. 可能受影響的檔案

這些改動會動到平台核心。**下列檔案要使用者同意後才改。**2026-12-25 使用者同意後，publish 與 release 分開、兩層版本的部分已改完。

| 檔案 | 可能的改動 |
|---|---|
| `packages/kmp-platform/src/kmp_platform/artifact.py` | 版本狀態（從 publish 拿掉 embedding、加工時做 OKF 轉換已完成） |
| `packages/kmp-platform/src/kmp_platform/control.py` | 版本狀態的欄位、核准紀錄、embedding 與 annotation 的執行紀錄 |
| `packages/kmp-platform/src/kmp_platform/formats.py` | 另外寫入向量、annotation 的附表、依 concept 過濾 |
| `packages/kmp-platform/src/kmp_platform/mcp_server.py` | query 加 concept 選項 |
| `packages/kmp-platform/src/kmp_platform/gateway.py` | embedding 的呼叫方式與快取 |
| `plugins/compose_okf_any/`、`plugins/compose_rag_any/` | 已完成：規則搬到 SDK 的 `kmp.okf_any` 與 `kmp.chunking` |
| `packages/kmp-sdk/src/kmp/okf.py`、`packages/kmp-sdk/src/kmp/dictionary.py` | 共用的轉換與比對程式 |
| `packages/kmp-dagster/` | publish 之後的步驟可能由 Dagster 排程 |
| `spec/A1-contract-and-interfaces.md` | 版本狀態、release、MCP 的 concept 選項 |
| `openspec/changes/define-artifact-formats/`、`access-four-formats/`、`review-before-publish/` | 與新流程衝突或重疊的部分 |
| `samples/graphrag/okf_any.py`、`samples/graphrag/e2e.py`、`samples/dictionary/demo.py` | 示範的流程 |
| `packages/kmp-platform/pyproject.toml` | 已排除 `pymilvus` 3.0.6。該版曾含惡意程式。目前鎖定 3.0.4，不受影響 |
| `tests/` | 對應的測試 |

上表是讀程式後的推估。實際的範圍要等設計定了才知道。
