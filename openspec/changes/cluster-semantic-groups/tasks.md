## 1. 契約與框架

- [ ] 1.1 `core/relation@1` 的 payload schema 加進 `kmp.types`（`kind`、`members`、`label`、`note`），A1 第 2 節補上說明
- [ ] 1.2 `pipeline._inputs`：Cluster 的輸出與上游單元並存；測試「有 Cluster plugin 時 Compose 仍讀得到單元」
- [ ] 1.3 確認處理單位 `project` 的 plugin 拿得到自己上一次的輸出（`prev`）

## 2. 分群 plugin

- [ ] 2.1 `plugins/cluster_topics`：manifest、預設設定（model、每批字數、`unit`、兩段提示詞）
- [ ] 2.2 擬主題：依文件分批、合併同義的提議；回覆以 JSON Schema 限定
- [ ] 2.3 歸類與程式核對：恰好一次、代號存在、名稱唯一；重問一次；`unit_not_grouped`
- [ ] 2.4 沿用 `prev`：指紋沒變的成員不再問 model，既有主題優先
- [ ] 2.5 單元測試（假的 model 回覆）：正常分群、重複歸類、不存在的代號、只有一個成員、加入新文件時不重問舊單元

## 3. 下游

- [ ] 3.1 `core.compose.chunks` 讀 relation，chunk 加 `topic`；文字不變
- [ ] 3.2 檢視頁依群組列出單元與未歸群的單元

## 4. 驗證與文件

- [ ] 4.1 假系統的完整測試通過，含關閉分群的情況
- [ ] 4.2 實際系統：`sample-02` 與 `sample-03` 分群，列出每群的成員、未歸群的比例、model 呼叫次數，交需求方檢視
- [ ] 4.3 實際系統只跑到 Cluster，檢查群組輸出（每個單元恰屬一組、標籤、成員）；Compose 的 chunk 文字與改動前逐筆相同（不跑端到端問答）
- [ ] 4.4 更新 `README.md`、`docs/architecture/README.md`、`design-notes.html`（D144 的狀態）
