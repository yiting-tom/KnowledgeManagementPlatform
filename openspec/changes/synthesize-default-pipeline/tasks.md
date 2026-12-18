## 1. 契約與框架

- [x] 1.1 `core/knowledge.insight@0` 的 schema 加進 `kmp.types`，A1 第 2 節補上說明
- [x] 1.2 `pipeline._inputs`：Synthesize 的輸出與群、單元並存；先寫失敗的測試
- [x] 1.3 `kmp_dagster._upstream` 畫出正確的上游，新的 plugin 出現在 asset 定義中

## 2. Plugin

- [x] 2.1 `plugins/synthesize_topics`：分批、程式核對、重問一次、summary 由各批的句子產生
- [x] 2.2 `plugins/compose_knowledge`：三個部件、`review: none`
- [x] 2.3 `core.compose.chunks` 去掉 `core/knowledge.*@0`
- [x] 2.4 單元測試（假的 model）：引用與數字核對、conflict 的出處、交代、分批、Synthesize 失敗時依據仍在、整條通過 `okf.check`

## 3. 預設 pipeline

- [x] 3.1 `samples/pipeline/run.py`（build、profile、query、clean）、`README.md`（三種調整層次、三份契約、上下文長度）
- [x] 3.2 `samples/pipeline/score.py`（BCubed）與合成語料的檢查
- [x] 3.3 平台上以替身跑通整條：發佈、MCP 讀回、`okf.check`
- [ ] 3.4 真實模型實跑 `pipeline-demo`（2026-12-18 模型閘道連不上，沒有實跑；步驟見 `docs/experiments/default-pipeline.md` E3）

## 4. 文件

- [x] 4.1 `design-notes.html` D197–D204、`docs/interfaces/default-pipeline.md`、`docs/experiments/default-pipeline.md`
- [x] 4.2 索引與階段說明同步
