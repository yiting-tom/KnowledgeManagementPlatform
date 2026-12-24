## Why

Pipeline 的 Cluster 與 Synthesize 兩個階段目前沒有任何 plugin，單元從 Densify 直接到 Compose。跨頁、跨文件講同一件事的內容彼此沒有關聯：檢索只能逐筆比對文字，之後要做「一個主題一則知識」（Synthesize）或依主題整理的輸出（D50 的 OKF）也沒有依據。原型 KE 已經驗證過以 LLM 歸主題（不用 embedding）可行。

## What Changes

- 新增 Cluster plugin `core.cluster.topics`：讀整個 project 的 Densify 單元，由 LLM 依語意分群，每一群產出一筆群組 record（`core/relation@1`，`kind: related`，帶成員、主題名稱與一句說明）。
- 程式核對 model 的回覆：每個單元恰好歸到一群、成員都存在、主題名稱不重複。不通過時重問一次，仍不合格的單元不歸群並留下 warning。
- 重跑時沿用既有的主題：內容沒變的單元留在原來的群組，只有新的或改過的單元才問 model。
- `core/relation@1` 的 payload 定義寫進 A1 與 `kmp.types`，由框架驗證。
- 框架：Cluster 的輸出是加在單元之上，下游階段同時讀得到單元與群組。
- Chunk 帶上所屬群組的主題名稱（`topic`），檢視頁可以依群組列出單元。
- 需求方的描述是「讀 chunks」；在本平台 chunk 是最後一個階段（Compose）的輸出，Cluster 在它之前，所以讀的是 chunk 的來源：Densify 單元。目前一個單元對應一個 chunk，分群的對象相同。

## Capabilities

### New Capabilities
- `cluster-topics`: 以 LLM 把單元分成有名稱的群組、回覆的程式核對、重跑時的穩定性。

### Modified Capabilities
- `platform-slice`: Cluster 階段有 plugin 時，下游仍讀得到 Densify 單元。

## Impact

- 新增 `plugins/cluster_topics/`。
- `packages/kmp-platform/src/kmp_platform/pipeline.py`（Cluster 的輸出與單元並存）、`packages/kmp-sdk/src/kmp/types.py`（`core/relation@1` 的 schema）。
- `plugins/compose_chunks`（chunk 的 `topic`）、`show` 檢視頁。
- `spec/A1-contract-and-interfaces.md` 第 2 節；`design-notes.html` 記 D144。
- 每個 project 多出分群的 model 呼叫：第一次約為「單元總字數 ÷ 每批字數」的兩倍，之後只處理新增的單元。
- 不在範圍內：Synthesize 的 plugin（一群一則知識）、處理單位 `group`（D114）、主題清單的人工核准、跨 project 的分群（D20）、`same` / `conflict` / `supersede` 三種關係的判定。

> 2026-12-18：已實作，D144 由 D199 確認。「Chunk 帶上所屬群組的主題名稱」不做（D202）。Synthesize 與預設 pipeline 見變更 `synthesize-default-pipeline`。
