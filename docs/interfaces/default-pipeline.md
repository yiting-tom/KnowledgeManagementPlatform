# 預設 pipeline：主題分群、主題綜合、知識 Compose

給 pipeline 提供者。本文說明預設 pipeline 的後半段：三個 plugin 怎麼分工、彼此的契約、設定與限制。怎麼跑、怎麼調整見 [`samples/pipeline/README.md`](../../samples/pipeline/README.md)。決策見根目錄 `design-notes.html` 的 D197–D204。

## 1. 全貌

```
PPTX／PDF → Extract → Densify ─┬─ core/unit.page@0、core/unit.fact@0 ───────────────┐
                               └→ core.cluster.topics → core/relation@1 ─────────────┤
                                  core.synthesize.topics → core/knowledge.insight@0 ─┤
                                                                                     ↓
                     core.compose.knowledge → topics、insights、evidence 三個部件的紀錄
                     core.compose.okf_any（conversions 的 label: knowledge）→ <project>/okf-knowledge
                     core.compose.rag_any（同一份 sources，label: knowledge）→ <project>/rag-knowledge
                     core.compose.chunks（只讀單元）→ <project>/naive-rag
```

- Cluster 與 Synthesize 的輸出疊在單元之上。下游同時讀得到關係、知識與單元（D198）。
- 三個 plugin 都是選用的（`optional: true`），處理單位都是 `project`。關掉任何一個，pipeline 照常走完。
- 通用 OKF Compose 的轉換規則沒有改。主題頁是它對 graph 部件的一般處理：一個點一頁，指到這個點的段落併進這一頁（D182、D192）。

## 2. 三個 plugin

### 2.1 `core.cluster.topics`（Cluster）

| 項目 | 內容 |
|---|---|
| 輸入 | `core/unit.fact@0`（預設）。設定 `unit: page` 時改用 `core/unit.page@0` |
| 輸出 | `core/relation@1`，一群一筆。只有一個成員的群不產出 |
| 做法 | 擬主題（每批一次）→ 合併同義的提議（多批時）→ 歸類（每批一次）。全部由 LLM 做，程式核對 |
| 程式核對 | 每個單元恰好出現一次、主題代號存在。不通過時附上問題重問一次。仍不通過的單元不歸群，記 warning `unit_not_grouped` |
| 沿用 `prev` | id 沒變的單元（id 是內容的雜湊）留在原群，不再問 model。只問新的、改過的、上次沒成群的單元 |
| 群的鍵 | `label`。名稱正規化（NFKC、小寫、去掉空白）後相同的主題視為同一個，保留排序在前的寫法 |
| `origin` | 這次執行問過 model 時是 `model`。全部沿用上一次的群時是 `program` |

提示詞固定排序，`temperature` 為 0。同樣的輸入命中 gateway 的快取。每次執行另記一筆 info `model_calls`：各步驟的呼叫數、重問數、提示字數的最大值與中位數。

### 2.2 `core.synthesize.topics`（Synthesize）

| 項目 | 內容 |
|---|---|
| 輸入 | `core/relation@1` 與它的成員單元 |
| 輸出 | `core/knowledge.insight@0`，一句一筆 |
| 種類 | `summary`（這個主題講了什麼，一群最多一筆）、`point`（一個重點）、`conflict`（不同出處互相矛盾，只標出、不判斷誰對） |
| `support` | 只放引用的事實。所屬的群以 `payload.topic` 表示 |
| 程式核對 | 種類合法。引用的代號存在於這一批。陳述與 note 的數字與代號出自引用的事實（`kmp.reading.unsupported`）。conflict 至少引用兩筆，且出處（來源、頁）不同。summary 最多一筆。每筆事實不是被引用就是列入 `dropped` |
| 不通過 | 附上問題重問一次。仍不通過的陳述丟棄，記 warning `insight_rejected` |
| 交代 | 不屬於任何群的單元、群的 relation 本身列入捨棄清單 |

### 2.3 `core.compose.knowledge`（Compose）

| 部件 | 型別 | 紀錄 |
|---|---|---|
| `topics` | graph | 一群一點：`key` 是 `label`，`kind` 是 `topic`，`props` 是 `title`、`description`、`members`（成員數）、`review`（`none`） |
| `insights` | retrieval（`part: insights`） | 一句知識一段。`refs` 指到該群的點。文字的第一行是「# 摘要（模型綜合，未經審核）」這類標題 |
| `evidence` | retrieval（`part: evidence`） | 群裡的每個單元一段。`refs` 指到該群的點 |

`evidence` 讓 Synthesize 失敗或被關閉時，主題頁仍列出依據。

示範設定在 `core.compose.okf_any` 加一筆 `conversions`。`core.compose.rag_any` 用同一份 `sources`（D205），轉出的檢索段落發佈成 `<project>/rag-knowledge`，說明見 [`generic-rag-compose.md`](generic-rag-compose.md)：

```yaml
conversions:
  - label: knowledge
    sources:
      - {name: topics, type: graph, composer: core.compose.knowledge}
      - {name: insights, type: retrieval, composer: core.compose.knowledge, label: insights}
      - {name: evidence, type: retrieval, composer: core.compose.knowledge, label: evidence}
```

通用 OKF Compose 轉出的主題頁：

- 路徑是 `topics/topic/<label>.md`。
- 開頭是點的欄位表（含 `review | none`）。
- 「段落」一節先列 `insights`，再列 `evidence`。同一部件內依紀錄的 id 排序。
- 每段帶來源註腳。知識的註腳只到它引用的頁。
- 一頁的段落超過 50 段時，完整清單寫進 CSV 附件（D191）。

## 3. 三份契約

換掉 Cluster、Synthesize，或自己寫讀這些紀錄的 Compose 時，遵守這三份契約。前兩份的 schema 在 `kmp.types.SCHEMAS`，框架在提交前驗證。

### 3.1 群組：`core/relation@1`

```jsonc
{ "origin": "model",            // 必填：model、program 等（A1 第 2 節）
  "kind": "related",            // same、related、conflict、supersede 之一。分群只用 related
  "members": ["…/u-1a2b", "…/u-3c4d"],   // 兩個以上單元的 id
  "label": "腔體漏率",           // 主題名稱，project 內唯一。也是主題頁的檔名
  "note": "腔體漏率的量測與異常" }
```

`support` 就是成員。一個單元至多屬於一群。

### 3.2 知識：`core/knowledge.insight@0`

```jsonc
{ "origin": "model",
  "kind": "point",              // summary、point、conflict 之一
  "statement": "一句完整的陳述",
  "topic": "腔體漏率",           // 所屬群的 label
  "note": "conflict 時說明各方說法" }   // 選填
```

`support` 是引用的單元。數字與代號要出自它們。

### 3.3 知識 Compose 的部件

部件名 `topics`、`insights`、`evidence`，`part` 標籤 `insights`、`evidence`，點的 `kind` 是 `topic`，OKF 轉換的 label 是 `knowledge`，成品名 `<project>/okf-knowledge`。改了任何一個，取用方的連結與查法就會變。

## 4. 設定

| Plugin | 鍵 | 預設 | 說明 |
|---|---|---|---|
| `core.cluster.topics` | `unit` | `fact` | 分群的對象：`fact` 或 `page` |
| | `model`、`max_tokens` | 見 `defaults.yaml` | 只能用 manifest 列出的 model |
| | `batch_chars` | 12000 | 一批單元或主題提議的字數上限 |
| | `prompt_chars` | 40000 | 一次呼叫整個提示的上限 |
| | `propose.prompt`、`merge.prompt`、`assign.prompt` | 見 `defaults.yaml` | 可用 `{topics}`、`{units}`、`{proposals}` |
| `core.synthesize.topics` | `model`、`max_tokens`、`batch_chars`、`prompt_chars` | 同上 | |
| | `prompt`、`summary.prompt` | 見 `defaults.yaml` | 可用 `{topic}`、`{kinds}`、`{facts}`、`{statements}` |
| `core.compose.knowledge` | （無） | | 部件名是契約，不由設定改變 |

輸出的格式、知識的種類與程式核對寫在程式裡，設定改不了（D122）。

## 5. 上下文長度

需求方問過：「這樣 context 會爆炸嗎」。答案：每次呼叫的大小有上限，大的群分批處理。

| 呼叫 | 送出的內容 | 上限 |
|---|---|---|
| 擬主題 | 提示詞、現有的主題清單、一批單元 | 一批 `batch_chars` |
| 合併主題 | 提示詞、現有的主題清單、一批提議 | 一批 `batch_chars` |
| 歸類 | 提示詞、全部主題清單、一批單元 | 一批 `batch_chars` |
| 綜合（每批） | 提示詞、主題、一批事實 | 一批 `batch_chars` |
| summary（多批時） | 提示詞、主題、各批通過核對的句子 | 句子合計 `batch_chars` |

1. 送出前估計。兩個 plugin 都在送出前算整個提示的字數。超過 `prompt_chars` 時不送出，記 warning `prompt_too_long`。
2. 上限的依據。預設 model 的上下文約 200k token。中文一字約一個 token（推估）。40,000 字加上回覆的 `max_tokens` 遠低於上限。`batch_chars` 沿用原型 KE 的 12,000 字。
3. 單一單元太長。送出的文字截到 `batch_chars`，記 warning `unit_clipped`。support 仍指向它。
4. 切批。事實依固定順序依序裝滿：加入的時間（`version.at`）、來源、頁、id。同樣的輸入得到同樣的批。
5. 大的群。一群超過一批時，每批各自產生 point 與 conflict，各自核對，引用只能指向該批。summary 由各批的句子產生。它的 support 是那些句子引用的事實的聯集，數字與代號也以聯集核對。
6. 新增事實。新的事實排在最後，前面裝滿的批不變，命中快取。有新成員的群重問最後一批、新增的批與 summary。一筆新事實通常讓一個群多問 1 批加 1 次 summary（只有一批時就是那一批）。例外：群由一批變成兩批以上時，允許的種類少了 summary，提示全部改變，所有批都重問一次。
7. 分群的批。Cluster 的擬主題、合併、歸類都分批。

已知的限制：

- 跨批的衝突：兩筆矛盾的事實落在不同批時，可能偵測不到。升級路徑：以各批的句子再問一次跨批的衝突，或先依對象（代號、機台）排序再切批。
- summary 的輸入太長：各批的句子合計超過 `batch_chars` 時不產生 summary，記 warning `summary_skipped`。升級路徑：句子也分批，逐層綜合到剩一句。
- 主題清單太長：歸類時整份主題清單放進每一批。超過 `prompt_chars` 時那一批不送出，那些單元這次不歸群。依預設值推估約 600 個主題到上限（每個主題約 40 字，推估）。升級路徑：兩層歸類（先挑候選主題，再歸類）。
- 合併只做一輪：落在不同批的同義提議不會合併，只有正規化後同名的會。
- `version.at` 在單元換 rev 時會改變，順序可能跟著變，那時批也會變。

## 6. 未經審核的標示

這一版沒有審核流程（D146 是提案，未實作）。需求方同意發佈未經審核的綜合內容，但每一頁要標明（D201）。

- 主題頁的欄位表有 `review | none`。
- 每段知識的標題寫「模型綜合，未經審核」。這段文字也在 `search` 部件的段落裡。
- 發佈時每筆 item 的 `review` 仍是平台既有的 `auto-passed`（A1 3.5 的實作現況）。

## 7. 沒有做的事

- embedding 分群、處理單位 `group`、審核流程。
- `same`、`supersede` 關係，主題的合併與拆分，次要主題，實體頁。
- 趨勢這種知識。
- chunk 帶所屬的主題（`cluster-semantic-groups` 原提案的 3.1）。
- 分群品質的標準答案只有合成語料（`tests/test_knowledge.py`）。真實文件的評分要人標註，評分程式是 `samples/pipeline/score.py`。

## 8. 驗證

- 單元測試用假的 model（`tests/test_knowledge.py`、`tests/test_platform.py`）。涵蓋：恰好一群、主題存在、重問、沿用 `prev`、引用與數字核對、conflict 的來源條件、交代、分批、Synthesize 失敗時依據仍在、整條通過 `okf.check`。
- 真實模型的實跑（2026-12-18，3 份合成 PPTX，量測一次）：見 [`../experiments/default-pipeline.md`](../experiments/default-pipeline.md) E5、E6。第一次 181 筆事實分成 9 群，加入第三份後 18 群，舊單元都留在原群。沒有一次呼叫超過字數上限。
- 實跑看到的品質問題（人工觀察一頁）：point 大多一筆事實一句，沒有濃縮。改善方向列在 E5，還沒有做。
