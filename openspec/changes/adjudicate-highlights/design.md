## Context

目前與標示有關的資料：

| 來源 | 產出 | 記錄了什麼 |
|---|---|---|
| `extract_pptx`、表格影像取樣 | 儲存格的 `fill` | 顏色名稱；裝飾性配色已去除 |
| `extract_pptx` | 文字的 `spans` | `color`、`highlight`、`bold`、`strike`… |
| `extract_marks` | `structure`（`kind: mark`） | 標記種類、被標記的原文片段或儲存格 |
| `extract_page` | `structure`（`kind: emphasis`） | 整頁影像上被強調的元素與強調的方式 |

沒有任何一筆記錄「這個標示表示什麼」。`kmp.reading` 把底色寫成「（紅色底）」、標記寫成「被圈起來：…」，下游只能看到形式。

## Goals / Non-Goals

**Goals:**
- 每一組標示有一個經過核對的意義，或明確地沒有（裝飾、看不出來）。
- 意義寫進下游的可讀文字與原子事實，問「哪些超規」「紅色代表什麼」時檢索得到。
- 流程是 結構 → 裁決 → 描述：描述的步驟拿到裁決的結果，不重做。

**Non-Goals:**
- 不重新偵測標示；只用已經擷取的資料。
- 不處理圖片內部的標示。
- 不跨頁找圖例。

## Decisions

寫入 `design-notes.html` 的 D145。

### 1. 獨立的一個小步驟，不併進圖片描述
需求方提出兩種作法：在標記之後接一個小的 LLM 步驟，或併進 `extract_figure` 的上下文。採前者。大部分的標示在原生的文字與表格上，不在圖片上，而 `extract_figure` 只處理圖片；併進去等於讓不相干的 plugin 負責。獨立的步驟只讀文字、不看影像，可以用較小的回覆上限、關閉 reasoning，成本低。執行順序由 type 的串接自然得到：它讀 `structure`（標記），`extract_figure` 與 `extract_page` 讀它的輸出。

### 2. 裁決的單位是「同一個對象上同一種標示」
一張表有 12 格紅色底，意義是同一個。程式把標示依（對象, 標示方式, 顏色）分組，一組問一次、產出一筆，`cells` 列出涵蓋的儲存格。一頁所有的組放在同一次呼叫裡，model 才看得到彼此（紅與綠是一對）。

### 3. 輸出沿用 `structure` 的 `emphasis`

```jsonc
{ "kind": "emphasis", "origin": "model",
  "members": ["<被標示的元素>"],
  "signal": "紅色底色",                 // 程式產生，不由 model 寫
  "cells": [{"row": 3, "col": 4}],     // 對象是表格時
  "target_text": "45 sccm",            // 對象是文字的一段時
  "meaning": "超出管制上限",
  "basis": "legend",                   // legend：頁面上有說明；context：由上下文推得
  "evidence": "紅色：超出 UCL" }        // basis 為 legend 時必填
```

不新增 `kind`：這就是「被強調的元素」，只是多了意義。`extract_page` 從整頁影像判定的 `emphasis` 保留；它的提示詞會列出已裁決的標示並要求不要重複。

### 4. Model 可以回答沒有意義
每一組的回答是三種之一：有意義（`legend` 或 `context`）、裝飾（`decorative`）、看不出來（`unknown`）。後兩種不產出 record，該組標示算已交代；`unknown` 另記 info，下游照舊只看到形式。寧可沒有意義，不要編一個。

### 5. 程式核對
- `basis: legend` 時，`evidence` 必須是該頁某個文字或儲存格原文裡連續的一段（比對前做 NFKC、去空白，與原子事實的核對相同）。
- `meaning` 裡的數字與代號必須出現在該頁的原文。
- 不通過時附上問題重問一次；仍不通過的那一組不產出，記 warning `highlight_unresolved`。
- `basis: context` 沒有原文可以核對，所以在 record 上留著這個欄位，下游的文字寫成「可能表示…」，審核時可以篩出來。

回覆格式與核對寫在程式裡（D122）；提示詞、model、`max_tokens` 可由 project 設定。

### 6. 下游
- `kmp.reading`：被標示的內容旁寫出意義，例如「（紅色底：超出管制上限）」；頁單元因此帶有意義。
- `densify_facts`：表格逐列的事實，該列有裁決過的儲存格時在句尾帶上。
- `extract_figure`、`extract_page`：提示詞新增變數 `highlights`，列出與該圖片或該頁有關的裁決。

### 7. 圖片分類補兩個設定
`classifier.max_tokens`（預設 50）與 `classifier.reasoning`（預設關）。開啟 reasoning 時推理的字數也算在上限內，預設檔的註解寫明要一起調高。docling 內建的圖片分類器不採用：它的類別是固定的，而圖片類型清單是 project 可以改的設定（D122）。

## Risks / Trade-offs

- [`context` 的裁決沒有原文可核對，可能編造] → 標明 `basis`，文字用「可能表示」；只接受數字與代號出自原文的回答；先看實際的比例再決定是否預設關閉 `context`。
- [多一筆 structure 讓頁單元變長] → 只有有意義的組才產出。
- [`extract_page` 的 `emphasis` 與這裡的重複] → 提示詞列出已裁決的；仍重複時不影響正確性。
- [小 model 讀不懂圖例] → model 可設定；直接核對 Extract 輸出的強調紀錄與樣本的已知答案（第 9 頁的圖例、`sample-03` 的樣式表格），不經端到端問答。

## Open Questions

- 圖例在別頁（例如第一頁的色碼說明）時要不要帶入？這次不做，先看資料中出現的頻率。
