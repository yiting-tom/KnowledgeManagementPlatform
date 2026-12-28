## Context

A1 規定 Cluster 的輸出只能是 `core/relation`，`kind` 固定四種（D34），範圍限於單一 project（D20）；處理單位 `group` 是「Cluster 產生的一個群組，未成群的單元自成一群」。目前沒有 Cluster plugin，`core/relation@1` 也沒有 payload 的定義。框架在找某階段的輸入時，「沒有 plugin 的階段原樣通過，往前找到最近一個有輸出的階段」：Cluster 一旦有 plugin，Compose 就只讀得到 relation、讀不到單元，這一點必須先改。

原型 KE 的 `cluster.py` 用 LLM 把區塊歸到一份全域主題清單，清單只能經人核准改變。它的經驗：以頁為批次歸類可行；各批各自提議的主題要再合併一次；主題要寫得能涵蓋之後的文件。

## Goals / Non-Goals

**Goals:**
- 一個 project 內，講同一件事的單元被歸成有名稱的群組，結果是可追溯的 record。
- Model 的回覆由程式核對，不合格的不提交。
- 重跑不會讓既有的群組整批換掉。
- 加入後 Compose 的 chunk 文字與改動前逐筆相同（直接比對階段輸出）。

**Non-Goals:**
- 不做 Synthesize。群組是它的輸入，但「一群一則知識」連同處理單位 `group` 是下一個變更。
- 不判定 `same`、`conflict`、`supersede`。
- 不做主題清單的人工核准流程；等審核迴路（`review-before-publish`）有了再接。
- 不用 embedding 分群。

## Decisions

寫入 `design-notes.html` 的 D144。

### 1. 讀 Densify 單元，不讀 chunk
階段順序是 Densify → Cluster → Synthesize → Compose，chunk 在最後才產生。分群的對象預設是原子事實（`core/unit.fact`）；project 關閉原子事實時改用頁單元。由設定 `unit`（`fact` / `page`）決定，預設 `fact`。

### 2. 群組就是一筆多成員的 `related` 關係
選項：（a）新增 `core/group` type ／（b）成員兩兩一筆 relation ／（c）一筆 relation 帶全部成員。採（c）：不違反「Cluster 只輸出 `core/relation`」與 D34 的四種關係；一群一筆，有名稱；（b）的筆數是成員數的平方，而且沒有地方放名稱。

```jsonc
{ "kind": "related",
  "members": ["…/u-1a2b", "…/u-3c4d"],   // 至少 2 筆，皆為同一 project 的單元
  "label": "腔體漏率異常的處置",          // 主題名稱，project 內唯一
  "note": "一句話說明這個主題的範圍" }
```

`support` 即成員。只有一個成員的群組不產出 record，與 A1「未成群的單元自成一群」一致。`same`、`conflict`、`supersede` 之後用同一個形狀（兩個成員、不需要 `label`）。

### 3. 每個單元恰好一群
允許一個單元屬於多群（KE 的 primary / secondary）會讓 `group` 這個處理單位彼此重疊，Synthesize 會把同一個單元寫進兩則知識。先採恰好一群；需要次要主題時再加欄位。

### 4. 兩個步驟，全部由 LLM 做
1. **擬主題**：單元依文件分批（每批有字數上限），model 看既有的主題與這一批的單元，回答還缺哪些主題。各批的提議再交給 model 合併一次同義的。
2. **歸類**：同樣分批，model 把每個單元歸到一個主題的代號，或回答「都不合適」。

程式核對：每個單元恰好出現一次、主題代號存在。不通過時附上問題重問一次；仍不合格的單元不歸群，記 warning `unit_not_grouped`。回覆格式以 JSON Schema 限定，寫在程式裡（D122）；提示詞、model、每批字數可由 project 設定。

不用 embedding：需求方指定由 LLM 分群；主題要有名稱與範圍說明，這本來就得靠 LLM。

### 5. 重跑時沿用既有的群組
Plugin 拿得到自己上一次的輸出（`prev`）。成員的指紋沒變的單元留在原來的群組，不再問 model；只有新的與改過的單元進入第 4 點的流程，既有的主題名稱列在提示詞最前面並優先使用。這樣加一份文件的成本與那份文件的大小成正比，既有的群組也不會因為 model 的不確定性而整批改名。要整個重分時用既有的強制重跑（D125）。

ponytail：只增不減。主題太多或太粗時的合併、拆分（KE 的 reorganize）這次不做。

### 6. 框架：Cluster 的輸出與單元並存
`_inputs` 往前找上游時，遇到 Cluster 不停下：下游階段讀得到 Cluster 的 relation，也讀得到再往前的單元。Synthesize 沒有 plugin 時維持原樣通過。

### 7. 群組的用途先限於標示
`core.compose.chunks` 讀 relation，在 chunk 的 payload 加 `topic`（群組的 `label`）；不改 chunk 的文字，所以檢索與測試 1 的行為不變。檢視頁依群組列出單元，供人檢查分群的品質。

## Risks / Trade-offs

- [群組沒有下游使用者之前看不出價值] → 這個變更交付的是可檢查的群組與標示；Synthesize 是下一個變更，屆時才量得出對問答的影響。
- [分群品質沒有標準答案] → 樣本簡報的頁標題與章節是已知的；驗證時列出每群的成員，由人看；另記錄未歸群的比例與只有一個成員的主題數。
- [整個 project 一個處理單位，任何單元改變都會觸發執行] → 第 5 點讓實際的 model 呼叫只針對變動的部分。
- [一個單元一群過於嚴格] → 先這樣；資料顯示需要時加次要主題。

## Open Questions

- 分群的對象用原子事實還是頁單元較好，要看實際結果；兩者都可設定。
- 主題清單是否要像 KE 一樣經人核准才生效，等審核迴路完成後決定。

## 實作後的註記（2026-12-18）

本設計已實作，D144 由 D199 確認。與本文不同的地方：

- 第 6 點：`_inputs` 讀到 Cluster 之後繼續往前，Synthesize 也一樣（D198）。Synthesize 現在有 plugin（`core.synthesize.topics`），見變更 `synthesize-default-pipeline`。
- 第 7 點：chunk 不加 `topic`（D202）。主題改由 `core.compose.knowledge` 與通用 OKF Compose 的主題頁呈現。
- 第 2 點：payload 多一個 `origin`。框架對共用 type 一律要求它。全部沿用上一次的群時是 `program`（D199）。
- 群的鍵是 `label`，正規化後相同的視為同一個（D200）。
- 未成群的單元每次重跑都再問一次。2026-12-28 起它們都在「其他內容」，這個群不沿用。只有一個成員或歸類失敗時也產出，因為不在任何群裡的單元不會發佈（D258）。第 2 點的「只有一個成員的群組不產出」與程式核對的「不歸群」由此取代。
- 上下文長度：每批 `batch_chars`、每次呼叫 `prompt_chars`，合併主題也分批（D204）。
