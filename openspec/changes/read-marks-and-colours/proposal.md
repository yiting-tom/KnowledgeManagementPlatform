## Why

作者常在投影片上加圈、框、箭頭、勾選與燈號。預設的 pipeline 讀不到它們。用 33 項標記的合成簡報與真的 model 量，原本的預設只抓到 3 到 6 項。例如表格的狀態欄只有一個綠色圓點時，讀者查不到那一列的狀態。

決策見 `design-notes.html` 的 D290。

用真的 model 量的結果：沒看過的 52 項中，抓到的由 6 到 10 項變成 49 到 51 項，配錯對象與誤報都是 0 筆。五份資料的時間是 1.44 倍，沒有通過 1.3 倍的條件。需求方 2026-12-30 仍決定預設打開，並要求加速轉圖。

## What Changes

- 預設的 pipeline 加裝 `core.extract.render` 與 `core.extract.marks`。它們只處理 pptx 與 ppt。
- `core.extract.marks` 由程式依位置與顏色判斷標記。程式判斷不出來的才問視覺 model，一頁合成一次。
- 程式寫出燈號與底色的顏色，不解釋意思。
- `core.densify.facts` 把程式判斷的標記直接寫成事實，不交給 model。標記在沒有文字的儲存格時，寫進表格那一列的事實。
- `core.extract.render` 只轉需要看畫面的頁。沒有 LibreOffice 時跳過，不拒收 pptx。
- `kmp.office` 複製準備好的 LibreOffice profile，每次轉檔少約 1.5 秒。
- `core.extract.blocks` 接上沒有連到圖形的箭頭，並找出圖說。
- `core.extract.highlight` 與 `core.extract.page` 仍不在預設清單。

## Capabilities

### New Capabilities

- `mark-facts`：程式判斷的標記怎麼變成事實。

### Modified Capabilities

- `extract-pptx`：頁面影像改成只轉需要的頁，版面區塊多一種關係，新增標記與顏色的規則。

## Impact

- `plugins/`：`extract_render`、`extract_marks`、`extract_blocks`、`extract_pptx`、`extract_highlight`、`densify_facts`。
- `packages/kmp-sdk`：`kmp.office` 在使用者的快取目錄放一份準備好的 profile，`core/node.structure@0` 加上選填的 `color`、`shape`、`like`，`kmp.reading` 寫出顏色的句子。
- `samples/pipeline/run.py` 的 `PLUGINS`。
- 既有的 project 下一次 `build` 時，pptx 的 Extract 與 Densify 會重做。其他格式的 `core.densify.facts` 也重做，提示相同所以命中快取。
- 不在範圍內：PDF 的標記，以及偵測 model 引用了元素卻漏掉它的內容。
