## 1. 契約

- [x] 1.1 `spec/A1-contract-and-interfaces.md` 升為 0.6-draft：5.1 加 `optional` 與同階段串接、禁止循環；5.2 加 `ctx.ocr.read`、`model.call` 的 `cache`、暫存空間的澄清；5.4 改為每 plugin 每單位；5.5 補 Extract 的「補強不取代」；修訂紀錄列出 D117–D125
- [x] 1.2 `kmp.plugin`：`OcrHandle`、`Manifest.optional`；`tests/test_dependency_rules.py` 仍通過

## 2. 框架：同階段串接

- [x] 2.1 安裝 plugin 時依 type 做同階段拓撲排序；循環或自我涵蓋即拒絕，附測試
- [x] 2.2 `storage.runs` 加 `plugin` 欄；`commit`、`last_run`、`records` 依 plugin 區分
- [x] 2.3 `_inputs`：上游階段的輸出加同階段在前的 plugin 的輸出
- [x] 2.4 `pending` 與 `run_unit` 改為（plugin, unit）；上游階段有待處理或失敗的非選用 plugin 時下游不執行，附測試
- [x] 2.5 `show` 加 `--plugin` 篩選，並顯示各 plugin 的狀態與 checks
- [x] 2.6 `driver.run_pipeline` 依新的待處理清單執行

## 3. Gateway：OCR 與快取

- [x] 3.1 `storage`：每個 project 的 `call_cache` 表
- [x] 3.2 `gateway.call` 加快取與 `cache=False`；`gateway_log` 標示命中，附測試（同 project 命中、跨 project 不共用）
- [x] 3.3 `gateway.ocr`：轉送 `KMP_OCR_URL`、檢查 `models` 宣告、共用快取，附測試
- [x] 3.4 `refresh(project, plugin, unit)`：下一次執行不讀快取

## 4. OCR 服務

- [x] 4.1 查看 `<HOST_C>`、`<OCR_HOST>`、`<MODEL_HOST>` 的 CPU 與記憶體負載，選定一台並回報後再部署
- [x] 4.2 `deploy/ocr/`：RapidOCR 的 HTTP 服務與啟動腳本；模型檔由 `<JUMP_HOST>` 下載後推到 `<OCR_HOST>`
- [x] 4.3 確認平台到 OCR 服務的連線途徑；不通時經 `ssh <JUMP_HOST>` 轉送，寫入 README
- [x] 4.4 以樣本中的圖片驗證一次，記錄 M1 讀錯的 `LCL` 的 OCR 結果

## 5. Profile

- [x] 5.1 Plugin 的 `defaults.yaml` 載入與 `config_schema` 驗證；提示詞樣板的變數驗證
- [x] 5.2 `control.profiles`：儲存覆蓋、版本、`base` 雜湊、稽核；退回
- [x] 5.3 生效設定的合併與雜湊，計入輸入指紋與 `producer`
- [x] 5.4 `optional` 與 `enabled: false`；關閉非選用部件即拒絕
- [x] 5.5 `profile_status`：列出基於舊預設的覆蓋
- [x] 5.6 `trial`：不提交地執行並回傳差異摘要
- [x] 5.7 測試：只覆蓋一項、移除 `other` 被拒、未知變數被拒、退回、預設更新後的狀態、試跑不改變現行輸出

## 6. Extract 部件

- [x] 6.1 `plugins/extract_pptx`：改寫為只做解析，輸出帶 `page`、`bbox`、`shape_id`、`group`、`cell` 的 node 與連接線（移植 KE `blocks.py` 的儲存格圖片與連接線邏輯）
- [x] 6.2 `plugins/extract_render`：LibreOffice 轉 PDF、pypdfium2 轉影像
- [x] 6.3 `plugins/extract_blocks`：flow、table、group、contain 四種版面區塊
- [x] 6.4 `plugins/extract_ocr`：圖片與頁面影像，低信心值的 warning
- [x] 6.5 `plugins/extract_figure_type`：類型清單與分類提示詞（移植 KE `image_prompts.yaml`）
- [x] 6.6 `plugins/extract_figure`：依類型的提示詞、上下文、看不到圖片的重試、涵蓋率檢查
- [x] 6.7 `plugins/extract_page`：元素代號、關係的 JSON Schema、引用檢查與重試
- [x] 6.8 `plugins/densify_basic`：`input_types` 列出要合併進頁的 type；區塊與關係轉成可讀文字
- [x] 6.9 各部件以假的 `ctx` 做單元測試，不呼叫實際的 model 與 OCR

## 7. 驗證

- [x] 7.1 假系統：`KMP_HIT_RATE=0.2 KMP_DRIVER=tests.acceptance.fake:make uv run pytest` 全部通過
- [x] 7.2 實際系統：`pytest -m m1` 通過；回報命中率、圖片承載題、10 頁樣本的執行時間與 model、OCR 呼叫次數（只用 BM25 時三次為 14、16、15／20，未過；加上混合檢索後兩次都是 17/20，通過。圖片承載題每次 10/10。見 design.md「實測結果」）
- [x] 7.3 驗證獨立升級：只改 `chart` 的提示詞後重跑，回報實際送出的 model 呼叫次數
- [x] 7.4 以 `show` 逐一檢視七個 plugin 的產出，目視確認頁面影像與整頁關係

## 8. 文件

- [x] 8.1 `README.md`：部件清單、profile 與試跑的用法、OCR 服務的啟動與連線
- [x] 8.2 `design-notes.html`：3.3 節改為現況；未決事項與下一步更新

## 9. 混合檢索（D127：為了讓 7.2 過關而追加）

- [x] 9.1 `deploy/embed/`：bge-m3（ONNX）的 HTTP 服務、啟動腳本、由 `<JUMP_HOST>` 下載模型檔的腳本；部署在 `<OCR_HOST>:8766`
- [x] 9.2 `gateway.embed`：轉送 `KMP_EMBED_URL`、核對 model 名稱、以 project 為界快取
- [x] 9.3 `artifact.publish` 建稠密向量索引並把 model 記在 artifact version；`access.query` 以 RRF 合併 BM25 與向量；未設定時只用 BM25，附測試
- [x] 9.4 以混合檢索重跑 7.2 並回報：兩次全新 project 都是 17/20，通過
