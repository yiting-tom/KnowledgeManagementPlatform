## Why

簡報的母片與版面配置上的內容（標誌、機密標示、文件編號、裝飾圖片、背景圖）每一頁都看得到。`core.extract.pptx` 依 D128「看得到的不遺漏」把它們逐頁擷取：`sample-03` 的兩行母片文字成為 24 筆，`sample-04`（6 頁）的 53 筆中有 33 筆是範本內容。逐頁重複有三個問題：每頁的知識內容被稀釋；後面的 OCR、圖片分類、圖片描述對同一個標誌、同一張背景各做一次；而且沒有任何欄位說明「這是範本內容」，下游只能靠 `role: header/footer` 猜，圖片完全無從分辨。另一方面，機密等級、文件編號這類範本文字是有用的資訊，不能直接丟掉。

## What Changes

- 共用層的 payload 加一個選填欄位 `template`，標示範本內容與它的定義處：`master`（母片）、`layout`（版面配置）、`placeholder`（投影片上的頁尾、日期、頁碼版位）。沒有這個欄位的是投影片自己的內容。比照 `visibility`：標示而不丟棄。
- 範本內容在一份文件中只記一次：type 與 payload 相同的範本 node 合併為一筆，`support` 列出它出現的每一頁的 locator。框架算出的 `lineage.locators` 因此列出每一頁，從任一頁都查得到它適用。
- 範本上的圖片存範本上的樣子，不塗各頁疊在上面的內容（被完全蓋住的頁仍排除），同一張背景、標誌在各頁的影像才會相同而合併。
- 不變：頁面上看不到的範本內容照舊排除（被蓋住、隱藏背景圖形）；範本上沒有文字的裝飾圖形照舊不產出；投影片自己的內容逐頁、逐筆不變。

## Capabilities

### New Capabilities

（無）

### Modified Capabilities
- `extract-shared-types`: 新增 `template` 欄位與「範本內容只記一次」的規則。
- `extract-pptx`: 「母片、背景與圖片填滿」改為範本內容只記一筆、標示 `template`，範本圖片不塗各頁的遮蓋。

## Impact

- `packages/kmp-sdk/src/kmp/types.py`：`_COMMON` 加 `template`（列舉 `TEMPLATES`）。
- `plugins/extract_pptx`：約 15 行；版本 0.4.0 → 0.5.0。
- 紀錄數：`sample-03` 105 → 85（母片的兩行文字由 24 筆變為 4 筆：看得到的頁一筆、隱藏投影片一筆）；`sample-04` 53 → 32（範本內容 33 筆 → 12 筆）。投影片自己的內容不變。
- 下游：OCR、圖片分類、圖片描述對範本圖片的呼叫由每頁一次變為一次。逐頁處理的 plugin（`blocks`、`page`、`marks`、Densify）只在範本 node 第一次出現的頁讀到它；建議的用法見 design.md 第 6 點，由主 session 安排。
- `tests/test_conformance.py` 第 91 行（「每頁都有一筆 MASTER-19」）要改為依 `lineage.locators` 計頁數；該檔不屬於這個 change，文字附在回報。
- `design-notes.html` 記 D154；README 的「跨格式共用的輸出」與 A1 第 2 節補 `template`。
- 不在範圍內：Word 的頁首頁尾、PDF 的重複頁首（之後的解析 plugin 沿用同一欄位）；下游各 plugin 如何使用這個標示。
