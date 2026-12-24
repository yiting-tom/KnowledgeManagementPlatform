## Why

需求方原話：「先做一個通用版本的 cluster和synthesize後面可以直接接通用版okf」「應該說基於目前的通用pptx pdf增加」「我想先建立完整pipeline 有需求的人再調整或自己開發取用」。

分群（`cluster-semantic-groups`）產出群組，但沒有下游使用它。這個變更補上 Synthesize 與一個知識 Compose，並把整條接成一條可以直接使用的預設 pipeline：PPTX／PDF → Extract → Densify → Cluster → Synthesize → 知識 Compose → 通用 OKF Compose → 依主題分頁的 OKF 成品。

## What Changes

- 新增 Synthesize plugin `core.synthesize.topics`：每個群綜合成幾句知識（`core/knowledge.insight@0`），種類只有 summary、point、conflict。程式核對引用、數字與代號、conflict 的出處、交代，不通過重問一次。
- 新增 Compose plugin `core.compose.knowledge`：群 → graph 部件 `topics` 的點，知識 → retrieval 部件 `insights`，群的單元 → retrieval 部件 `evidence`。點帶 `review: none`。
- 通用 OKF Compose 的轉換規則不改。示範設定加一筆 `conversions`（label `knowledge`），成品 `<project>/okf-knowledge`。
- `core/knowledge.insight@0` 的 schema 寫進 `kmp.types`，框架驗證。
- 框架：Synthesize 的輸出也疊在單元之上（與 Cluster 相同）。
- `core.compose.chunks` 不再宣告讀 `core/knowledge.*@0`。
- 字數預算：Cluster 與 Synthesize 都分批，送出前檢查提示的長度。
- 範例：`samples/pipeline/`（`run.py`、`measure.py`、`score.py`、`README.md`）。

## Capabilities

### New Capabilities
- `synthesize-topics`：群 → 知識，程式核對，分批。
- `knowledge-compose`：群與知識 → 三個部件 → OKF 主題頁，未經審核的標示。

### Modified Capabilities
- `platform-slice`：Synthesize 有 plugin 時，下游仍讀得到群與單元。

## Impact

- 新增 `plugins/synthesize_topics/`、`plugins/compose_knowledge/`、`samples/pipeline/`。
- `packages/kmp-sdk/src/kmp/types.py`、`packages/kmp-platform/src/kmp_platform/pipeline.py`（`_inputs`）、`packages/kmp-dagster`（`_upstream` 畫圖）、`plugins/compose_chunks/manifest.yaml`。
- `spec/A1-contract-and-interfaces.md` 第 2、5 節。`design-notes.html` D197–D204。
- 每個 project 多出綜合的 model 呼叫：每群至少一次，大的群每批一次加一次 summary。
- 不在範圍內：embedding 分群、處理單位 `group`、審核流程、`same` / `supersede`、主題的合併與拆分、次要主題、實體頁、趨勢。
