## Why

統一 OKF Compose 讓任何成品轉成 OKF 成品。需求方要同樣的目標用在檢索：任何成品（由 graph、rdb、files、retrieval 四種部件型別組成，不論內容）都能轉成可以混合檢索的成品。現有的 Naive RAG 與 Hybrid Search RAG 成品只用 `core.compose.chunks` 的頁單元，一頁一段，不能回到原紀錄。

## What Changes

- 新增 Compose plugin `core.compose.rag_any`（`plugins/compose_rag_any/`）：讀同一個 project 中其他 Compose 的紀錄，只看部件型別，輸出 `core/chunk@0` 段落，發佈成 retrieval 部件 `chunks`。
- 新增 SDK 模組 `kmp.chunking`：段落規則與共用的讀取邏輯（選紀錄、型別表、標題順序）。`core.compose.okf_any` 的行為與輸出不變。
- 設定 `conversions` 的 `sources` 與 `core.compose.okf_any` 相同。提示只有 `title` 與 `skip`。
- 預設 pipeline 多發佈 `<project>/rag-knowledge`。示範 `samples/graphrag/rag_any.py` 發佈 `rag-graphrag`、`rag-aas`。
- 平台核心不改。批次建向量、快取清理、分批寫入暫緩（D211）。

## Capabilities

### New Capabilities
- `rag-compose`：任何成品的部件 → 檢索段落，四條規則、段落鍵、`src` 回指、四個保證。

### Modified Capabilities

## Impact

- 新增 `plugins/compose_rag_any/`、`packages/kmp-sdk/src/kmp/chunking.py`、`samples/graphrag/rag_any.py`、三個測試檔。
- `samples/graphrag/e2e.py`（`RAG_CONVERSIONS`、`rag_any`、`clean`）、`samples/pipeline/run.py`。
- 同時裝 `core.compose.okf_any` 時，兩者互讀，以 manifest 的 `before` 排序。`okf_any` 會多跑一次，紀錄的 rev 加 1，內容不變。
- `design-notes.html` D205–D211。不在範圍內：去重、OKF 2c 改用段落規則、真實向量的評估、大成品的平台發佈。
