# Knowledge Management Platform

公司的知識管理平台與 agent 標準化。設計見 `design-notes.html`（含決策紀錄），規範見 `spec/A1-contract-and-interfaces.md`，架構圖見 `docs/architecture/`。

目前的程式碼：SDK 的介面宣告、驗收測試框架、平台的 M1 最小切片（從上傳 pptx 到問答引用到頁），拆成七個部件的 Extract（變更 `extract-components`），以及 Extract 跨格式共用的輸出與合格檢查（變更 `extract-shared-types`）。

**M1 不提供的保證**：plugin 與 agent 和平台在同一個行程內執行，沒有隔離；沒有 Keycloak、審核、撤回、版本鎖定、agent memory；全平台共用一把 gateway key。這些屬於 M2、M3，對應的八個驗收測試目前會以 `NotImplementedError` 失敗。

## 目錄結構

```
spec/                 A1 等規範文件（以文字為準）
openspec/             變更提案與規格
samples/              合成的測試資料（不含任何真實資料）
packages/
  kmp-sdk/            第三方唯一可依賴的套件：kmp.contract / kmp.plugin / kmp.agent / kmp.access
  kmp-platform/       平台本體 kmp_platform.*（M1：control、storage、gateway、pipeline、artifact、access、agent_runtime、driver）
plugins/<name>/       每個 plugin 一個目錄，只依賴 kmp-sdk：extract_*（七個，見下）、densify_basic、compose_chunks
agents/<name>/        每個 agent 一個目錄，只依賴 kmp-sdk：qa
tests/
  acceptance/         九個驗收測試（F1）
  conformance/        plugin 的准入測試（B7，尚未建立）
deploy/               compose.yaml：開發機用的 PostgreSQL、MinIO、Milvus；ocr/、embed/：81.x 上的 OCR 與 embedding 服務
```

`kmp_platform` 之下的模組與負責的工作項目：`control`（A2）、`gateway`（A3）、`storage`（A4）、`pipeline`（B1、B6）、`profile`（B1）、`review`（C1）、`artifact`（C2）、`access`（D1）、`agent_runtime`（E1–E3）。各組開工時自行建立目錄，位置以此為準。在 `plugins/`、`agents/` 下新增含 `pyproject.toml` 的目錄即自動納入 workspace。

## 依賴規則

| 規則 | 檢查方式 |
|---|---|
| `kmp-sdk` 不得 import `kmp_platform`，除標準函式庫外沒有相依 | `tests/test_dependency_rules.py` |
| `plugins/*`、`agents/*` 不得 import `kmp_platform` | 同上 |
| `tests/acceptance` 不得 import `kmp_platform`；其中的 agent 與 plugin 只能用標準函式庫、`kmp`、`python-pptx` | 同上 |
| `kmp_platform` 不得 import `tests` | 同上 |
| `kmp_platform` 各模組只能經對方公開的介面互相呼叫；`access` 是唯一可讀 serving store 的模組，`gateway` 是唯一可持有 model 憑證的模組 | 審查 |

## 執行

需要 [uv](https://docs.astral.sh/uv/) 與 Python 3.11 以上。

```bash
uv sync
uv run pytest                                                    # 未指定受測系統：九個驗收測試失敗，其餘通過
KMP_HIT_RATE=0.2 KMP_DRIVER=tests.acceptance.fake:make uv run pytest   # 以假系統驗證測試框架本身：全部通過
KMP_DRIVER=<module>:<factory> uv run pytest tests/acceptance -m m1   # 對真實系統，只跑某個里程碑
```

| 標記 | 測試 |
|---|---|
| `m1` | 1 回答可引用到頁 |
| `m2` | 2 無 grant 取不到、3 儲存不混放、7 model 呼叫全經 gateway、8 agent 邊界 |
| `m3` | 4 撤回立即生效、5 審核不被重跑覆蓋、6 版本鎖定、9 換 plugin 不改框架 |

測試 1 的命中率門檻預設 0.8，可用 `KMP_HIT_RATE` 調整；其餘條件一律要求 100%。計分的 20 題是改寫過的（中文提問，文件多為英文術語），只做字面比對的假系統實測命中 5/20，所以對它要把門檻調低。

## 執行平台（M1）

```bash
docker compose -f deploy/compose.yaml up -d      # PostgreSQL :55432、MinIO :59000、Milvus :19530，只綁本機
export KMP_GATEWAY_URL=https://<LiteLLM 的位址>   # 不含 /v1
export KMP_GATEWAY_KEY=<key>                     # 只放環境變數，不要寫進檔案
export KMP_OCR_URL=http://192.168.81.18:8765     # OCR 服務，見下方「OCR 服務」
export KMP_EMBED_URL=http://192.168.81.18:8766   # embedding 服務；不設定時檢索只用 BM25
KMP_DRIVER=kmp_platform.driver:make uv run pytest -m m1 -s
docker compose -f deploy/compose.yaml down -v    # 清除，含資料
```

- 儲存的位址可用 `KMP_PG_DSN`、`KMP_S3_ENDPOINT`、`KMP_S3_ACCESS_KEY`、`KMP_S3_SECRET_KEY`、`KMP_MILVUS_URI` 覆寫，預設值對應 `deploy/compose.yaml`。
- Model 名稱寫在各 plugin 的 `defaults.yaml`（`extract_figure_type`、`extract_figure`、`extract_page`）與 `agents/qa/manifest.yaml`（問答），目前都是 `aird-35b-200k`。頁面轉圖需要本機有 LibreOffice（`soffice`）。
- 每個資料管理 project 有自己的 PostgreSQL schema（`dp_<key>`）、MinIO bucket（`dp-<key>`）；每個 artifact version 有自己的 Milvus collection。測試每次建立新的 project，不會自動清除。
- 檢視各階段的產物與執行狀況：`uv run python -m kmp_platform.show [project] [-s 階段] [-p 頁] [--plugin 名稱] [--full]`。唯讀，讀得到所有 project，屬於管理者的工具。加 `--html 檔案` 匯出成單一 HTML 檔：頁面影像疊上各元素的位置，旁邊列出各階段的產物、出處與檢查結果。
- 以 `aird-35b-200k` 實測（Extract 拆成七個部件、檢索為 BM25 加向量）：測試 1 的命中率兩次都是 17/20（門檻 0.8），圖片承載的 10 題都是 10/10。只用 BM25 時三次為 14、16、15／20，未穩定通過。10 頁、19 張圖片的樣本約需 4 分鐘：視覺 model 59 次、OCR 29 次。分析見 `openspec/changes/extract-components/design.md` 的「實測結果」。
- Pipeline 沒有「從頭跑到尾」的流程：`pipeline.pending()` 列出上游已變化的（plugin, 處理單位），`pipeline.run_unit()` 執行一個。M1 由 driver 以迴圈呼叫，M2 改由 Dagster 呼叫（D112–D115）。

## Extract 的部件

Extract 由八個 plugin 組成，各自記錄、略過、提交與檢視（D117–D121、D140）。順序不用另外定義：一個 plugin 的 `output_types` 與另一個的 `input_types` 相符，後者就排在前者之後並讀得到它的產出。

| Plugin（目錄） | 讀 | 寫 | 呼叫 | 選用 |
|---|---|---|---|---|
| `core.extract.render`（`extract_render`） | 來源 | `page_image` | LibreOffice | |
| `core.extract.pptx`（`extract_pptx`） | 來源、`page_image`（只用來看表格在畫面上的格線與底色） | `text`、`table`（原生表格與嵌入的活頁簿）、`chart`、`picture`、`container`；階段內部的 `pptx/connector`、`pptx/shape` | LibreOffice（只用來轉 EMF／WMF） | |
| `core.extract.blocks`（`extract_blocks`） | 上面的元素 | `structure`（`origin: program`）：flow、cell、group、contain | — | |
| `core.extract.ocr`（`extract_ocr`） | `picture`、`page_image` | `ocr` | OCR 服務 | |
| `core.extract.figure_type`（`extract_figure_type`） | `picture` | `figure_type` | 視覺 model | ✓ |
| `core.extract.figure`（`extract_figure`） | `picture`、`ocr`、`figure_type`、`text` | `figure`；貼圖的表格另有一筆 `table`（`origin: model`） | 視覺 model | ✓ |
| `core.extract.marks`（`extract_marks`） | `page_image`、`text`、`table`、`picture`、`chart`、`pptx/connector`、`pptx/shape` | `structure`（`kind: mark`，`origin: model`）：疊在其他元素上的標記 | 視覺 model（只有找到可能的標記時） | ✓ |
| `core.extract.page`（`extract_page`） | `page_image` 與以上各種 node | `structure`（`origin: model`）：元素之間的關係；`figure`：頁面上沒有元素對應的內容 | 視覺 model | ✓ |

### 跨格式共用的輸出（變更 `extract-shared-types`，D128–D138）

Extract 的輸出分兩層。下游各階段只讀共用層，所以加入新格式時只需要寫該格式的解析 plugin。

- **共用層**：`core/node.text`、`table`、`picture`、`chart`、`container`、`page_image`、`ocr`、`figure_type`、`figure`、`structure`。Payload 的 JSON Schema 在 `kmp.types`，框架在提交前驗證，不符的不提交（error `payload_schema`）。
- **格式專屬層**：例如 `pptx/connector`、`pptx/shape`，在 manifest 的 `internal_types` 宣告。框架不交給其他階段，其他階段的 plugin 宣告要讀時安裝會被拒絕。
- **位置只在 locator**：payload 沒有頁碼與範圍框，所以在文件前面插入一頁不會改變後面內容的指紋。每筆 record 的位置由框架算好，放在 `lineage.locators`，plugin 直接讀它。
- **每筆帶 `origin`**：`native`、`ocr`、`model`、`program`。框架會核對（error `origin_mismatch`）。
- **以讀者看到的畫面為準**：畫布外、標為隱藏、被不透明的矩形或圖片完全蓋住的內容不產出，只留一筆 `info`（`excluded_off_canvas`、`excluded_hidden`、`excluded_occluded`）。圖片存的是套用裁切、旋轉、翻轉、遮蓋之後的樣子。母片與版面配置上的圖形、背景圖、以圖片填滿的圖形會被讀到。
- **作者保留的內容**：隱藏的投影片與備忘稿照常擷取，標 `visibility: retained`。發佈時平台沿 lineage 收集，寫進 envelope 的 `retained`。
- **圖片描述可調整**：`core.extract.figure` 的設定有 `max_tokens`（回覆長度上限）與 `reasoning`（是否先推理再回答，預設關閉），整體或各圖片類型都可以由 project 覆蓋。開啟推理時推理的字數也算在 `max_tokens` 內。
- **暫時性的失敗會重試**：gateway 對逾時、連不上、429、5xx 重試兩次。
- **讀不到的內容留下 warning**：`unsupported_smartart`、`unsupported_embedded`（xlsx 以外的嵌入物件）、`unsupported_equation`、`unsupported_animation`、`unsupported_comment`、`unsupported_image`；文字或表格被部分蓋住、或被非矩形的圖形蓋到記 `partly_occluded`。

### 標記與表格（變更 `extract-marks-and-tables`，D140）

**標記**。打勾、打叉、圈、框、底線、箭頭、色塊是另一個圖形或小貼圖，單看它沒有意義，要和它疊著的元素一起看。`core.extract.marks` 的分工：

1. 程式依位置找出可能的標記與它的對象：沒有文字的圖形、沒有接上圖形的線、小圖片、只有符號的文字方塊（✓、X、○ 等），疊在或指向另一個元素，而且比對象小。蓋住別的元素的不透明矩形是遮蓋，不算。沒有找到的頁不呼叫 model。
2. 對象是表格時，程式依格線算出是哪一格。對象是文字時，把那個範圍從頁面影像裁出來放大，交給視覺 model 回答標記的種類與它標到原文的哪一段。
3. 程式核對：model 回答的片段必須是原文裡連續的一段，勾選的選項必須是原文裡方格後面的選項。不通過時重問一次；仍不通過就不產出，記 warning `mark_unresolved`。標記因此不會無聲地消失。
4. 每個標記一筆 `structure`：`mark`（`check`、`cross`、`circle`、`frame`、`underline`、`arrow`、`highlight`、`other`）、`members`（標記與對象）、`target_text` 或 `cell`。原生文字不被改寫。

方格勾選用同一套機制，一組選項一筆，列出 `checked` 與 `unchecked`。方格可以是文字或儲存格裡的符號（□ ☐），也可以是另外畫的小正方形（右邊緊鄰選項文字）。整頁解讀讀得到這些標記，不再把同一組元素回報為強調；Densify 把它寫成可讀的文字（例如「方格勾選：已勾選「合格」；未勾選「退回」、「保留」」）。門檻與提示詞在 `plugins/extract_marks/defaults.yaml`。

**表格**有三種來源，都成為 `core/node.table`，下游用同一種方式處理：

| 來源 | 怎麼讀 | `origin` |
|---|---|---|
| 原生表格 | 程式讀檔案 | `native` |
| 嵌入的活頁簿（xlsx） | 程式以 `openpyxl` 讀嵌入時顯示的範圍；值取顯示的值，公式另存在儲存格的 `formula` | `native` |
| 貼圖的表格（類型判定為 `table` 的圖片） | 視覺 model 轉成列與欄，以 OCR 核對數字（缺漏記 warning `table_ocr_not_covered`，格式不對記 `table_not_read`）；原有的描述照常產出 | `model` |

**儲存格的底色**以畫面為準，不問 model：原生表格從頁面影像取樣，貼圖的表格從圖片取樣，每格取出現最多的顏色。這樣讀得到表格樣式與佈景主題帶來的顏色（檔案裡沒有色碼）。轉圖時列會被文字撐高，所以先以影像上的格線對齊，再取樣；對齊後的格線記在表格的 locator（`grid`）。只保留有意義的底色：表頭、沒有色彩的（白、灰）、隔列變色不記；個別上色的格與唯一被標示的一列才記。規則在 SDK 的 `kmp.tables`，其他格式的 plugin 可以直接使用。檔案裡明寫色碼的格以檔案為準。

**選用的 plugin 失敗時**，同階段在它之後的 plugin 照常執行，只是讀不到它的輸出（與它被關閉時相同）。圖片描述因 gateway 逾時而失敗，不會讓版面關係與 Densify 停下來。

新格式的 Extract plugin 要通過 `tests/conformance/extract.py` 的合格檢查，並附自己的陷阱樣本。pptx 的陷阱樣本是 `samples/sample-03.pptx`：

```bash
uv run pytest tests/test_conformance.py                 # 不呼叫 model
uv run python -m tests.conformance.run_sample03         # 以實際系統處理（需要 gateway 與 OCR 的環境變數）
```

- OCR 先於視覺 model，兩者的結果各存一筆，互不取代。描述漏掉 OCR 讀到的數字或英數詞時會附上缺漏清單重問一次，仍缺就記 warning `ocr_not_covered`；OCR 信心值偏低記 `ocr_low_confidence`。
- 升級其中一個 plugin（改版本或設定）只會重跑它和讀它產出的 plugin。重跑時送給 model 的內容若和上次相同，gateway 直接回傳快取的結果，不再對外呼叫。快取以資料管理 project 為界。
- 上游階段有非選用的 plugin 還沒跑完或失敗時，下游階段不處理該文件。選用的 plugin 失敗不擋下游。

### 只改設定來客製（profile）

每個 plugin 的預設設定在它的 `defaults.yaml`，裡面的註解列出每一項的意義與提示詞可用的變數。資料管理 project 只記錄它改過的項目（D122–D124）：

```python
from kmp_platform import driver
kmp = driver.make()

# 只改 chart 這一類圖片的提示詞；其他類型與其他 plugin 仍用預設
overrides = {"core.extract.figure": {"types": {"chart": {"prompt": "{context}\n請特別列出每條管制界限的名稱與數值，再說明趨勢。"}}}}

kmp.trial("my-project", overrides, ["<來源版本的 id>"])   # 試跑：不提交，回傳每個 plugin 新增、消失、改變的 record id
kmp.set_profile("my-project", overrides, by="alice")       # 套用：產生新版本，回傳版本號
kmp.run_pipeline("my-project")                             # 只重跑受影響的 plugin；沒變的呼叫走快取
kmp.rollback_profile("my-project", 1, by="alice")          # 退回第 1 版（本身也是一個新版本）
kmp.profile_status("my-project")                           # 列出 project 覆蓋過、而平台之後更新了預設的項目
kmp.refresh("my-project", "core.extract.figure", "<來源版本的 id>")   # 強制重跑：這一次不讀快取
```

| 可以改 | 不能改 |
|---|---|
| 提示詞、圖片類型清單（必須保留 `other`）、門檻、選用部件的開關（`{"enabled": false}`）、model（限 manifest 列出的） | 輸出格式、檢查、解析方式；OCR 不能關閉 |

把覆蓋值設成 `null` 表示移除該項（例如移除一個圖片類型）。不合規定的設定在儲存時就會被拒絕，訊息會指出是哪一項。平台更新預設後，project 沒覆蓋的項目自動跟著新預設，覆蓋過的維持不變。要換掉整個部件或自己寫一個階段，才需要寫 plugin。

### OCR 服務

OCR 是 81.18 上的一個小型 HTTP 服務（`deploy/ocr/`，RapidOCR 3.10、PP-OCRv6 small，CPU 執行），只由平台的 gateway 呼叫，位址由 `KMP_OCR_URL` 提供。

```bash
# 部署或更新（從筆電經 mac 推到 81.18，再啟動）
COPYFILE_DISABLE=1 tar cf - -C deploy/ocr start.sh server.py | ssh mac "ssh sysadmin@192.168.81.18 'mkdir -p ~/kmp-ocr && cd ~/kmp-ocr && tar xf - && ./start.sh'"
curl http://192.168.81.18:8765/        # {"engine": "rapidocr-3.10.0"}
```

- 81.x 沒有對外網路：套件從該機的 wheel 目錄離線安裝，缺的 wheel 由 mac 下載後推過去，細節寫在 `start.sh` 開頭。
- 服務以 `nohup` 啟動，主機重開機後要再執行一次 `~/kmp-ocr/start.sh`。紀錄在 `~/kmp-ocr/server.log`，不含影像與辨識出的文字。
- 筆電可以直接連到 81.18:8765。連不到的環境改用 `ssh -L 8765:192.168.81.18:8765 mac`，並把 `KMP_OCR_URL` 設為 `http://127.0.0.1:8765`。
- 引擎名稱帶版本（`rapidocr-3.10.0`），寫在 `plugins/extract_ocr` 的 `manifest.yaml` 與 `defaults.yaml`。換引擎或升版時兩處一起改，快取會自然失效。

### Embedding 服務與混合檢索

發佈 artifact 時，平台為每個 chunk 建稠密向量；查詢時 BM25 與向量兩路各取候選，以 RRF 合併（D127）。用的 model 記在 artifact version 上，查詢時用同一個；沒有設定 `KMP_EMBED_URL` 時發佈的版本只用 BM25。

Embedding 是 81.18 上的另一個小型 HTTP 服務（`deploy/embed/`，`BAAI/bge-m3` 的 ONNX 版，1024 維，CPU 執行），只由平台的 gateway 呼叫，結果以 project 為界快取。

```bash
# 模型檔：由 mac 下載後直接推到 81.18（約 2.2 GB，可續傳）
B=https://huggingface.co/BAAI/bge-m3/resolve/main/onnx
for f in tokenizer.json model.onnx model.onnx_data; do deploy/embed/fetch.sh $B/$f /home/sysadmin/kmp-embed/bge-m3/$f; done
# 部署或更新
COPYFILE_DISABLE=1 tar cf - -C deploy/embed start.sh server.py | ssh mac "ssh sysadmin@192.168.81.18 'mkdir -p ~/kmp-embed && cd ~/kmp-embed && tar xf - && ./start.sh'"
curl http://192.168.81.18:8766/        # {"model": "bge-m3", "dim": 1024}
```

- 與 OCR 服務相同：以 `nohup` 啟動，主機重開機後要再執行 `~/kmp-embed/start.sh`；不保存、不記錄送來的文字。
- 每段文字只取前 2048 個 token 計算向量（CPU 上約 1 到 2 秒一段）。換 model 時改 `KMP_EMBED_MODEL` 與服務，並重新發佈 artifact。

## 為真實系統寫 driver

1. 在 `kmp_platform` 內寫一個類別，實作 `tests/acceptance/driver.py` 的 `Driver`（24 個方法）。回傳值的形狀寫在該檔開頭。
2. 提供一個不帶參數的 factory，以 `KMP_DRIVER=<module>:<factory>` 指定。
3. Driver 只能使用平台對外的介面與唯讀的觀測端點，不得直接寫入儲存；`deploy_agent` 與 `install_plugin` 對待測試框架自有的 agent 與 plugin（`tests/acceptance/agents`、`plugins`），須與對待其他團隊的相同。
4. 方法可隨里程碑補齊：尚未實作的方法只會讓用到它的測試失敗。

`tests/acceptance/fake.py` 是記憶體內的假系統，**只用來驗證測試框架，不是參考實作**。`test_selftest.py` 確認它通過全部九個測試，且植入第 n 種缺陷時第 n 個測試失敗。它無法真的阻擋網路連線，所以「直接連儲存、model、外部網路失敗」這一項沒有反例的檢驗。
