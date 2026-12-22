# 平台流程：從 pipeline 結束到 release（2026-12-23 的方向）

| | |
|---|---|
| 狀態 | 方向已定（2026-12-23）。四個預設待確認。**全部還沒實作** |
| 讀者 | 平台開發者。想知道 artifact 到平台之後會經過哪些步驟的 pipeline 提供者與取用方 |
| 決策 | `design-notes.html` D215（已確認）、D216–D219（待確認） |
| 相關 | [`../interfaces/ontology-dictionary.md`](../interfaces/ontology-dictionary.md)（字典第 1、2 期）、[`../interfaces/generic-okf-compose.md`](../interfaces/generic-okf-compose.md)（現在的 OKF 轉換）、[`artifact-management.md`](artifact-management.md)（artifact 管理的現況） |

這一頁分三種內容。每一節的標題寫明它屬於哪一種：

- **已定的方向**：需求方在 2026-12-23 定的事。
- **待確認的預設**：設計者提出的預設。需求方還沒有確認，不可以當成已決定。
- **還沒實作**：規劃中的工作。程式裡還沒有。

## 0. 名詞

- pipeline：把文件一段一段處理成 artifact 的流程。
- plugin：pipeline 裡做一件事的程式。
- Compose：pipeline 的最後一個階段。Compose 把紀錄組成 artifact 的 part。
- artifact：pipeline 產出、給取用方讀的資料。artifact 有版本。
- part：artifact 的組成部分。
- meta type：part 的四種型別：retrieval（可搜尋的 chunk）、rdb（表格）、graph（關係圖）、files（檔案目錄）。
- chunk：retrieval part 裡的一段文字。
- OKF：一種知識檔案的格式。平台已有把任何 artifact 轉成 OKF 的程式（`core.compose.okf_any`）。
- unified OKF artifact：平台把一份 artifact 轉成 OKF 格式之後的 artifact。它由 meta type 的 part 組成。
- publish：平台把 artifact 的一個版本寫進 storage 的動作。
- release：平台讓 Agent 讀得到某個 artifact 版本的動作。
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

### 1.1 流程圖

```mermaid
flowchart LR
  P[pipeline 結束] --> A1[第一階段 artifact<br/>meta type 的 part]
  A1 --> PF[到平台]
  PF --> HV{人工驗證}
  HV -- 通過 --> PUB[publish]
  HV -- 不通過 --> X[不 publish]
  PUB --> OKF[平台轉成<br/>unified OKF artifact]
  OKF --> EMB[embedding 管理]
  EMB --> ONT[ontology 管理]
  ONT --> REL[release]
  REL --> MCP[Agent 經 MCP 讀取]
  DICT[(ontology 字典<br/>artifact)] -. 參考版本 .-> ONT
  MODEL[(embedding model)] -. 參考版本 .-> EMB
```

圖裡的步驟順序已定。每一步怎麼做，部分是待確認的預設（第 2 節），全部還沒實作（第 3 節）。

## 2. 待確認的預設

下列四項是設計者提出的預設。需求方還沒有確認。

| # | 預設 | 決策 |
|---|---|---|
| 1 | 第一階段的 artifact 與 unified OKF artifact 是同一份。unified OKF artifact 保留第一階段的全部 part。release 的只有它 | D216 |
| 2 | 人工驗證做成最簡單的核准動作與紀錄。不接簽核系統，不做審核介面 | D217 |
| 3 | embedding 從 publish 裡面拆出來，和 ontology 管理用同一個模式。換 model 時不用重新 publish | D218 |
| 4 | release 在這次範圍裡只做「標成已 release」的狀態。MCP 只讓 Agent 讀到已 release 的版本 | D219 |

每一項的選項與理由在 `design-notes.html`。下面是會受影響的地方：

- 預設 1：現在的 OKF 轉換輸出另一份 artifact，有 4 個 part（`bundle`、`links`、`search`、`catalog`）。合成一份時，OKF 的 part 名稱可能和第一階段的 part 名稱相同。合成一份的命名規則還沒有設計。
- 預設 2：`openspec/changes/review-before-publish/` 有一份審核提案（D146，提案）。它有候選版本、審核疊加層與審核頁。預設 2 比它小很多。兩者的關係待整合。
- 預設 3：D127（已確認）規定 publish 時建向量，model 記在版本上。預設 3 改變建向量的時間點。
- 預設 4：現在 publish 一完成，MCP 就讀得到新版本（第 4 節）。

## 3. 還沒實作：四個工作包

四個工作包都還沒實作。

### 3.1 artifact 版本的狀態與流程

每個 artifact 版本要有狀態，並依序前進。狀態的名稱與個數還沒定。依第 1 節的流程，可能的狀態是：到平台、已核准、已 publish、已轉成 unified OKF、embedding 完成、ontology 完成、已 release。

這個工作包也包含人工驗證的核准動作與紀錄（預設 2）。

### 3.2 轉成 unified OKF

平台在 publish 之後，呼叫現有的 OKF 轉換邏輯（`core.compose.okf_any` 的 `convert`）。平台對每份 artifact 都做，不由 pipeline 提供者設定。

要處理的事：

- 現在的 `convert` 讀同一個 project 裡 Compose 的紀錄，不讀已發佈的 artifact（D181）。D181 不選「發佈後轉換」的理由是：retrieval part 不能列舉，graph part 不能直接列出 edge，回應不帶 `lineage_ids`。平台的 publish 程式已經選出每個 part 的紀錄。平台可能可以把這些紀錄直接交給 `convert`，不必讀已發佈的 part。這一點還沒驗證。
- 現在的轉換設定 `conversions` 由 pipeline 提供者寫（D184）。平台自動轉時，要從 artifact 的 part 清單產生這份設定。
- `title` 等提示現在由 pipeline 提供者給。平台自動轉時，提示從哪裡來還沒定。

### 3.3 embedding 管理與 ontology 管理

兩者用同一個模式：

- 對（artifact 版本，參考版本）執行一個動作。
- 這個動作可以重複執行。同一對輸入執行多次，結果相同。
- embedding 的參考是 model。ontology 的參考是字典 artifact 的版本。
- 參考換版時，平台重跑這個動作。

ontology 管理就是 annotation。平台比對 alias，把結果寫進 part 旁邊的附表。原文不動。

研究紀錄對這個模式有幾項建議，需求方還沒有逐項決定：冪等的鍵要加 annotation 程式的版本、寫完再切換生效的版本、向量過濾要用 ARRAY 欄位。見 [`../experiments/ontology-research.md`](../experiments/ontology-research.md)。

### 3.4 擴增 meta type 的 MCP

現有的 query 操作加一個 concept 選項。回應列出展開的 concept 與 alias。

現在 Agent 要自己呼叫 `kmp.dictionary.expand`，再用每個 alias 各送一次 query（[`../interfaces/ontology-dictionary.md`](../interfaces/ontology-dictionary.md) 第 6 節）。加了 concept 選項後，平台可以用 annotation 找出 part 裡對到該 concept 的項目。參數的名稱、哪些操作加、怎麼過濾都還沒設計。

## 4. 現況對照表

下表對照每個步驟現在誰做、在哪一步，以及新方向要改成什麼。「現在」一欄依 2026-12-23 的程式。

| 步驟 | 現在誰做、在哪一步 | 新方向要改成什麼 |
|---|---|---|
| 產生第一階段的 artifact | pipeline 的 Compose plugin 產生紀錄。呼叫方用 `artifact.publish_parts` 指定 part 清單，一次發佈 | 不變 |
| 人工驗證 | 沒有。publish 時每個項目的審核狀態寫死為 `auto-passed`（`artifact.py`）。審核提案 `review-before-publish` 沒有實作 | publish 之前要有核准動作與紀錄（預設 2，待確認） |
| publish | `artifact.publish_parts` 寫入每個 part 的位置，再記下版本，同一步就把 `current` 指到新版本 | publish 只是流程中的一步，不再等於讓 Agent 讀得到 |
| 版本的狀態 | 沒有狀態欄位。`control.artifact_versions` 只有名稱、版本、位置、建立時間、embedding model | 每個版本有狀態，依流程前進（工作包 3.1） |
| OKF 轉換 | Compose plugin `core.compose.okf_any`，`optional: true`。pipeline 提供者在 project 設定 `conversions` 才會轉。輸入是同一個 project 的 Compose 紀錄（D181）。輸出另一份 artifact，有 4 個 part | 平台在 publish 之後對每份 artifact 都轉（D215）。是否合成一份 artifact 待確認（預設 1） |
| embedding | 在 `publish_parts` 裡面做。只對 retrieval part 建向量。model 記在 part 版本上（`artifact_part_versions.embed_model`）。換 model 要重新 publish 一個新版本 | 從 publish 拆出，對（artifact 版本，model）執行，可重複執行（預設 3，待確認） |
| ontology 管理 | 沒有 annotation。字典第 1、2 期只做字典 artifact 與 SDK 的 `expand`，由 Agent 在 query 時展開 | 平台對（artifact 版本，字典版本）做 annotation，寫進 part 旁邊的附表（工作包 3.3） |
| release | 沒有獨立的動作。publish 移動 `current`，MCP 預設讀 `current`，所以 publish 完成就讀得到 | 標成已 release 的狀態。MCP 只讓 Agent 讀已 release 的版本（預設 4，待確認） |
| MCP 的 concept 選項 | 沒有。MCP 有 9 個操作：`discover`、`describe`、`search`、`select`、`list`、`read`、`match`、`traverse`、`follow`。這些操作都沒有 concept 參數 | query 操作加 concept 選項（工作包 3.4） |
| MCP 的 grant 檢查 | 沒有。`mcp_server.py` 寫明只供本機示範、沒有權限把關，只走 stdio | 不在這次的四個工作包裡。預設 4 的 release 過濾不等於 grant 檢查 |

### 4.1 讀程式時發現的其他差異

1. **grant 檢查只在舊的路徑上。** `access.py` 的 `query` 與 `trace` 會查成員與 grant，也寫 audit。但是它們只讀舊式的 chunk set（一個版本一個 collection）。由 part 組成的 artifact 只經 `mcp_server.py` 讀，那一條路徑沒有 grant 檢查。
2. **撤回過濾沒有接上。** `mcp_server.py` 的 `HIDDEN` 是空的。撤回的項目在 MCP 上仍讀得到。
3. **D181 的理由會受影響。** D181 不選「發佈後轉換」，因為平台缺少掃描已發佈 part 的操作。新方向是發佈後轉換。實作時要決定讀紀錄或新增掃描操作（工作包 3.2）。
4. **OKF 的 `search` part 也要建向量。** unified OKF 的 `search` 是 retrieval part。現在它在自己的 publish 裡建向量。拆出 embedding 後，它跟著 embedding 管理走。
5. **embedding 的快取不清。** `gateway.embed` 把每段的向量存進 project 的快取，不清（D211）。換 model 重跑時，舊 model 的快取仍留著。
6. **`current` 是唯一的指標。** `control.artifacts` 只有 `current` 一欄。要分開「最新 publish」與「最新 release」，可能要加欄位或加表。
7. **字典也是 artifact。** 字典 artifact 也會經過同一個流程。字典自己要不要轉 unified OKF、要不要做 ontology 管理，還沒定。

## 5. 可能受影響的檔案

這些改動會動到平台核心。**下列檔案要使用者同意後才改。**這一輪只寫文件，沒有改任何檔案。

| 檔案 | 可能的改動 |
|---|---|
| `packages/kmp-platform/src/kmp_platform/artifact.py` | 版本狀態、publish 與 release 分開、從 publish 拿掉 embedding、publish 後呼叫 OKF 轉換 |
| `packages/kmp-platform/src/kmp_platform/control.py` | 版本狀態的欄位、核准紀錄、embedding 與 annotation 的執行紀錄、release 的指標 |
| `packages/kmp-platform/src/kmp_platform/formats.py` | 另外寫入向量、annotation 的附表、依 concept 過濾 |
| `packages/kmp-platform/src/kmp_platform/mcp_server.py` | 只讀已 release 的版本、query 加 concept 選項 |
| `packages/kmp-platform/src/kmp_platform/gateway.py` | embedding 的呼叫方式與快取 |
| `packages/kmp-platform/src/kmp_platform/access.py` | 只讀已 release 的版本（舊路徑） |
| `plugins/compose_okf_any/__init__.py` | 讓平台呼叫 `convert`，可能要搬到 SDK 或平台 |
| `packages/kmp-sdk/src/kmp/okf.py`、`packages/kmp-sdk/src/kmp/dictionary.py` | 共用的轉換與比對程式 |
| `packages/kmp-dagster/` | publish 之後的步驟可能由 Dagster 排程 |
| `spec/A1-contract-and-interfaces.md` | 版本狀態、release、MCP 的 concept 選項 |
| `openspec/changes/define-artifact-formats/`、`access-four-formats/`、`review-before-publish/` | 與新流程衝突或重疊的部分 |
| `samples/graphrag/okf_any.py`、`samples/graphrag/e2e.py`、`samples/dictionary/demo.py` | 示範的流程 |
| `tests/` | 對應的測試 |

上表是讀程式後的推估。實際的範圍要等設計定了才知道。
