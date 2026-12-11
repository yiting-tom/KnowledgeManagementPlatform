## Context

`core.extract.figure` 對分類為 `table` 的圖片多問一次視覺 model，要求輸出 `{"header_rows", "rows"}`，再用 Pillow 從圖片找格線、取每格底色（`_fills`）。實測的問題：大表格的回覆被截斷；model 讀錯字時只能靠 OCR 比對數字發現；格線數與列欄數不符時底色整張放棄；合併儲存格只能「在每一格重複填入」，還原不了。

`<OCR_HOST>` 上原型 KE 留下的 `~/ke-docling` 有 docling 2.155.0、docling-ibm-models 4.0.5、TableFormer（`docling-models` v2.3.0）、版面模型 heron、opencv-python-headless 5.1、rapidocr 3.10.0、torch 2.15 CPU 的 wheel 與模型檔。現有的 OCR 服務（`deploy/ocr/server.py`，RapidOCR）也在 `<OCR_HOST>`。

## Goals / Non-Goals

**Goals:**
- 貼圖的表格不經生成式 model 就還原成 `core/node.table`，含合併儲存格、表頭列數、每格底色。
- 每格文字都是 OCR 讀到的字，程式可以核對沒有遺漏。
- 沿用既有的 gateway 管道（核准清單、紀錄、快取）。

**Non-Goals:**
- 不處理 PDF 頁面上的表格。同一個端點之後可以用，但這次不接。
- 不改原生表格（pptx 的表格物件、嵌入的 xlsx）。
- 不改圖片分類的方式。

## Decisions

寫入 `design-notes.html` 的 D143。

### 1. 引擎用 docling 的 TableFormer
選項：rapid_table（ONNX，輕）／ docling TableFormer。採 docling：wheel 與模型已經在 `<OCR_HOST>`，不必再經 `<JUMP_HOST>` 下載；它連同版面模型一起處理「圖片裡除了表格還有標題或說明」的情況。rapid_table 留作備案：TableFormer 在中文截圖上的結構正確率不夠時再換，服務的端點與回傳形狀不變。

### 2. 經 docling 的公開介面呼叫
選項：`DocumentConverter` 以影像為輸入（版面 → TableFormer → OCR 對字）／ 直接呼叫 docling-ibm-models 的預測器並自己組輸入。採前者：介面穩定，對字的邏輯不必自己寫。風險是版面模型沒把圖片認成表格時得不到結果，所以工作 1.1 先在 `<OCR_HOST>` 用 `sample-03` 的表格截圖試跑；落空的比例高時，改成把整張圖當作表格範圍直接交給 TableFormer。

### 3. 放在既有的 OCR 服務，不另開服務
`server.py` 加 `POST /table`，docling 在第一次呼叫時才載入。一個行程、一個環境、一個位址（`KMP_OCR_URL`）。OCR 的引擎名稱仍是 `rapidocr-3.10.0`，既有快取不失效。表格引擎的名稱為 `docling-tableformer-<docling 版本>`，升版時快取與設定跟著換。

### 4. 框線與底色用 OpenCV，在服務端做
水平、垂直的形態學運算取出框線，得到格線座標；TableFormer 的儲存格範圍向最近的格線對齊。沒有框線的表格直接用 TableFormer 的範圍。底色取每格內縮後的眾數（文字筆畫不影響）。這些在服務端做，因為影像已經在那裡，OpenCV 也是 docling 的相依套件。D141 第 2 點（plugin 用 Pillow）不變：plugin 不需要 OpenCV。

「哪些底色是裝飾性配色」仍由 `kmp.tables.keep_fills` 判定，和 pptx 的表格用同一條規則。

### 5. 回傳形狀

```jsonc
{ "engine": "docling-tableformer-2.155.0",
  "tables": [ { "bbox": [x0, y0, x1, y1],          // 0–1，相對於送入的影像
                "rows": 6, "cols": 4, "header_rows": 1,
                "grid": {"xs": [...], "ys": [...]}, // 有框線時才有
                "cells": [ {"row": 0, "col": 0, "rowspan": 1, "colspan": 2, "text": "…",
                            "bbox": [...], "fill": "FF0000", "confidence": 0.97} ] } ] }
```

一張圖片可能有不只一張表，每張各產出一筆 node。

### 6. 獨立的 plugin，`origin` 為 `ocr`
新增 `core.extract.table_image`（`deterministic: true`，選用），輸入圖片、圖片類型、OCR；不放在 `core.extract.figure` 裡，因為它不呼叫 model，輸入沒變時可以略過。`origin` 用 `ocr`：文字來自 OCR，引擎經 gateway 回報，符合框架對 `ocr` 的核對（D133）；內容不是生成的。表格在圖片中的範圍用 `support.within` 的 `region` 帶到 locator。

### 7. 核對
圖片的 OCR 文字行中，落在表格範圍內的每一行都必須出現在某一格。有遺漏記 warning `table_ocr_not_covered`（代碼沿用）。服務沒有找到表格時記 warning `table_not_read`，不產出；圖片的描述仍在，內容不會無聲消失。

## Risks / Trade-offs

- [TableFormer 對中文截圖、低解析度截圖的結構正確率未知] → 工作 1.1 先試；以實際系統只跑 Extract，把 `sample-02`、`sample-03` 的每張表格截圖與產生器裡的已知內容逐格比對，並與改動前 VLM 轉出的表格對照；不夠好時換 rapid_table。
- [OCR 服務載入 torch 後記憶體與啟動時間增加] → docling 延後載入；只用 OCR 的呼叫不受影響。
- [CPU 推論一張表數秒] → 與一次視覺 model 呼叫相當或更快；結果有快取。
- [移除 model 轉表格後沒有退路] → 表格圖片的文字描述與 OCR 仍在；`table_not_read` 會送審。

## Migration Plan

1. `<OCR_HOST>` 上重建 OCR 服務的環境並重啟；`/ocr` 的行為不變。
2. 安裝新 plugin，`core.extract.figure` 升版移除轉表格。既有由 model 轉出的表格在重跑後由新 plugin 的輸出取代。
3. 回復：還原兩個 plugin 的版本即可，服務多出的端點不影響舊版。

## Open Questions

- 截圖表格上的標記（勾、圈）要不要用回傳的格線對到儲存格？格線已經回傳，但這次不接到 `core.extract.marks`。
