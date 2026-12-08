## Why

Extract 已經把「哪裡被標示」讀出來：儲存格的底色、文字的顏色與螢光標示、疊上去的框、圈、箭頭（D134、D140）。但它只記錄了形式，沒有記錄意義。「這一格是紅色」和「這一格超出管制上限」是兩件事，後者才是讀者從畫面上得到的資訊，也是問題會問的。改動前的基準中，固定沒中的題目正是這一類（第 9 頁「顏色對應的數值範圍」三次都沒有取回、「標成紅色的格」引用到別頁）。意義通常寫在同一頁：圖例、表格旁的說明、標題；需要有一個步驟把標示和這些說明對起來。

## What Changes

- 新增 Extract plugin `core.extract.highlight`（選用），排在標記解讀之後、圖片描述與整頁解讀之前：程式收集一頁上所有的標示（有底色的儲存格、有顏色或螢光標示的文字區段、已解讀的標記），依對象與標示方式分組，連同該頁的文字交給一個只讀文字的 LLM 步驟，裁決每一組標示的意義。
- 裁決的結果是 `core/node.structure`（`kind: emphasis`），新增欄位 `meaning`（意義）、`signal`（標示的方式）、`basis`（依據：頁面上的說明文字，或由上下文推得）、`evidence`（依據的原文）。裝飾性的標示不產出。
- 程式核對：`basis` 為說明文字時，`evidence` 必須是該頁原文裡的一段；不通過時重問一次，仍不通過就不產出並留下 warning。
- 下游使用裁決：可讀文字（`kmp.reading`）在被標示的內容旁寫出意義；表格逐列的原子事實帶上該列儲存格的意義；圖片描述與整頁解讀的提示詞帶入已裁決的標示，不必重新判斷。
- 圖片分類的 `max_tokens` 與 reasoning 開關改為可設定（目前寫死為 50、不可開）。
- 需求中的「圖片描述升級：先分類、再依類型給專屬提示詞（與 reasoning 開關、max token 量）」已經存在：`core.extract.figure_type` 先分類，`core.extract.figure` 的 `types` 每個類型有自己的 `prompt`、`max_tokens`、`reasoning`、`skip`（D119、D122，移植自 KE 的 `image_prompts.yaml`）。這個變更只補上分類那一步缺的兩個設定。

## Capabilities

### New Capabilities
- `extract-highlight`: 標示的收集與分組、意義的裁決、裁決的程式核對、下游如何使用。

### Modified Capabilities
- `extract-shared-types`: `core/node.structure` 的 `emphasis` 新增 `meaning`、`signal`、`basis`、`evidence`、`cells`。

## Impact

- 新增 `plugins/extract_highlight/`。
- `packages/kmp-sdk`：`types.py`（structure 的新欄位）、`reading.py`（寫出意義）。
- `plugins/densify_facts`（表格逐列帶意義）、`plugins/extract_figure` 與 `plugins/extract_page`（提示詞多一個變數）、`plugins/extract_figure_type`（兩個設定）。
- `spec/A1-contract-and-interfaces.md` 第 2 節；`design-notes.html` 記 D145。
- 有標示的頁多一次只含文字的 model 呼叫。
- 不在範圍內：圖片內部的標示（截圖裡的紅框由圖片描述負責）、跨頁的圖例、以 docling 的分類器取代圖片分類。
