## Why

M1 的 Extract 是單一 plugin：換 OCR 或改一個提示詞都得整個重跑，也無法單獨審核其中一步；圖片只靠視覺 model 抄字，實測會抄錯（`LCL` 讀成 `LGL`），而且看不到用圖形組合做的強調標記。目標是讓階段內部可以拆開、各部件各自升級，並讓預設值好到多數資料管理 project 只改設定、不寫程式（D117–D125）。

## What Changes

- **階段內的部件就是 plugin**（D118）：同一階段內的 plugin 可讀取同階段其他 plugin 的產出，以 type 串接；同階段內不得形成循環。執行紀錄與略過判斷從「每階段每單位」改為「每 plugin 每單位」。**BREAKING**（A1 第 5.1、5.4 節）
- **Extract 拆成七個 plugin**（D117、D119–D121），取代 `plugins/extract_pptx`：解析、頁面轉圖、版面區塊、OCR、圖片分類、圖片描述、整頁解讀。版面區塊由程式依結構劃分。原型 KE 的連接線、儲存格圖片、圖片分類提示詞移植進來。
- **OCR 先於視覺 model**（D117）：OCR 與描述各存一筆、互不取代；描述須涵蓋 OCR 的數字與關鍵詞，不一致時記 warning 送審。
- **整頁解讀只輸出關係**（D121）：只能引用已存在的元素，由程式檢查。
- **OCR 經 gateway**：新增 `ctx.ocr.read`。OCR 引擎視為一種 model，受 manifest 的 `models` 宣告與 gateway 的計量、稽核管控。OCR 服務部署在 81.x。**BREAKING**（A1 第 5.2 節新增 handle）
- **呼叫結果快取**（D125）：gateway 對同一 project、同一 model、同樣輸入回傳上次結果；可強制重跑。
- **Project 的設定 profile**（D122–D124）：平台預設加 project 覆蓋；修改留版本與稽核；預設更新時沒覆蓋的自動跟上、覆蓋過的列出提醒；提供試跑以比較新舊產出。
- **A1 澄清**：plugin 可使用隔離環境內的暫存空間與隨套件交付的執行檔（頁面轉圖需要 LibreOffice）。

不在本次範圍：Densify 改為原子事實（下一個變更）；PDF 的版面模型；embedding 檢索；審核介面。

## Capabilities

### New Capabilities
- `stage-components`：同階段 plugin 以 type 串接、執行順序、每 plugin 每單位的執行紀錄與略過、選用部件。
- `extract-pptx`：pptx 的七個 Extract plugin各自的輸入、輸出與檢查。
- `project-profile`：預設與覆蓋、可改與不可改的項目、版本與稽核、預設更新的提醒、試跑。
- `gateway-services`：OCR 經 gateway 呼叫、呼叫結果快取與強制重跑。

### Modified Capabilities
- `sdk-interfaces`：Plugin 介面新增 `ctx.ocr.read`、`model.call` 的 `cache` 選項、manifest 的 `optional` 欄位。

## Impact

- `spec/A1-contract-and-interfaces.md`：升為 0.6-draft，修改第 5.1、5.2、5.4、5.5 節。
- `packages/kmp-sdk`：`kmp.plugin` 新增 `OcrHandle` 與 manifest 欄位。
- `packages/kmp-platform`：`pipeline`（串接與每 plugin 的執行紀錄）、`gateway`（OCR 與快取）、`storage`（`runs` 加 plugin 欄、快取表）、`control`（profile）、`show`（依 plugin 檢視）。
- `plugins/`：移除 `extract_pptx`，新增七個 plugin；`densify_basic` 的 `input_types` 改為列出它要讀的 type。
- 新的外部相依：81.x 上的 OCR 服務（`deploy/ocr/`）；頁面轉圖需要 LibreOffice 與 `pypdfium2`。
- 驗收測試 1 須在新的 Extract 上維持通過。

## 追加（2026-12-06，D127）

實測後測試 1 未穩定通過，需求方決定在本變更內追加 embedding 混合檢索：發佈時建稠密向量索引，查詢時 BM25 與向量以 RRF 合併；embedding 服務（bge-m3）在 81.x，經 gateway 呼叫。原先列為不在範圍的「embedding 檢索」因此納入。
