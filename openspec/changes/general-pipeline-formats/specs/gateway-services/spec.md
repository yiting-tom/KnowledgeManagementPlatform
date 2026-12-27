## ADDED Requirements

### Requirement: OCR 服務斷線時之後重試
gateway 的 OCR、表格辨識、文件解析呼叫在重試後仍逾時、連不上、回 429 或 5xx 時，SHALL 丟出 `ServiceUnavailable`。框架 SHALL 把這個處理單位記為 `unavailable` 並保留待處理，不論斷線幾次都 MUST NOT 改記為失敗（D253）。服務回 4xx（429 除外）時 SHALL 照原樣丟出原本的錯誤。

#### Scenario: OCR 服務暫時不在
- **WHEN** 處理一張影像時 OCR 服務連不上
- **THEN** 這個處理單位的狀態是 `unavailable`，服務恢復後同一個單位被執行並成功

#### Scenario: OCR 拒絕一張圖
- **WHEN** OCR 服務對一張圖回 400
- **THEN** gateway 丟出原本的 HTTP 錯誤，不是 `ServiceUnavailable`

### Requirement: plugin 經 ctx 呼叫 embedding
有設定 embedding 服務時，`StageContext` SHALL 提供 `embed(texts)`，經 gateway 回傳每段文字的向量，並受同一個並行上限限制。沒有設定時 `ctx.embed` SHALL 是 None。plugin MUST 在 `ctx.embed` 是 None 或不存在時仍能完成。

#### Scenario: 沒有設定 embedding
- **WHEN** 環境沒有 embedding 服務，Cluster 執行
- **THEN** `ctx.embed` 是 None，Cluster 改用字元 n-gram 並完成
