## 1. 樣本與可行性試驗（第一階段）

- [x] 1.1 `samples/gen_pdf01.py`：flat ODT 經 LibreOffice 轉出 `sample-pdf-01.pdf`（多頁、標題與內文、兩層清單、註腳、雙欄、內嵌圖片與圖說、有合併格與標紅格的表格、無框線跨頁表格、頁首頁尾、中英混排、陷阱頁：白色字與被圖片蓋住的字），掃描版 `sample-pdf-01-scan.pdf`，答案 `sample-pdf-01.expected.json`（每段所在的頁由文字層找出）
- [x] 1.2 `<OCR_HOST>` 的 `~/kmp-pdf-trial/`：以 `~/kmp-ocr/.venv` 的 docling 轉文字版與掃描版，整份與逐頁、開與不開 OCR；記錄每頁耗時、載入時間、常駐記憶體、單頁 PDF 的位元組是否穩定
- [x] 1.3 比對答案：文字正確率、角色、閱讀順序（雙欄）、表格逐格、圖片、頁首頁尾、陷阱；以 `/table` 的方法取儲存格底色
- [x] 1.4 本機驗證「畫面比較」判斷看不到的文字（完整轉圖與移除文字物件後的轉圖相減），與 `/ID` 歸零後單頁 PDF 位元組穩定
- [x] 1.5 依結果修正設計：加入看不到的文字、隱形文字層走 OCR、清單重排、底色沿用 `/table`

## 2. 服務

- [x] 2.1 `deploy/ocr/server.py`：`/table` 取格線與底色的程式抽成函式；加 `POST /document`（單頁 PDF，回傳設計第 3 點的形狀），兩個 docling PDF converter（關閉／開啟 OCR）延後載入，與 `/table` 共用鎖；`GET /` 多回報 `document_engine`
- [x] 2.2 服務端判斷：畫面比較標出 `visible: false`（門檻 1%）；沒有看得到的文字或亂碼過多的頁改走 OCR，回傳 `ocr: true`
- [x] 2.3 `<OCR_HOST>` 重啟 OCR 服務（port 8765）；確認 `/ocr`、`/table` 的回傳與之前相同，`/document` 對樣本各頁的結果與試驗相同
- [x] 2.4 服務的 pdfium 全部進同一把鎖（文字層讀取另持 docling 的 `pypdfium2_lock`）；先用舊版在試驗埠嘗試重現崩潰（已載入模型時 16 執行緒 5 輪、冷啟動 3 次，都**未**重現，見 design 的 Risks），再以並行測試（16 執行緒，`/document` 夾雜 `/ocr`、`/table`，數輪）確認新版不死、結果與逐一送出時相同；崩潰當時的觸發條件沒有找到，鎖是從原理上排除 pdfium 被同時呼叫；部署前備份成 `server.py.bak-before-pdfium-lock`

## 3. Gateway、SDK、pipeline

- [x] 3.1 `kmp.plugin`：`OcrHandle.document`、`Manifest.formats`
- [x] 3.2 `kmp_platform.gateway.document`（走 `_recognize`）；`pipeline` 的 context 加 `ocr.document`；`pipeline._inputs` 依 `formats` 過濾整個處理單位；假系統（`tests/acceptance/fake.py`）沒有 OCR，不需要改
- [x] 3.3 `plugins/extract_render`、`plugins/extract_pptx` 的 manifest 加 `formats: ["pptx"]` 並升版
- [x] 3.4 單元測試（`tests/test_extract_pdf.py`）：`formats` 的過濾（PDF 不交給 pptx plugin、沒宣告的照舊）、gateway 拒絕未宣告的引擎與快取

## 4. Plugin

- [x] 4.1 `plugins/extract_pdf`（`core.extract.pdf`，`formats: ["pdf"]`，`models: ["docling-2.155.0"]`）：pypdfium2 轉頁面影像、切單頁並把 `/ID` 歸零、呼叫 `ctx.ocr.document`，依設計第 5 點產出 `page_image`、`container`、`text`、`table`、`picture`
- [x] 4.2 圖片與公式以 `picture_scale` 裁圖；表格經 `kmp.tables.keep_fills`、`finish`；清單項目依位置重排
- [x] 4.3 `excluded_invisible`、`pdf_page_not_parsed`、`unsupported_comment`
- [x] 4.4 單元測試（假的 `ctx.ocr.document`）：角色與層級、order、origin（文字層與 OCR 頁）、看不到的文字、一頁失敗、表格的合併格與底色
- [x] 4.5 plugin 碰 pdfium 的地方持模組內的鎖（同一 project 的多份 PDF 同時處理）；確認服務崩潰時每頁記 `pdf_page_not_parsed`、頁面影像照常產出

## 5. 驗證與文件

- [x] 5.1 `tests/conformance/` 加 PDF 的腳本：以實際系統只跑 Extract，處理 `sample-pdf-01.pdf` 與掃描版，逐項核對 `expected.json`（文字、角色、order、表格逐格、圖片、頁首頁尾、陷阱），並通過 `tests/conformance/extract.py`；列出數字
- [x] 5.2 只跑 Extract 時確認下游 plugin（ocr、figure_type、figure、table_image、page）對 PDF 文件照常完成；`blocks`、`marks` 不產出、不失敗
- [x] 5.3 同一 project 上傳一份 pptx（`sample-01`）與兩份 PDF（文字版與掃描版），由 5.1 的腳本一起做，確認兩者各自只由對應的 plugin 解析
- [x] 5.4 `uv run pytest -q tests/test_extract_pdf.py tests/test_plugins.py tests/test_platform.py tests/test_sdk.py`
- [x] 5.5 提供 README（Extract 的部件表、OCR 服務）、A1（5.1 `formats`、5.2 `ctx.ocr.document`、1.3 `kind: page`）、design-notes（D153）要合併的文字
