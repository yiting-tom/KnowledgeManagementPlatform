## ADDED Requirements

### Requirement: Cluster 的輸出與單元並存
Cluster 階段有 plugin 時，下游階段 SHALL 同時讀得到 Cluster 產出的 `core/relation` 與 Densify 的單元。關閉 Cluster 的 plugin 時 pipeline SHALL 仍可走完。

#### Scenario: 安裝分群 plugin 後發佈
- **WHEN** 安裝 Cluster plugin 並執行 pipeline、發佈
- **THEN** 發佈的 chunk 數量與安裝前相同

#### Scenario: 關閉分群
- **WHEN** project 關閉 Cluster plugin 後重跑
- **THEN** pipeline 走完，chunk 不帶主題名稱
