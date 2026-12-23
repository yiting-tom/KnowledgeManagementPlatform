## ADDED Requirements

### Requirement: 擬主題時單一來源不主導
擬主題時每個來源 SHALL 最多取 `propose_per_source` 筆事實，依頁平均抽取。歸類 SHALL 仍處理全部事實。Cluster SHALL 留三個 info：每個主題的來源數、單一來源主題的比例、各來源佔擬主題批次的比例。

#### Scenario: 一份大表與二十份簡報
- **WHEN** 一份大表有 3,000 筆事實，二十份簡報各有 30 筆
- **THEN** 大表佔擬主題批次的比例不超過 `propose_per_source` 所決定的份量，三個 info 都存在

### Requirement: 合併重複做到沒有相似的主題
Cluster SHALL 重複合併主題，直到沒有相似度達到門檻的配對。有 `ctx.embed` 時 SHALL 用主題名稱與說明的 embedding 的 cosine，沒有時 SHALL 用字元 2-gram 的 Jaccard。新主題 SHALL 和沿用的舊主題一起比對。只有一批時 SHALL 也合併。單一來源主題的比例超過 `reorg_single_source_ratio` 時，舊主題之間 SHALL 也比對並合併，並留 `topics_reorganized`。

#### Scenario: 只有一批
- **WHEN** 一個 project 的事實只切出一批，擬出兩個意思相同的主題
- **THEN** 兩個主題被合併

### Requirement: 主題太多時先挑候選
主題清單超過 `prompt_chars` 時，Cluster SHALL 先為每筆事實挑 `assign_candidates` 個候選主題，再由 LLM 在候選中選一個。每次歸類的提示 MUST NOT 超過 `prompt_chars`。

#### Scenario: 800 個主題
- **WHEN** 主題清單有 800 個主題
- **THEN** 沒有任何一批因為提示太長而被略過
