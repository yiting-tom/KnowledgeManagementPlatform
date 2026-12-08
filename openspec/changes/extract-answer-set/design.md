## Context

Extract 由十個 plugin 組成（README「Extract 的部件」）。現有的逐筆比對各管一小塊：`run_sample03` 只看陷阱樣本的必須／不得出現的字串與 `marks`、`tables` 摘要；`table_images.py` 逐格比對四張貼圖表格；`highlights.py` 比對標示的裁決。其餘輸出沒有答案。三份樣本都由產生器（`samples/gen_sample*.py`）程式產生，所以每一段文字、每一格、每個資料點、每張圖片的位置與圖上的字都是已知的；`expected.json` 另有以事實為單位的答案（`facts`，含 `kind: image-only` 的圖片內容）與 sample-03 的陷阱清單。

## Goals / Non-Goals

**Goals:**
- 每一類 Extract 輸出都有「正確數／應有數、多出數」與逐筆不符，存成 JSON，改動前後可以對照。
- 答案與產生器不脫節；不重打一份會跟著改版失效的答案。
- 只跑 Extract；model 產生的內容用可判定的規則檢查。

**Non-Goals:**
- 不修任何 plugin。這個 change 只量測，找到的錯誤列在回報中，由各自的 change 處理。
- 不取代 `run_sample03`、`table_images.py`、`highlights.py`：前兩者被重用，後者（標示的裁決）不納入，它有自己的答案與報表。
- 不用 model 當裁判，不做語意相似度。
- 不把分數接到 CI（要實際系統）。

## Decisions

寫入 `design-notes.html` 的 D148。

### 1. 答案放哪裡：並列的答案檔，加上從既有答案推導
選項：
- (a) import 產生器取資料：sample-02、03 的內容大多寫在 `build()` 裡的字面值，沒有可 import 的資料結構；import 還會載入 matplotlib 與字型。不可行，除非改產生器（既有樣本檔不改）。
- (b) 比對時以 python-pptx 即時讀 pptx 當答案：與 `core.extract.pptx` 用同一個函式庫讀同一個檔，盲點相同；也表達不了「畫布外、被蓋住的不該出現」。
- (c) 新增答案檔 `samples/sample-0N.extract.json`，原生內容以 python-pptx 讀出初稿、再逐項對照產生器校對（排除陷阱、補上合併儲存格與底色、圖片的位置與類型），之後是靜態答案；單元測試核對答案檔裡的每段文字、每一格都還在 pptx 的 XML 裡（產生器改了內容，測試就失敗）。
- (d) expected.json 已經有的答案直接推導：sample-03 的 `traps`、`marks`、`retained`；各樣本 `kind: image-only` 的事實。

採 (c) + (d)。貼圖表格的答案已經在 `table_images.py` 的 `TRUTH`，直接 import，不複製。

### 2. 答案檔的內容
一份樣本一檔，各類一個清單，每筆帶 `slide`：
- `text`：每段原生文字的全文（`text_complete: true` 表示列全了，沒對到的輸出算多出）；作者保留的內容加 `retained_as`。
- `tables`：原生表格的每一格（二維陣列）、`header_rows`、`merged`（`[列, 欄, 跨列, 跨欄]`）、`fills`（`"列,欄": 顏色名稱`，顏色名稱用 `kmp.tables.color` 的命名）。
- `charts`：每個數列的每個點（`[類別或 x, 值]`）。
- `pictures`：左上角位置（吋，取自產生器的 `add_picture`／`put` 參數）、`type`（可接受的類型，可多個：例如網頁截圖算 `slide_screenshot` 或 `table` 都對）、`ocr`（圖上必須讀到的字串，取自產生器的 `d.text`）、`no_ocr`。
- `marks`：`mark` 與對象的種類（`target`），sample-03 已在 expected.json 有更細的 `target_text`、`cell`、`checked`。
- `blocks`：程式劃出的流程（每條邊的兩端文字）與群組（成員文字）。
- `page`：整頁解讀應找到的關係（目前是圖說 `caption_of` 與 `group`），成員以文字片段或 `@picture:圖上的字` 指定。
- `what`：給人看的說明，對應產生器的哪一段。

圖片類型只在明確時給答案（sample-03 只寫代號的合成圖不給類型）。

### 3. 比對規則
- **配對**：同一頁內一對一，每筆答案取第一筆相符、尚未被取走的輸出；沒對到的答案記「不符」，沒被取走的輸出記「多出」。
- **文字**：答案的單位是段落（與 `core.extract.pptx` 一段一筆一致，條列的每一條、流程方塊的每一行各自成筆），段內的換行保留。去掉頭尾空白後全文相等，`retained_as` 也要相同。範本上的文字是一筆 record 帶每頁一個 locator，比對時逐頁展開。
  （實作中修改：初版以「一個文字方塊一筆」為答案，實跑後 39 段中 4 段因單位不同被記為錯，但那是單位的選擇而非 Extract 的錯，改以段落為單位。）
- **原生表格**：同頁取不符最少的一張；逐格比文字（合併區只比起點格），另計表頭列數與每個合併儲存格。底色另成 `table_fill`：答案列出的每一格顏色名稱要相同，輸出多帶的底色算多出。
- **貼圖表格**：`table_images.score`（容許截圖多出列號欄、欄名列的位移）。
- **圖表**：逐點比（數列名稱、類別或 x、值）。
- **圖片**：位置相差 0.25 吋內算同一張（背景圖的位置是 (0, 0)）；類型要在可接受清單內；OCR 以 `kmp.reading.flat`（NFKC、小寫、去空白）後的子字串比對，不要求斷行一致；長短破折號與連字號、Ø 與 ∅ 視為相同（字形相近，不算讀錯）。
- **標記**：答案給的欄位都要相等，`target` 是被標記成員的種類。
- **版面關係**：流程逐邊比兩端文字；群組逐成員比。只對答案裡出現的種類計多出（`contain`、`cell` 沒有答案，不計）。
- **整頁關係（model）**：答案的關係要存在（種類相同、成員都對得上）；答案不完整，不計多出。
- **圖片描述（model）**：每個 `image-only` 事實裡的數字與英數代號（`kmp.reading.unsupported` 的規則，與原子事實的核對相同）必須出現在同頁圖片的描述中，以「代號數」計分；代號尾端的 % 不計（圖上的長條標籤 96.1 與事實的 96.1% 相同）。事實裡有、但圖上看不到的代號（事實換了說法，例如圖上是 20.0kX、事實寫 20kX；或內容寫在投影片的文字而不在圖上）列在答案檔的 `figure_skip`，逐頁登記。不判斷語意，所以「描述了但換了說法」的數字會被記為缺；這是刻意的：下游的事實核對用的也是同一條規則。
- **陷阱**：沿用 `run_sample03` 的規則，每個字串、每個預期檢查各算一項。

### 4. 跑與比分開
`extract_score.py <label>` 跑完把 Extract 的原始輸出存到 `out/extract-records-<label>.json`，分數存到 `out/extract-score-<label>.json`。`--rescore` 不重跑、只重新比對（改答案或改比對規則時用），`--against <label>` 列出與另一次的合計差異。每次用新的資料管理 project，結果不吃快取。

### 5. 輸出
每份樣本：失敗的 plugin、error 等級的檢查（含例外的訊息）、各檢查代碼的數量、每一類的 `correct`、`expected`、`extra`（不計時為 null）、`misses`、`extras`。另有各類的合計。

## Risks / Trade-offs

- [答案檔是靜態的，產生器改了而答案沒改] → `tests/test_extract_score.py` 核對答案檔的文字與儲存格仍在 pptx 中，圖上的字仍在產生器原始碼中。
- [答案本身的判斷（圖片類型、整頁關係、哪些是標記）有見仁見智之處] → 只在明確時給答案；類型可給多個；整頁關係不計多出。回報中把「答案可議」與「Extract 錯了」分開列。
- [圖片描述用代號比對會把換句話說記為缺] → 規則與下游事實核對一致；需要時再加同義詞，不引入 model 裁判。
- [一次跑三份樣本要十數分鐘、會呼叫 model] → 原始輸出存檔，改比對規則不必重跑。

## Open Questions

- 是否把 `highlights.py` 的標示裁決也併進同一份報表（目前另有報表）。
- sample-03 第 3、6 頁只寫代號的合成圖要不要給類型答案。
