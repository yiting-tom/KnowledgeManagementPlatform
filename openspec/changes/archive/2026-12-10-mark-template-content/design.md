## Context

`core.extract.pptx` 讀每張投影片時，依序走母片、版面配置、投影片三層的圖形（`_layers`），母片與版面配置的圖形 anchor 帶 `master/`、`layout/` 前綴。改動前的實際輸出（只跑 Extract，`samples/gen_sample04.py` 的 6 頁樣本，53 筆）：

| 範本內容 | 改動前 |
|---|---|
| 母片的標誌圖片 | 每頁一筆 `picture`（第 1–4 頁；第 5 頁被投影片上的矩形蓋住，排除並記 `excluded_occluded`；第 6 頁隱藏背景圖形，沒有） |
| 母片的機密標示、文件編號（文字方塊） | 每頁一筆 `text`，`role` 依位置為 `header`／`footer` |
| 母片的背景圖 | 每頁一筆 `picture`（anchor `background`）；第 4 頁自己的背景蓋過它 |
| 版面配置 A 的裝飾圖片 | 每頁一筆 `picture` |
| 版面配置 A 的裝飾色帶（沒有文字的矩形） | 不產出（範本上沒有文字的圖形與連接線一律略過） |
| 版面配置 B 的部門文字 | 每頁一筆 `text` |
| 範本上的頁尾、日期、頁碼版位 | 不產出（範本的版位只是預留位置） |
| 投影片上填了內容的頁尾、日期、頁碼版位 | 每頁一筆 `text`，`role: footer` |

沒有任何欄位標示「這是範本內容」：文字只能從 `role` 猜，圖片無從分辨；標誌與背景每頁一筆，後面的 OCR、圖片分類、圖片描述各做六次。`sample-01`、`sample-02` 沒有範本內容；`sample-03` 的母片有兩行文字，12 頁共 24 筆。

背景圖另有一個問題：圖片存的是讀者看到的樣子（D128），疊在上面、面積超過 2% 的不透明圖形會塗進影像，所以同一張背景在每頁的影像都不同。

## Goals / Non-Goals

**Goals:**
- 範本內容被標示出來，下游不必猜。
- 同一份文件中，同一個範本內容只有一筆 node，OCR 與 model 只處理一次。
- 機密等級、文件編號這類範本文字保留，從任一頁都查得到它適用。
- 投影片自己的內容逐筆不變。

**Non-Goals:**
- 不決定下游各 plugin 怎麼使用這個標示（第 6 點只列建議）。
- 不擷取範本上沒有文字的裝飾圖形（維持現況）。
- 不處理 Word、PDF 的頁首頁尾（之後的解析 plugin 沿用同一欄位）。

## Decisions

寫入 `design-notes.html` 的 D154。

### 1. 標示方式：共用層 payload 的 `template` 欄位
選項：(a) 只靠 `role: header/footer`／(b) 共用層加 `layer: slide|layout|master`，每筆都帶／(c) 共用層加選填的 `template`，只有範本內容才帶，值為定義處。

採 (c)。(a) 圖片沒有 `role`，而且頁尾版位與母片文字都是 `footer`，分不出哪些是每頁重複的。(b) 每筆都多一個欄位，`sample-01`～`03` 的每筆輸出都會改變，而「是不是範本」才是下游要問的。(c) 比照 `visibility`／`retained_as`：一般內容不帶，帶了就是範本，值說明它從哪裡來。值有三個：

- `master`：母片上的圖形、母片的背景圖。
- `layout`：版面配置上的圖形、版面配置的背景圖。
- `placeholder`：投影片上的頁尾、日期、頁碼版位。它們在投影片這一層，內容由使用者每頁填寫，但性質是範本（PowerPoint「頁首及頁尾」一次套到每頁）。

放在共用層而不是 `pptx/` 專屬欄位：下游只讀共用層（D130），而 Word 的頁首頁尾、PDF 每頁重複的頁首也是同一件事。`kmp.types._COMMON` 加 `template: {"enum": TEMPLATES}`，選填，同一個 major 內只加欄位。

### 2. 只記一次：合併成一筆，support 列出每一頁
選項：(a) 每頁仍一筆，只加標示，由下游去重／(b) 只在第一次出現的頁記一筆／(c) 一筆，`support` 列出每一頁的 locator。

採 (c)。(a) 不減少 OCR 與 model 的呼叫，每個下游都要自己去重。(b) 第 5 頁看不到標誌、第 6 頁沒有機密標示這類差異就消失了，「從任一頁查到它適用」做不到。(c) 不需要新的契約：`support` 本來就是清單，框架的 `_locators` 依（來源, 頁）分開，`lineage.locators` 自然列出每一頁；指紋不計入指向來源的 support（A1 1.2），頁數改變不影響指紋與審核。

合併的鍵是 type 與完整 payload（含 `template`、`visibility`、圖片的 `asset`）：
- 只有讀者在各頁看到的一樣時才合併。被部分裁掉、隱藏投影片（`visibility: retained`）上的同一行字，各自成為另一筆。
- 頁碼每頁不同，自然每頁一筆；同一段頁尾文字合併成一筆。
- 兩個版面配置上內容相同的圖形也合併：它們對讀者是同一件事，各頁的位置仍在各自的 locator。

每個 locator 保有該頁的 `order`、`region`、`anchor`。合併後的 node 排在它第一次出現的位置；其他頁的 `order` 因此有空號，不影響「同一頁依 order 排序」。

### 3. 看不到的頁不列
沿用現有的逐頁判斷：被投影片上的不透明圖形完全蓋住（`excluded_occluded`）、投影片設了隱藏背景圖形（`showMasterSp="0"`）、投影片自己的背景蓋過範本的背景，這些頁不在 support 裡。所以 support 的頁就是「讀者看得到它」的頁。

### 4. 範本圖片存範本上的樣子
選項：(a) 照舊塗上各頁疊在上面的不透明圖形／(b) 只塗範本層的遮蓋／(c) 不塗。

採 (c)。(a) 每頁的內容不同，同一張背景在每頁的影像都不同，合併不了，正好是浪費最多的情況（大張的投影片圖片疊在背景上）。(b) 不同版面配置之間仍不同。(c) 被蓋住的部分是別的元素，那些元素各自被擷取；範本圖片的內容本身每頁一樣。完全被蓋住的頁仍排除（第 3 點），部分被蓋住時不記 `partly_occluded`（範本圖片本來就在最底下）。投影片自己的背景與圖片照舊塗。代價：範本圖片被投影片內容蓋住的部分會進系統。它是每頁重複的範本，風險低；記為 `ponytail:` 註記。

### 5. 範本上的裝飾圖形與版位照舊
沒有文字的範本圖形（色帶、框線）與連接線不產出；範本上的頁尾、日期、頁碼版位不產出（PowerPoint 只在投影片有該版位時顯示）。這兩項是現況，不改。

### 6. 下游的用法（建議，由主 session 安排；這些 plugin 不在這個 change 裡）
- `core.extract.ocr`：照常讀，範本圖片只剩一筆，自然只讀一次。標誌上的公司名稱可能有用。
- `core.extract.figure_type`：照常分類（一次）。
- `core.extract.figure`：可略過 `template` 的圖片（標誌、背景、裝飾），或只描述一次；建議設定 `skip_template: true`（預設），需要時由 project 覆蓋。
- `core.extract.table_image`、`core.extract.marks`、`core.extract.highlight`、`core.extract.page`、`core.extract.blocks`：略過 `template` 的 node；它們只在第一次出現的頁讀得到它，而且不屬於該頁的版面關係。
- Densify（`kmp.reading`）：現在 `role` 為 `header`／`footer` 的文字一律不併入內文，所以機密等級、文件編號在 Densify 之後就消失了。建議改為：`template` 為 `placeholder` 且只有數字的（頁碼）略過；其餘範本文字每份文件寫一次，例如一個文件層級的單元「〔每頁的範本內容〕機密等級：內部使用（第 1–5 頁）」，頁數取自 `lineage.locators`。
- Compose／發佈：可比照 `retained`，沿 lineage 把範本文字的頁範圍帶到 envelope；或只靠上一點的文件層級單元。

## Risks / Trade-offs

- [逐頁處理的下游只在第一頁看到範本 node] → 對 blocks、page、marks 是好事（範本不屬於該頁的版面）；對需要「每頁都知道機密等級」的用途，用 `lineage.locators` 查。第 6 點列出建議。
- [`tests/test_conformance.py` 數「每頁一筆 MASTER-19」會失敗] → 改為數 `lineage.locators` 的頁；不是這個 change 的檔案，文字附在回報。
- [範本圖片被投影片內容蓋住的部分進系統] → 第 4 點的取捨。
- [合併鍵含完整 payload，範本文字在某頁被部分蓋住時不合併] → 只是多一筆，不會錯。

## Migration Plan

1. `kmp.types` 加欄位（相容）；`core.extract.pptx` 升 0.5.0。
2. 重跑 Extract：範本內容的 record 由每頁一筆變為一筆（id 不變的那筆保留，其餘成為不再產出）。投影片自己的 record 不變。
3. 回復：還原 plugin 版本；`template` 欄位留著無害。

## Open Questions

- 頁碼要不要直接不產出？目前保留並標 `placeholder`，由 Densify 決定。
