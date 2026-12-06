## 1. 前置與契約

- [x] 1.1 封存 `extract-components`（需求方執行 `/opsx:archive extract-components`），確認 `openspec/specs/extract-pptx` 已存在
- [x] 1.2 `spec/A1-contract-and-interfaces.md` 升為 0.7-draft：第 1 節加 `lineage.locators`；1.3 的 locator 加 `kind`、`range`、`order`；第 2 節的 type 表改為共用層清單，加階段內部 type 與 schema 驗證；3.5 加 `info`；5.1 加 `internal_types`；5.5 的 Extract 加「以讀者看到的畫面為準」與共用屬性；7.1 的 envelope 加 `retained`
- [x] 1.3 `kmp.contract`：locator、`lineage.locators`、envelope 的 `retained`；`kmp.plugin`：`Manifest.internal_types`、`Check` 的 `info` 與 `detail`；`tests/test_sdk.py` 更新
- [x] 1.4 `kmp/types.py`：十個共用 type 的 payload JSON Schema（含共用屬性 `visibility`、`retained_as`、`origin`），附一個以範例 payload 驗證的測試

## 2. 框架

- [x] 2.1 安裝時檢查 `internal_types` 為 `output_types` 的子集；其他階段的 plugin 宣告要讀階段內部 type 時拒絕；`_inputs` 不把階段內部 type 交給其他階段，附測試
- [x] 2.2 提交前以 schema 驗證 `core/node.*` 的 payload，不符者記 error 並不提交；非 `core/` 不驗證，附測試
- [x] 2.3 提交時計算 `lineage.locators`（沿 support 到來源，同容器多區域收斂），不計入 id 與指紋，附測試（含衍生 node 與下游階段）
- [x] 2.4 檢查 `origin` 與 lineage、`producer.model` 是否相符，附測試
- [x] 2.5 `info` 級別：記錄於執行紀錄，不影響處理單位的狀態與 record 的審核狀態；`show` 顯示，附測試
- [x] 2.6 `artifact.lineage_of` 改讀 `lineage.locators`；`publish` 收集 `retained_as` 寫入 envelope 的 `retained`，附測試

## 3. 陷阱樣本與合格檢查

- [x] 3.1 `samples/gen_sample03.py` 產生 `sample-03.pptx`：畫布外與部分在畫布外的元素、裁切／旋轉／翻轉的圖片、隱藏的圖形與投影片、被矩形完全與部分遮住的文字與圖片、段落內換行、兩層清單、上下標與刪除線、局部強調、合併儲存格與底色、散佈圖、母片上的機密標示與頁尾、背景圖、圖片填滿、EMF 圖片、備忘稿、替代文字、超連結、SmartArt
- [x] 3.2 `samples/sample-03.expected.json`：每個陷阱列出必須出現的文字、不得出現的文字、預期的檢查結果；更新 `samples/README.md`
- [x] 3.3 `tests/conformance/extract.py`：與格式無關的合格檢查，回傳違反清單；附測試，以刻意做壞的輸出確認每一項檢查都抓得到

## 4. pptx 解析

- [x] 4.1 `extract_pptx` 改產出共用 type：位置移到 locator（`kind: slide`、`anchor`）、加 `origin` 與 `visibility`、連接線與無文字圖形改為 `pptx/connector`、`pptx/shape` 並宣告為 `internal_types`、每張投影片一筆 `container`、輸出順序穩定
- [x] 4.2 可見性：排除畫布外與隱藏的圖形並記 `info`；部分在畫布外者裁到畫布；隱藏的投影片標為 `retained`
- [x] 4.3 圖片外觀：套用裁切、旋轉、翻轉；部分在畫布外者裁切影像
- [x] 4.4 遮蓋：依疊放順序找出不透明的矩形與圖片；完全蓋住者排除，圖片部分蓋住者塗掉，文字與表格部分蓋住或非矩形遮蓋者記 `partly_occluded`
- [x] 4.5 文字：`role` 與 `level`、段落內換行、`spans`（上下標、刪除線、與主要樣式不同的強調、超連結）
- [x] 4.6 表格改為一筆 node：儲存格含合併、表頭、底色，並產生每列帶表頭的可讀文字
- [x] 4.7 圖表：種類、標題、座標軸標題、數列資料；散佈圖與泡泡圖的 x、y 值
- [x] 4.8 範本內容：版面配置與母片上的圖形與頁尾類版位、背景圖、圖片填滿的圖形
- [x] 4.9 EMF／WMF 以 LibreOffice 轉為 PNG；備忘稿；圖片的替代文字
- [x] 4.10 SmartArt、嵌入物件、方程式、動畫、註解、群組旋轉：記 warning 並註明所在投影片
- [x] 4.11 `tests/test_plugins.py`：以上各項的單元測試

## 5. 其他 plugin

- [x] 5.1 `extract_render`：`page_image` 的位置移到 locator，加共用屬性
- [x] 5.2 `extract_blocks`：改讀 `pptx/connector`、`pptx/shape`，輸出 `core/node.structure`（`origin: program`）
- [x] 5.3 `extract_ocr`、`extract_figure_type`、`extract_figure`：payload 移除位置、加共用屬性；改由 `lineage.locators` 取得位置；沿用被描述圖片的 `visibility`
- [x] 5.4 `extract_page`：每筆關係一筆 `core/node.structure`（`origin: model`）；沒有元素對應的內容改為文字 node
- [x] 5.5 `densify_basic`：依 `lineage.locators` 分頁；讀新的 `table`、`structure`、`text`（含 `role` 與 `spans`）；`header`、`footer` 預設不併入內文；`retained` 的內容以標籤註明
- [x] 5.6 各 plugin 的單元測試更新；單元測試與假系統的完整測試（`KMP_DRIVER=tests.acceptance.fake:make`）全部通過

## 6. 驗證與文件

- [x] 6.1 以實際系統處理 `sample-03`，合格檢查的違反清單為空，預期結果全部符合
- [x] 6.2 以實際系統重跑驗收測試 1（`pytest -m m1`）至少兩次並回報命中率；門檻不調整，退步時先回報原因
- [x] 6.3 驗證「前面插入一頁，後面內容的指紋不變」：以 `sample-02` 與插入一頁的變體比對
- [x] 6.4 更新 `README.md`、`docs/architecture/`（Extract 元件圖與 4.3 節）、`design-notes.html`（D137 的狀態與開放事項）

## 7. 實測後追加（2026-12-06，需求方同意併入）

- [x] 7.1 Gateway 對暫時性的失敗重試（逾時、連不上、429、5xx，間隔 2 秒與 10 秒）；4xx 不重試。附測試
- [x] 7.2 圖片描述的設定加 `reasoning`（整體與各類型，預設關閉），與既有的 `max_tokens` 一起可由 project 調整。附測試
