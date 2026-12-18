## ADDED Requirements

### Requirement: Synthesize 的輸出與群、單元並存
Cluster 或 Synthesize 階段有 plugin 時，框架找上游時 SHALL 在讀到這兩個階段的輸出後繼續往前讀。Synthesize 的 plugin SHALL 讀得到 Cluster 的輸出與單元；Compose 的 plugin SHALL 讀得到 Cluster、Synthesize 的輸出與單元。兩個階段都沒有 plugin 時，下游的輸入 SHALL 與先前相同。

#### Scenario: 裝了 Cluster 與 Synthesize
- **WHEN** 安裝 Cluster 與 Synthesize 的 plugin 並執行 pipeline
- **THEN** 既有的 chunk 不重跑、內容不變，Compose 讀得到群、知識與單元
