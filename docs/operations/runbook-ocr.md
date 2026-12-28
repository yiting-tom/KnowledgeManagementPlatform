# OCR 服務營運手冊

| | |
|---|---|
| 狀態 | 初稿（2026-12-09），待團隊審閱 |
| 依據 | `deploy/ocr/server.py`、`deploy/ocr/start.sh`、`README.md`「OCR 服務」、`design-notes.html` D143、D149、D153 及其後的並行問題紀錄、`openspec/changes/` 下 `recognize-table-images`、`trim-table-region`、`extract-pdf-docling` 的 design 與 tasks |
| 機器上的核對 | **本版完全未在機器上核對。** 撰寫時（2026-12-09）從筆電連跳板主機 `<JUMP_HOST>` 兩次都逾時（`ssh: connect to host … port 22: Operation timed out`），`<OCR_HOST>` 上的行程、埠、檔案、校驗碼與日誌都沒有看到。下文凡是描述 `<OCR_HOST>` 現況的內容，都只是 repo 與設計紀錄寫的，標為「未在機器上核對」 |
| 範圍 | `<OCR_HOST>:8765` 的 OCR 服務。Embedding 服務（`<OCR_HOST>:8766`，`deploy/embed/`）只有第 7.2 節的部署說明，其餘各節不涵蓋它 |

`<OCR_HOST>` 上的操作分兩類。**唯讀**（看行程、埠、檔案、日誌、`GET /`）隨時可做。**會改變服務的**（重啟、換檔、在試驗埠起服務、送會觸發推論的請求）要先取得需求方同意；D153 的部署就是在「需求方於 2026-12-08 允許重啟 `<OCR_HOST>` 的 OCR 服務」之後才做的。

### 佔位符

本文不寫內部主機的實際位址與帳號。指令裡用下列佔位符。執行前把佔位符換成實際值。

| 佔位符 | 代表什麼 | 對應的環境變數 |
|---|---|---|
| `<OCR_HOST>` | 跑 OCR 服務與 Embedding 服務的內部主機（IP 或主機名稱）。這台主機沒有對外網路 | `KMP_OCR_HOST` |
| `<USER>` | 登入 `<OCR_HOST>` 用的帳號 | `KMP_REMOTE_USER` |
| `<JUMP_HOST>` | 跳板主機在你的 ssh 設定裡的別名。只有它能連到 `<OCR_HOST>` | `KMP_JUMP_HOST` |
| `<MODEL_HOST>` | 跑對話 model（LiteLLM 後面的 aird-35b）的內部主機 | 無。repo 的程式不連它 |
| `<HOST_C>` | 第三台內部主機。設計紀錄只在選主機時提到它 | 無。repo 的程式不連它 |

設計紀錄與 openspec 泛指這三台時寫「內部主機」。

實際的值由團隊內部文件提供。不要把實際的值寫進 repo。`deploy/embed/fetch.sh` 從上表的環境變數讀這些值。平台讀 `KMP_OCR_URL`（`http://<OCR_HOST>:8765`）與 `KMP_EMBED_URL`（`http://<OCR_HOST>:8766`）。

## 1. 服務概觀

| 項目 | 內容 | 出處 |
|---|---|---|
| 機器 | `<OCR_HOST>`，沒有對外網路，只能由跳板主機單向連入 | `README.md`、`start.sh` |
| 埠 | 8765（`server.py` 的預設值；`start.sh` 可用 `KMP_OCR_PORT` 改） | `server.py` 第 312 行、`start.sh` 第 14 行 |
| 執行方式 | `nohup` 背景行程，`ThreadingHTTPServer` 綁 `0.0.0.0`。不是 systemd 服務，主機重開機後不會自己起來 | `start.sh`、`README.md` |
| 運算 | CPU，不用 GPU | `server.py` 開頭 |
| 呼叫者 | 只有平台的 gateway（`packages/kmp-platform/src/kmp_platform/gateway.py` 的 `ocr`、`table`、`document`），位址取自 `KMP_OCR_URL`（`http://<OCR_HOST>:8765`）。開發時 `tests/conformance/table_shots.py` 會直接呼叫 `/table` | `gateway.py`、`README.md` |

### 端點

| 端點 | 做什麼 | 引擎名稱（`X-Engine` 須相符） | 用到它的 plugin |
|---|---|---|---|
| `POST /ocr` | body 是影像。RapidOCR 讀字，回傳文字行、範圍（0–1）、信心值 | `rapidocr-3.10.0` | `core.extract.ocr` |
| `POST /table` | body 是影像。docling 版面模型找表格、TableFormer 判定列欄與合併格、RapidOCR 讀字；OpenCV 取格線與每格底色。範圍吃進表格外的內容時裁掉後再辨識一次；只有一欄的不回傳（D149） | `docling-tableformer-2.155.0-trim1` | `core.extract.table_image` |
| `POST /document` | body 是單頁 PDF。docling 的 PDF pipeline 依閱讀順序列出元素；讀者看不到的文字標 `visible: false`；沒有看得到的文字層或亂碼多的頁改走整頁 OCR，回傳 `ocr: true`（D153） | `docling-2.155.0` | `core.extract.pdf` |
| `GET /` | 回傳三個引擎名稱，不做推論 | — | 健康檢查用。gateway 收到 400 時也用它核對引擎（D263） |

引擎名稱由 `server.py` 依安裝的套件版本組出（第 31–33 行）。`/table` 名稱的字尾 `-trim1` 是手動加的：`/table` 的後處理改變時加一，plugin 的 `engine` 與 manifest 的 `models` 要一起改，否則服務回 400（`trim-table-region` design 的 Migration Plan 第 2 點）。

### 模型與套件版本（依 repo，未在機器上核對）

| 項目 | 版本 | 出處 |
|---|---|---|
| RapidOCR | 3.10.0，模型 PP-OCRv6 small（det、rec）與 `ch_ppocr_mobile_v2.0_cls_mobile`，隨 wheel 附帶 | `start.sh`、`server.py` 第 66 行 |
| onnxruntime | 1.24.3 | `start.sh` |
| docling | 2.155.0 | `start.sh` |
| 版面模型與 TableFormer | heron、`docling-models` v2.3.0；從 `~/ke-docling/models` 讀取，不下載 | `recognize-table-images` design、`server.py` 第 34 行 |
| 其他 | docling-ibm-models 4.0.5、torch 2.15 CPU、opencv-python-headless、pypdfium2 5.15 | `recognize-table-images` design、`extract-pdf-docling` design |
| Python | 3.12（`uv venv --python 3.12`） | `start.sh` |

### 並行與資源

- `/ocr` 一次處理一張（`_lock`）。`/table` 與 `/document` 共用 `_table_lock`，整個服務同一時間只有一件 docling 工作；`/document` 讀文字層時另持 docling 的 `pypdfium2_lock`（`server.py` 第 246–256 行）。
- docling 在第一次呼叫 `/table` 或 `/document` 時才載入。第一次 `/table` 約多 7–13 秒（D143）；`/document` 的 converter 第一次轉換約多 3–5 秒（`extract-pdf-docling` design 試驗結果）。
- `/document` 的 converter 常駐記憶體 1.4–1.6 GB，開 OCR 的版本 2.3–2.7 GB（同上）。
- 服務不保存、不記錄影像與辨識出的文字（`server.py` 開頭）。

## 2. 檔案與目錄

**以下全部未在機器上核對**，是 repo 與設計紀錄所寫的位置。

| 路徑（`<OCR_HOST>`，使用者 `<USER>`） | 內容 | 出處 |
|---|---|---|
| `~/kmp-ocr/server.py` | 線上執行的服務程式，應與 repo 的 `deploy/ocr/server.py` 相同 | `README.md` |
| `~/kmp-ocr/start.sh` | 啟動腳本 | `README.md` |
| `~/kmp-ocr/.venv/` | 服務的 Python 環境，由 `start.sh` 建立 | `start.sh` |
| `~/kmp-ocr/wheels/` | 由跳板主機下載後推過來的 wheel（onnxruntime、flatbuffers、protobuf，linux x86_64 cp312） | `start.sh` |
| `~/kmp-ocr/server.log` | 服務的標準輸出與錯誤輸出（`start.sh` 每次啟動以 `>` 覆寫） | `start.sh` |
| `~/ke-docling/wheels/` | 原型 KE 留下的 wheel：docling、torch CPU、opencv、rapidocr 與相依套件 | `start.sh` |
| `~/ke-docling/models/` | 版面模型與 TableFormer | `server.py`、`start.sh` |

### 備份檔

| 檔名 | 是哪一次變更前的 `server.py` | 出處 |
|---|---|---|
| `~/kmp-ocr/server.py.bak-before-trim` | `trim-table-region`（D149，2026-12-08）部署前：有 `/ocr`、`/table`，`/table` 不裁切，引擎名稱沒有 `-trim1` | D149、`trim-table-region` tasks 3.3 |
| `~/kmp-ocr/server.py.bak-before-document` | `extract-pdf-docling` 第一次部署（加 `/document`）前：即裁切版 | D153 |
| `~/kmp-ocr/server.py.bak-before-pdfium-lock` | pdfium 鎖的修正部署前：已有 `/document`，但文字層讀取在鎖外，是會 segfault 的那一版 | `extract-pdf-docling` tasks 2.4 |

`recognize-table-images`（D143，加 `/table`）部署前有沒有備份，設計紀錄沒有寫。

### 試驗目錄

| 路徑與埠 | 用途 | 狀態（依紀錄） |
|---|---|---|
| `~/kmp-trim-trial/`、port 8798 | D149 的裁切試驗 | tasks 3.1、3.3 記載已清除 |
| `~/kmp-pdf-trial/` | D153 的 PDF 可行性試驗 | 紀錄沒有寫是否清除 |
| 並行測試用的「試驗埠」 | pdfium 鎖修正前後的並行測試 | 埠號與是否清除，紀錄都沒有寫 |

備份檔與未清除的試驗目錄哪些可以刪、何時刪：**待需求方決定**。在決定之前不要刪除；它們是「失敗時換回」唯一的來源。

## 3. 日常檢查

以下指令都是唯讀的。`<OCR_HOST>` 經跳板主機 `<JUMP_HOST>` 連線：`ssh <JUMP_HOST> 'ssh <USER>@<OCR_HOST> "…"'`。

### 服務是否在跑

```bash
# 從筆電（README.md 記載筆電可直接連 <OCR_HOST>:8765）
curl http://<OCR_HOST>:8765/
# 預期：{"engine": "rapidocr-3.10.0", "table_engine": "docling-tableformer-2.155.0-trim1", "document_engine": "docling-2.155.0"}

# 筆電連不到時，經 <JUMP_HOST> 轉送（README.md）
ssh -L 8765:<OCR_HOST>:8765 <JUMP_HOST>      # 另開一個終端機後：curl http://127.0.0.1:8765/

# 在 <OCR_HOST> 上看行程與埠
ssh <JUMP_HOST> 'ssh <USER>@<OCR_HOST> "pgrep -af kmp-ocr/server.py; ss -ltnp | grep 8765"'
```

`GET /` 不做推論，可以隨時送。不要用 `POST` 端點做健康檢查：每個 `POST` 都會觸發推論。

`GET /` 回傳的三個名稱與上表相符，只代表引擎版本對；`/table` 的後處理或 `/document` 的程式改了但名稱沒改的情況看不出來，要比對校驗碼。

### 跑的是哪一版

```bash
# repo 端
shasum -a 256 deploy/ocr/server.py deploy/ocr/start.sh
# 線上
ssh <JUMP_HOST> 'ssh <USER>@<OCR_HOST> "sha256sum ~/kmp-ocr/server.py ~/kmp-ocr/start.sh ~/kmp-ocr/server.py.bak-before-*"'
```

撰寫時 repo（未提交的工作區與 commit `38b7e1b` 相同）的校驗碼：

| 檔案 | SHA-256 |
|---|---|
| `deploy/ocr/server.py` | `1c26635cf96be8bc5f800b09f5e813b1d5c96b32ec3f88f3d17438cfab7f366a` |
| `deploy/ocr/start.sh` | `aeb2d29f41b4a3bf02406f2741df66e39edb9a9697cf7821b460bcf1e5716787` |

2026-12-10 遮掉內部主機資訊時改了 `deploy/ocr/start.sh` 開頭的註解與 `deploy/ocr/server.py` 第 34 行的註解。所以現在 repo 的兩個檔的校驗碼都與上表不同。上表仍是 commit `38b7e1b` 的值。程式碼本身沒有改。

線上檔的校驗碼未取得（連線失敗）。檔案相同仍不代表行程載入的是這一版：換檔後沒有重啟，行程跑的是舊程式。要確認行程的啟動時間晚於檔案的修改時間：

```bash
ssh <JUMP_HOST> 'ssh <USER>@<OCR_HOST> "ps -o pid,lstart,args -p \$(pgrep -f kmp-ocr/server.py); ls -l --time-style=full-iso ~/kmp-ocr/server.py"'
```

### 看日誌

```bash
ssh <JUMP_HOST> 'ssh <USER>@<OCR_HOST> "tail -n 100 ~/kmp-ocr/server.log"'
```

`server.log` 的內容是啟動時的一行 `rapidocr-3.10.0 / docling-tableformer-2.155.0-trim1 listening on :8765`，以及 `http.server` 預設的每筆請求紀錄（來源位址、時間、方法、路徑、狀態碼）。不含影像與辨識出的文字。每次執行 `start.sh` 會覆寫這個檔，重啟前若要保留，先另存。

## 4. 部署與回復

以下依 D149（`trim-table-region` Migration Plan 與 tasks 3.1–3.3）、D153（`extract-pdf-docling` tasks 2.3、2.4）實際做過的流程歸納。標「中斷」的步驟會讓服務短暫無法回應，**須事先取得需求方同意**；標「推論」的步驟會對服務送需要模型運算的請求，也須事先同意。

### 步驟

| # | 步驟 | 影響 | 依據 |
|---|---|---|---|
| 1 | 取得需求方同意（重啟 `<OCR_HOST>:8765`、在試驗埠跑模型） | — | D153 |
| 2 | 部署前，對線上服務記錄一份基準回應：同一批影像送 `/ocr`、`/table` 存下 JSON（D153 用 31 張圖，共 62 項回應） | 推論 | D153 |
| 3 | 在另一個目錄與埠起新版試跑（D149：`~/kmp-trim-trial/`、port 8798），對試驗埠跑第 5 節的檢驗腳本，與線上的數字比較 | 推論；不影響 8765 | `trim-table-region` design Migration Plan 第 1 點 |
| 4 | 備份線上程式：`cp ~/kmp-ocr/server.py ~/kmp-ocr/server.py.bak-before-<變更名>` | — | D149、D153 的備份檔命名 |
| 5 | 把 repo 的檔案推上去並重啟（`start.sh` 會先 `pkill` 舊行程再以 `nohup` 起新的） | **中斷** | `README.md` |
| 6 | `GET /` 確認引擎名稱；再送步驟 2 同一批影像，逐項比對，`/ocr`、`/table` 應沒有差異（引擎名稱改了的端點除外） | 推論 | D143、D149、D153 |
| 7 | 對正式服務跑第 5 節的檢驗腳本，數字要與試驗相同 | 推論 | D149、D153 |
| 8 | 引擎名稱有改時，同時更新 plugin 的 `defaults.yaml` 的 `engine` 與 `manifest.yaml` 的 `models` 並升版 | — | `trim-table-region` tasks 3.2 |
| 9 | 清掉試驗目錄與試驗埠的行程（D149 有做；清除前確認是否要保留，見第 2 節） | — | `trim-table-region` tasks 3.3 |

步驟 5 的指令（`README.md`，從 repo 根目錄執行）：

```bash
COPYFILE_DISABLE=1 tar cf - -C deploy/ocr start.sh server.py | ssh <JUMP_HOST> "ssh <USER>@<OCR_HOST> 'mkdir -p ~/kmp-ocr && cd ~/kmp-ocr && tar xf - && ./start.sh'"
```

中斷的長度：`start.sh` 停掉舊行程到新行程開始聽埠之間（套件已裝好時 `uv pip install` 不重裝）。之後第一個 `/table`、`/document` 請求要再付一次模型載入（見第 1 節）。gateway 對連不上會隔 2 秒、10 秒各重試一次。仍失敗時，pipeline 的呼叫依序再等 20、40、60、120 秒，每等一次再試 3 次（D247）。所以約 5 分鐘內恢復的中斷，不用重跑。

步驟 3 的補充：`start.sh` 只 `pkill` 自己目錄下的 `server.py`（`pkill -f "$PWD/server.py"`），所以在另一個目錄以 `KMP_OCR_PORT=<試驗埠> ./start.sh` 啟動不會停掉 8765。但 `start.sh` 會在該目錄另建 `.venv`，並從該目錄的 `wheels/` 找 wheel；D149、D153 試驗時實際怎麼建環境，紀錄沒有寫（D153 的可行性試驗直接用了 `~/kmp-ocr/.venv`）。

步驟 2 與 6 的比對程式不在 repo 裡，只有結果記在設計紀錄。

### 失敗時換回備份

依 `trim-table-region` design 的回復步驟「還原 `server.py` 的備份與 plugin 的版本」：

```bash
ssh <JUMP_HOST> 'ssh <USER>@<OCR_HOST> "cd ~/kmp-ocr && cp server.py.bak-before-<變更名> server.py && ./start.sh"'   # 中斷
curl http://<OCR_HOST>:8765/
```

換回之後注意：

- 換回 `bak-before-trim`：`/table` 的引擎名稱變回 `docling-tableformer-2.155.0`，現行 `core.extract.table_image` 送的是 `…-trim1`，服務會回 400。gateway 收到 400 時用 `GET /` 核對引擎，不符時 `core.extract.table_image` 的單位記為 `failed`（code 是 `RuntimeError`，detail 寫出兩邊的引擎）。它是選用的 plugin，所以報告的狀態是 `partial`（D263）。plugin 要一起換回 0.2.0 之前的版本。
- 換回 `bak-before-document`：沒有 `/document`，`core.extract.pdf` 每頁記 `pdf_page_not_parsed`（404）。依 `extract-pdf-docling` Migration Plan，回復時移除這個 plugin。
- 換回 `bak-before-pdfium-lock`：是會 segfault 的那一版，除非為了重現問題，不應換回。
- 換回後 repo 的 `deploy/ocr/server.py` 與線上不同，第 3 節的校驗碼比對會不符，要在紀錄中寫明。

## 5. 部署後的檢驗

這些腳本都會對服務送推論請求（`table_images`、`pdf` 還會跑實際系統的 Extract，`pdf` 的 Extract 在正式服務上耗時 141 秒），執行前要取得同意。

| 腳本 | 測什麼 | 目前接受的數字 | 出處 |
|---|---|---|---|
| `uv run python -m tests.conformance.table_shots [服務位址]` | 只測服務：13 張合成截圖送 `/table`，逐格比對 | 正確 330/335 格；多出的列 0、欄 0、表 0 | D149、`trim-table-region` tasks 4.1 |
| `source ~/.config/kmp/gateway.env && export KMP_OCR_URL=… && uv run python -m tests.conformance.table_images` | 實際系統只跑 Extract，sample-02、sample-03 的 4 張貼圖表格 | 正確 120/122 格（兩格「— (idle)」讀成「(dil」，需求方 2026-12-08 接受） | D149、D153 |
| `source ~/.config/kmp/gateway.env && export KMP_OCR_URL=… && uv run python -m tests.conformance.pdf` | 實際系統只跑 Extract，`sample-pdf-01.pdf`、掃描版與 `sample-01.pptx` 放同一個 project | 印出「合格：…」，且數字與下一段相同 | D153 |
| 部署前後的 `/ocr`、`/table` 回應比對 | 見第 4 節步驟 2、6 | 62 項沒有差異 | D153 |

`pdf` 的數字（D153，2026-12-09 正式服務）：文字版段落完全相同 23/25（平均相似度 0.999）、角色 24/25、閱讀順序倒置 0、頁首頁尾 5/5、表 1 文字 20/20（合併格 18/20、紅色底色正確）、表 2 文字 196/196；掃描版段落 20/25（0.985）、角色 23/25、倒置 1、表 1 20/20、表 2 194/196；看不到的陷阱文字兩版都沒有洩漏。

注意：`table_shots` 與 `table_images` 只有全對才以 0 結束，在目前接受的數字下兩者都以 1 結束。判斷合格要看印出的數字，不是結束碼。`pdf` 以 0 結束代表合格檢查通過，段落等數字仍要人工對照。

本機的單元測試不連服務，可在部署前先跑：`tests/test_table_region.py`（`trim` 切的位置）、`tests/test_extract_pdf.py`。

## 6. 已知故障與處置

### 6.1 libpdfium 並行 segfault

| | |
|---|---|
| 經過 | 2026-12-08，第一版 `/document` 上線後，同時送多個 `/document` 時服務兩次在 `libpdfium.so` 裡 segfault，整個行程消失，`/ocr`、`/table` 也一起失敗 |
| 原因 | 讀文字層的 pypdfium2 呼叫（開檔、轉圖、畫面比較）在鎖外，與 docling 內部的 pdfium 呼叫同時發生；pdfium 不是 thread-safe |
| 已做的修正 | 服務端：文字層讀取與 docling 轉換放進同一把 `_table_lock`，文字層讀取另持 docling 的 `pypdfium2_lock`（不可重入，轉換前放開）；pdfium 物件在鎖內關閉。plugin 端：`plugins/extract_pdf` 碰 pdfium 的地方持模組內的鎖 `PDFIUM` |
| 修正的驗證與限制 | 舊版在試驗埠上以 16、10、32 條並行連線冷啟動 3 次、已載入 5 輪，**都沒有重現崩潰**，所以沒有實測證明修正擋住了當時的觸發條件；鎖只是從原理上排除 pdfium 被同時呼叫。新版冷啟動 1 輪、已載入 2 輪（每輪 66 件）結果與逐一送出相同、錯誤 0；部署後沒有新的 segfault（D153 之後的並行問題紀錄、`extract-pdf-docling` design） |
| 症狀 | 8765 突然不回應（連線被拒）；`pgrep` 找不到行程；平台端 PDF 每頁記 `pdf_page_not_parsed`，detail 是 `RemoteDisconnected` 或 `Connection refused`，pptx 的 `core.extract.ocr`、`core.extract.table_image` 執行失敗 |
| 怎麼確認 | 行程是被 signal 殺掉的，Python 不會留下 traceback，`server.log` 只會停在最後一筆請求。崩潰記在 kernel log，搜尋 `segfault` 與 `libpdfium`：`ssh <JUMP_HOST> 'ssh <USER>@<OCR_HOST> "journalctl -k --since today \| grep -i segfault"'` 或 `dmesg -T \| grep -i segfault`。這兩個指令在 `<OCR_HOST>` 上是否需要 root、2026-12-08 當時用哪個指令認出，紀錄沒有寫（見「未確認」） |
| 處置 | 先保存 `server.log`（`start.sh` 會覆寫它）與 kernel log 的那幾行；取得同意後執行 `~/kmp-ocr/start.sh` 重啟（中斷已經發生，重啟是恢復）；確認 `GET /`；平台端重跑受影響的文件 |
| 何時通報 | 修正後只要再出現一次 segfault 就通報：代表鎖沒有擋住，或有另一條路徑同時呼叫 pdfium。通報時附 kernel log 那一行、崩潰前後的 `server.log`、當時在跑的 project 與文件 |

### 6.2 服務無回應（行程不在）

| | |
|---|---|
| 症狀 | `curl http://<OCR_HOST>:8765/` 連線被拒；平台端 `core.extract.ocr`、`core.extract.table_image` 的執行狀態為 `failed`（check 的 code 是例外名稱，例如 `URLError`），沿用上一次的輸出；`core.extract.pdf` 每頁記 `pdf_page_not_parsed`，但狀態仍為 ok（見 7.2） |
| 怎麼確認 | `pgrep -af kmp-ocr/server.py` 沒有結果；`server.log` 最後幾行有無 traceback；kernel log 有無 segfault（6.1）；`uptime` 看主機是否重開過（重開後服務不會自己起來） |
| 處置 | 取得同意後執行 `~/kmp-ocr/start.sh`，確認 `GET /` |
| 何時通報 | 行程消失但找不到原因、或同一天內第二次發生時 |

### 6.3 逾時與很慢

| | |
|---|---|
| 背景 | gateway 每次呼叫逾時 600 秒；逾時、連不上、429、5xx 各隔 2 秒、10 秒重試，共最多 3 次。之後的等待見第 4 節「步驟」的「中斷的長度」（D247）。服務的 docling 工作一次一件，排隊的請求會等前面的做完。單頁 `/document` 試驗最慢 34 秒（`<OCR_HOST>` 滿載時），需要裁切的 `/table` 每張約 8–15 秒 |
| 症狀 | Extract 遠比平常慢；最後以 `TimeoutError` 失敗（PDF 是該頁 `pdf_page_not_parsed`） |
| 怎麼確認 | `uptime` 看 load average（試驗期間 `<OCR_HOST>` 有其他工作，load average 27–124，32 核）；`server.log` 看請求是否仍陸續完成 |
| 處置 | 服務仍在處理就等它做完；不要為了解決慢而重啟（會中斷其他請求，且要再付一次載入）。結果有快取，重跑時已完成的頁不再送出 |
| 何時通報 | 單一請求超過 600 秒逾時，或 `<OCR_HOST>` 的負載長時間使 Extract 無法完成時 |

### 6.4 VPN 或跳板中斷

| | |
|---|---|
| 症狀 | 從筆電 `curl <OCR_HOST>:8765` 或 `ssh <JUMP_HOST>` 都逾時。平台在筆電上跑時，gateway 對 OCR 的呼叫會先等連線逾時再重試，現象與 6.2 相同（`ocr`、`table_image` 失敗，PDF 每頁 `pdf_page_not_parsed`、狀態 ok） |
| 怎麼確認 | `ssh <JUMP_HOST> 'echo ok'` 也逾時，就是網路而不是服務的問題（本文撰寫時的情況：`ssh: connect to host … port 22: Operation timed out`） |
| 處置 | 不要反覆重試；等連線恢復後先 `GET /` 確認服務本身沒事，再重跑受影響的文件。此時不能對 `<OCR_HOST>` 做任何事，也看不到它的狀態 |
| 何時通報 | 需要部署或排除服務故障、但連線長時間無法恢復時 |

## 7. 已知限制與未決事項

以下兩項在設計紀錄中標為「待決定」，**待需求方決定**，本文不提出處理方式。

1. **`extract_render` 與 PDF plugin 之間沒有共用的 pdfium 鎖。** `core.extract.render` 也在行程內使用 pdfium，`core.extract.pdf` 的鎖 `PDFIUM` 只在自己的模組內，兩者同時執行時可能同時呼叫 pdfium。這是平台端（plugin 行程）的問題，不在 OCR 服務上。
2. **整份 PDF 因連線錯誤每頁都失敗時，狀態仍是 ok。** `core.extract.pdf` 把連線錯誤、逾時、服務回錯誤都當成該頁失敗（引擎不符除外，D263），記 warning `pdf_page_not_parsed`，該頁的 `page_image`、`container` 照常產出；所以服務整個停掉時，PDF 的執行看起來是成功的，只能從 warning 看出。相對地，`core.extract.ocr`、`core.extract.table_image` 在同樣情況下是 `failed`。

其他已知限制（設計紀錄已記載，不是待決事項）：

- 整個服務同時只有一件 docling 工作（`/table`、`/document` 共用一把鎖）；吞吐不夠時改成多行程（`extract-pdf-docling` design）。
- 服務以 `nohup` 啟動，主機重開機後要手動執行 `~/kmp-ocr/start.sh`（`README.md`）。
- 引擎名稱不符時服務回 400，平台把整個單位記為 `failed`（D263）。`GET /` 沒有回傳引擎名稱時無法核對，仍當成單張圖的問題。換 `/table` 的後處理或升版時，服務與 plugin 必須一起換（`trim-table-region` design）。
- 掃描頁慢，100 頁的掃描檔約 10–30 分鐘（`extract-pdf-docling` design）。

## 未確認

1. `<OCR_HOST>` 上的一切現況：行程是否在跑、埠、`~/kmp-ocr/` 的檔案清單、線上 `server.py` 的校驗碼是否等於 repo 的 `1c26635c…`、三個備份檔是否都在、`server.log` 的內容。撰寫時連線失敗，**全部未在機器上核對**。
2. `GET /` 目前實際回傳的值（本文寫的是 `README.md` 記載的預期值）。
3. `~/kmp-pdf-trial/` 與並行測試的試驗埠是否已清除；並行測試用的埠號。
4. `recognize-table-images`（加 `/table`）部署前是否留有備份。
5. 2026-12-08 的 segfault 是用哪個指令、從哪裡認出的；`<OCR_HOST>` 上 `<USER>` 能否不經 root 讀 `dmesg` 或 `journalctl -k`。
6. 試驗服務的環境怎麼建（另建 `.venv` 或共用 `~/kmp-ocr/.venv`；試驗目錄有沒有 `wheels/`）。
7. 部署前後 62 項回應比對與 16 執行緒並行測試所用的程式不在 repo 裡，指令無法給出。
8. 重啟造成的中斷實際多長、gateway 的重試是否足以吸收，沒有量測。
9. `extract-pdf-docling` tasks 2.4 寫「先用舊版在試驗埠重現崩潰」，但同一變更的 design 與設計紀錄寫舊版**未**重現崩潰；本文採 design 與設計紀錄的說法。（2026-12-09 已把 tasks 2.4 改成與 design 一致）

## 7. 從 README 搬來的說明：OCR 服務與 Embedding 服務

2026-12-10 從根目錄 `README.md` 逐字搬來。本文其他節寫的「`README.md`」「README.md「OCR 服務」」都指本節。

### 7.1 OCR 服務

OCR 是 `<OCR_HOST>` 上的一個小型 HTTP 服務（`deploy/ocr/`，RapidOCR 3.10、PP-OCRv6 small，CPU 執行），只由平台的 gateway 呼叫，位址由 `KMP_OCR_URL` 提供。`POST /ocr` 讀字；`POST /table` 辨識表格（docling 2.155 的版面模型與 TableFormer，模型讀 `~/ke-docling/models`，第一次呼叫時才載入，之後一張約 1.5–4 秒）（D143）；`POST /document` 解析一頁 PDF（docling 2.155），回傳版面項目：角色、位置、層級、表格、圖說（D153）。讀者看不到的文字（白色字、被蓋住的字）以畫面比較判斷——同一頁轉兩次圖，一次移除文字，文字範圍內改變的像素不到 1% 就標為看不到，plugin 不產出並記 info `excluded_invisible`。看得到的字不到一半、或亂碼達一成的頁改用整頁 OCR。一頁解析失敗記 warning `pdf_page_not_parsed`，該頁仍有 `page_image` 與 `container`；頁面上有註解記 `unsupported_comment`。PDF 給不出文字顏色、粗體、上下標、標題層級、替代文字與圖表的原始資料；跨頁表格不合併。

```bash
# 部署或更新（從筆電經 <JUMP_HOST> 推到 <OCR_HOST>，再啟動）
COPYFILE_DISABLE=1 tar cf - -C deploy/ocr start.sh server.py | ssh <JUMP_HOST> "ssh <USER>@<OCR_HOST> 'mkdir -p ~/kmp-ocr && cd ~/kmp-ocr && tar xf - && ./start.sh'"
curl http://<OCR_HOST>:8765/        # {"engine": "rapidocr-3.10.0", "table_engine": "docling-tableformer-2.155.0-trim1", "document_engine": "docling-2.155.0"}
```

- `<OCR_HOST>` 沒有對外網路：套件從該機的 wheel 目錄離線安裝，缺的 wheel 由跳板主機下載後推過去，細節寫在 `start.sh` 開頭。
- 服務以 `nohup` 啟動，主機重開機後要再執行一次 `~/kmp-ocr/start.sh`。紀錄在 `~/kmp-ocr/server.log`，不含影像與辨識出的文字。
- 筆電可以直接連到 `<OCR_HOST>:8765`。連不到的環境改用 `ssh -L 8765:<OCR_HOST>:8765 <JUMP_HOST>`，並把 `KMP_OCR_URL` 設為 `http://127.0.0.1:8765`。
- 引擎名稱帶版本（`rapidocr-3.10.0`），寫在 `plugins/extract_ocr` 的 `manifest.yaml` 與 `defaults.yaml`；表格引擎（`docling-tableformer-2.155.0-trim1`）寫在 `plugins/extract_table_image` 的兩個檔案。換引擎或升版時兩處一起改，快取會自然失效。

### 7.2 Embedding 服務與混合檢索

Embedding 服務只有本節的說明，本文其他節不涵蓋它。

發佈 artifact 時，平台為每個 chunk 建稠密向量；查詢時 BM25 與向量兩路各取候選，以 RRF 合併（D127）。用的 model 記在 artifact version 上，查詢時用同一個；沒有設定 `KMP_EMBED_URL` 時發佈的版本只用 BM25。

Embedding 是 `<OCR_HOST>` 上的另一個小型 HTTP 服務（`deploy/embed/`，`BAAI/bge-m3` 的 ONNX 版，1024 維，CPU 執行），只由平台的 gateway 呼叫，結果以 project 為界快取。

```bash
# 模型檔：由 <JUMP_HOST> 下載後直接推到 <OCR_HOST>（約 2.2 GB，可續傳）
export KMP_JUMP_HOST=<JUMP_HOST> KMP_OCR_HOST=<OCR_HOST> KMP_REMOTE_USER=<USER>   # fetch.sh 需要，沒設會停下
B=https://huggingface.co/BAAI/bge-m3/resolve/main/onnx
for f in tokenizer.json model.onnx model.onnx_data; do deploy/embed/fetch.sh $B/$f /home/<USER>/kmp-embed/bge-m3/$f; done
# 部署或更新
COPYFILE_DISABLE=1 tar cf - -C deploy/embed start.sh server.py | ssh <JUMP_HOST> "ssh <USER>@<OCR_HOST> 'mkdir -p ~/kmp-embed && cd ~/kmp-embed && tar xf - && ./start.sh'"
curl http://<OCR_HOST>:8766/        # {"model": "bge-m3", "dim": 1024}
```

- 與 OCR 服務相同：以 `nohup` 啟動，主機重開機後要再執行 `~/kmp-embed/start.sh`；不保存、不記錄送來的文字。
- 每段文字只取前 2048 個 token 計算向量（CPU 上約 1 到 2 秒一段）。換 model 時改 `KMP_EMBED_MODEL` 與服務，並重新發佈 artifact。
- 平台一次最多送 32 段文字（D246）。服務仍是一段一段算。
- 服務短暫中斷時，平台自動等待，做法和 OCR 相同（D247）。查詢不等：重試 2 次（約 12 秒）後回報 embedding 服務無法使用。
