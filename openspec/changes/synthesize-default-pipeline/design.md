## Context

決策記在 `design-notes.html` 的 D197–D204。契約與設定的說明在 `docs/interfaces/default-pipeline.md`。本文只列設計的骨架。

## Goals / Non-Goals

**Goals:**
- 一條不用改程式就能跑的 pipeline，最後產生依主題分頁的 OKF 成品。
- 每一段可以由設定調整、由別人的 plugin 取代，或只取用成品。
- 模型綜合的內容由程式核對，未經審核的要在頁上標明。

**Non-Goals:**
- 審核流程（`review-before-publish`）、處理單位 `group`、embedding 分群、趨勢、實體頁。

## Decisions

1. 三個 plugin 分工，知識 Compose 把群與知識排成部件，通用 OKF Compose 照既有規則轉成主題頁（D197）。
2. `_inputs`：Cluster 與 Synthesize 的輸出疊在單元之上（D198）。
3. 群的鍵是 `label`（D200）。
4. 未經審核的內容先發佈，點帶 `review: none`，知識段落的標題標明（D201）。
5. `core.compose.chunks` 不含知識（D202）。
6. 知識只有三種。`support` 只放引用的事實，群以 `payload.topic` 表示（D203）。
7. 字數預算與分批（D204）。

## Risks / Trade-offs

- [跨批的衝突偵測不到] → 寫在程式的 `ponytail` 註解與文件的限制。升級路徑：以各批的句子再問一次跨批衝突。
- [未經審核的內容被當成事實引用] → 每一頁標明。審核流程完成後改由審核狀態決定。
- [真實 model 的分群與綜合品質未知] → 2026-12-18 模型閘道連不上，沒有實跑。評分程式 `samples/pipeline/score.py` 與量測腳本 `samples/pipeline/measure.py` 已備好。
