## Context

M1 的框架以 `(stage, unit)` 為執行與提交的單位，每個階段只取第一個 plugin。每筆 record 已有 producer、輸入指紋與 lineage。原型 KE（`../KE/`）有可運作的 pptx 處理：`blocks.py`（連接線、儲存格圖片）、`vlm.py` 與 `image_prompts.yaml`（圖片先分類再描述）。決策依據為 D117–D125。

限制：model 一律在內部主機執行；gateway 的金鑰只能用 `aird-35b` 與 `aird-35b-200k`；不得使用真實資料。

## Goals / Non-Goals

**Goals:**
- 階段內的部件可各自升級、各自略過、各自檢視。
- pptx 的 Extract 產出元素（帶 bbox）、OCR、圖片描述、版面區塊、整頁關係。
- Project 只改設定即可客製提示詞、類型清單、門檻與選用部件。
- 改一類提示詞時，只有受影響的呼叫真的送到 model。

**Non-Goals:**
- Densify 的原子事實、Cluster、Synthesize。
- PDF、xlsx、docx 的解析。
- 審核介面與送審佇列的畫面；本次只產生 checks。
- 強制的評估流程（D124 只做試跑）。
- 行程層級的隔離；plugin 仍在同一行程內執行。

## Decisions

### 1. 串接以 type 推導，不另寫流程定義
同一階段的 plugin 之間，若甲的 `output_types` 與乙的 `input_types` 相符，則乙排在甲之後。框架在安裝 plugin 時做拓撲排序，有循環就拒絕安裝。Plugin 的輸入是「上游階段的現行輸出」加「同階段排在前面的 plugin 的現行輸出」中符合 `input_types` 的 record。

替代方案：在 profile 裡寫明步驟順序。不採用，因為順序已隱含在 type 裡，寫兩次會不一致。

後果：`input_types` 不能再用會涵蓋自己產出的萬用字元。`densify_basic` 的 `core/node.*@0` 仍可用，因為它在下一個階段。

### 2. 執行紀錄的鍵改為 `(plugin, unit)`
`runs` 加上 `plugin` 欄。`pending` 逐 plugin 判斷輸入指紋。提交仍是原子的，範圍是一個 plugin 在一個單位的輸出。一個 plugin 失敗時，同階段依賴它的 plugin 不執行，其餘照常。

下游階段的輸入取「上游階段所有 plugin 的現行輸出」。上游階段尚有待處理或失敗的 plugin 時，下游該單位不執行，避免讀到不完整的結果；選用部件失敗不擋下游。

### 3. 七個 plugin 與它們的 type

| Plugin | 讀 | 寫 | 用到 |
|---|---|---|---|
| `core.extract.pptx` | `core/source` | `core/node.text`、`.table`、`.chart`、`.picture`、`.connector`、`.shape` | python-pptx |
| `core.extract.render` | `core/source` | `core/node.page_image` | LibreOffice、pypdfium2 |
| `core.extract.blocks` | text、table、chart、picture、connector | `core/node.block` | 無 |
| `core.extract.ocr` | picture、page_image | `core/node.ocr` | `ctx.ocr` |
| `core.extract.figure_type` | picture | `core/node.figure_type` | 視覺 model |
| `core.extract.figure` | picture、ocr、figure_type、text | `core/node.figure` | 視覺 model |
| `core.extract.page` | page_image 與以上所有 node | `core/node.layout` | 視覺 model |

`blocks` 必須是獨立的 plugin，因為 plugin 交回的 `Draft` 沒有 id，同一個 plugin 內無法讓一筆輸出引用另一筆；拆成下游 plugin 後，元素已有 id，區塊以 `support` 指向成員。

解析輸出的每個元素在 payload 帶 `page`、`bbox`、`shape_id`、`group`（所屬群組圖形），圖片另帶 `cell`（所在表格的列與欄表頭）。`blocks` 據此劃出四種區塊：`flow`（連接線）、`table`（表格與格內圖片）、`group`（群組圖形）、`contain`（一個圖形的範圍包住其他元素）。

**涵蓋率檢查放在 `figure` 內**，不獨立成 plugin。它需要在不通過時附上缺漏清單重試一次，這只有產生描述的 plugin 做得到。仍不通過記 warning `ocr_not_covered`。OCR 信心值低於門檻由 `ocr` 記 warning `ocr_low_confidence`。

**不使用 Docling**。KE 以 DoclingDocument 為核心，但在平台上元素就是 record，Docling 只會是 plugin 內部的中間格式；對 pptx 而言 python-pptx 已能取得 bbox、群組、連接線、表格，KE 的 `blocks.py` 本身也是直接用它。Docling 會帶入 torch。之後做 PDF 時，由 PDF 的解析 plugin 自行採用。

### 4. 整頁解讀如何引用元素
提示詞列出該頁每個元素的短代號（`e1`、`e2`…）、類型、位置與文字（圖片附上 OCR 與描述），連同整頁影像交給視覺 model，以 JSON Schema 限定輸出為關係清單：`caption_of`、`group`、`emphasis`、`order`，成員只能是代號。Plugin 把代號換回 id；出現不存在的代號就重試一次，仍有則丟棄該筆關係並記 warning。每頁一筆 `core/node.layout`，`support` 指向被引用的元素與頁面影像。

沒有元素對應的內容，以 `unmatched` 欄位回報描述，存入 payload 並標 `origin: page`。

### 5. OCR 視為一種 model，經 gateway
`ctx.ocr.read(engine, image, media_type) -> [{text, bbox, confidence}]`。`engine` 必須列在 manifest 的 `models` 中，否則拒絕。Gateway 把請求轉給 `KMP_OCR_URL`，並記入 `gateway_log`，與 `model.call` 同一套計量與稽核。

替代方案：把 OCR 做成另一類「capability」並另設宣告欄位。不採用，因為核准清單、計量、稽核、快取都與 model 相同，沒有理由維護兩套。

OCR 服務：內部主機上一個小型 HTTP 服務，引擎先用 RapidOCR（CPU 執行，不佔 GPU；KE 在內部主機的環境已裝過）。引擎名稱帶版本，寫在 profile，之後可換。部署在哪一台於實作時依三台的 CPU 與記憶體負載決定，動手前回報。

### 6. 快取放在 gateway，以 project 為界
每個資料管理 project 的 schema 新增 `call_cache(key, response, at)`。`key = sha256(model ‖ canonical(messages 或影像雜湊) ‖ canonical(options))`。命中時不對外呼叫，但仍記入 `gateway_log` 並標示 `cached`。

強制重跑有兩個入口：
- Plugin 端：`ctx.model.call(..., cache=False)` 不讀快取、但寫回結果。用於「同樣的輸入再問一次」的重試（例如視覺 model 回答看不到圖片），否則重試只會拿到同一個壞答案。
- 操作端：`refresh(project, plugin, unit)` 讓該 plugin 在該單位的這一次執行不讀快取。

`ponytail:` 操作端的最小範圍是一份文件的一個 plugin，不到單張圖片；需要更細時，在 `gateway_log` 記下 key 後再做按 record 失效。

### 7. Profile
- 每個 plugin 套件附 `defaults.yaml`，即預設設定；`config_schema` 驗證它與覆蓋後的結果。
- `control.profiles(project, version, overrides, base, by, at)`：`overrides` 以 plugin 名稱為鍵，只存 project 改過的項目；`base` 記下每個被覆蓋的項目當時預設值的雜湊。
- 生效的設定 = 預設值與覆蓋逐鍵合併。合併結果的雜湊計入輸入指紋與 record 的 `producer.cfg`。
- 提示詞是樣板。Plugin 在 `defaults.yaml` 旁宣告每個樣板可用的變數；儲存 profile 時驗證，用到未宣告的變數即拒絕。
- 選用部件：manifest 的 `optional: true` 才能在 profile 以 `enabled: false` 關閉。本次只有 `figure_type`＋`figure` 與 `page` 是選用。
- `profile_status(project)` 列出 `base` 與現行預設不同的覆蓋項目，即 D123 的提醒。`ponytail:` 只提供查詢，不主動發通知；有通知管道後再接。
- `trial(project, overrides, documents)`：以候選設定執行受影響的 plugin 但不提交，回傳每個 plugin 新增、消失、改變的 record 數與 id；內容由檢視指令讀取。試跑的 model 呼叫照常進快取，所以確認後正式執行不會重複花費。

### 8. 頁面轉圖與 A1 的「不得存取檔案系統」
轉圖需要執行 LibreOffice 並寫暫存檔。A1 第 5.2 節澄清為：plugin 可使用隔離環境內的暫存空間，以及隨 plugin 套件交付的執行檔；不得讀寫暫存空間以外的檔案、不得連網。執行結束後暫存空間即清除。這與 D115 的「每步一個 pod」一致：LibreOffice 與字型屬於該 plugin 的映像。

## Risks / Trade-offs

- **呼叫次數增加**：每張圖片 OCR 一次、視覺 model 兩次，每頁再一次。單一 L40S 會排隊 → 快取使重跑不重複花費；`figure` 與 `page` 可在 profile 關閉；實作後回報 10 頁樣本的實測時間。
- **LibreOffice 轉圖與 PowerPoint 的版面有差異，缺字型時更明顯** → 整頁解讀只輸出關係、不輸出文字，失真的影響限於關係判斷；樣本以目視確認一次。
- **OCR 也會錯** → OCR 與描述並存，不一致記 warning，不自動擇一。
- **RapidOCR 對小字與中英混排的品質未知** → 引擎可換；先以樣本中的圖片記錄結果，包含 M1 讀錯的 `LCL`。
- **筆電到 `<OCR_HOST>` 的 OCR 服務連線途徑未確認** → 實作第一步先確認；不通時經 `ssh <JUMP_HOST>` 轉送連接埠。
- **測試 1 的命中率目前剛好在門檻** → 新的 Extract 產出更多 node，`densify_basic` 仍以頁合併，檢索結果可能變動。實作後以相同題目實測並回報，不調門檻。
- **`(plugin, unit)` 的執行紀錄是資料表變更** → 開發環境直接重建；沒有需要保留的資料。

## 實測結果（2026-12-06，樣本 sample-02，10 頁、19 張圖片）

- Pipeline 全部成功，約 235 秒：OCR 29 次（56 秒）、視覺 model 59 次（分類 19、描述 30、整頁 10）。warning：`ocr_low_confidence` 11、`ocr_not_covered` 9。
- 獨立升級：只改 `chart` 的提示詞，試跑送出 8 次 model 呼叫（4 張 chart 各 2 次）；正式套用時 40 次呼叫中 37 次命中快取，實際送出 3 次（含 chart 的三頁重做整頁解讀）。
- **測試 1**：只用 BM25 時，三次以全新 project 執行為 14、16、15／20（門檻 16），未穩定通過。需求方決定追加 embedding 混合檢索（D127）後，兩次全新 project 都是 17/20，通過；圖片承載題每次都是 10/10。門檻沒有調整。以下是只用 BM25 時的失分分析。
  - 沒中的題目有兩類。一類是檢索沒有把正確頁排進前五（每次 3 題左右，與 M1 相同，屬於 BM25 的限制）。另一類是新出現的：答案同時出現在另一頁的圖片裡（例如第 4 頁工程圖上的 compression 9%／12%、第 2 頁郵件截圖裡的機台與批號），圖片的內容現在讀得更完整，agent 引用了那一頁，回答正確但不是題目登記的頁。
  - 把 Densify 併入的內容減回 M1 的範圍（不含 OCR、區塊、整頁關係），前五名的召回是 15／20，沒有比較好。所以不是併入內容太多造成的。
- **OCR 讀錯會帶偏視覺 model**：第 1 頁 SPC 圖上被虛線穿過的標籤，RapidOCR 讀成 `-LGL45-`（信心值 0.92）與 `-UCt-85`（0.94），都高於 0.8 的門檻。描述把 `LCL` 寫成了 `LGL`，也就是跟著 OCR 錯。M1 沒有 OCR 時是視覺 model 自己讀錯；現在兩者一致地錯，涵蓋率檢查因此不會報警。
- 整頁解讀原本會把圖片裡的文字與標點不同的原生文字列為「沒有元素對應」。已改為依位置判斷（文字行落在元素範圍內就屬於該元素）。
- 新增 `core/node.shape`：沒有文字的圖形。樣本第 5 頁的三個紅框因此被整頁解讀正確標為 emphasis。

- 混合檢索之後仍沒中的 3 題：一題是答案也在另一頁的圖片裡（agent 引用了那一頁），兩題是 agent 讀到正確頁卻引用了別頁或回答查無資料。這些要靠 Densify 改成原子事實（更小的單位、更準的引用）來處理。

## Open Questions

- OCR 引擎是否換成較大的模型，或在提示詞中降低 OCR 的權重；需要更多樣本才能判斷。

- 送審佇列如何呈現 warning，屬審核介面，本次不處理。
- 整頁解讀是否在影像上標出元素代號以提高引用的準確度，待樣本實測後決定。
- 預設更新的主動通知管道。
