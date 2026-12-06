## Why

Extract 現有的 12 個 node type 全是照 pptx 長出來的：位置只有頁碼與範圍框，連接線與圖形編號是簡報才有的概念，文字沒有角色，格式全部丟掉。加入其他格式時下游會跟著改。同時，實測確認 pptx 解析把檔案的原生結構當成讀者看到的畫面：畫布外的元素、圖片被裁掉的區域、隱藏的內容都進了知識庫，母片上的標示反而沒讀到。下一個變更（Densify 改為原子事實）以 Extract 的輸出為輸入，必須先把這一層定住（D128–D137）。

## What Changes

- **Type 分兩層**（D130）：共用層 `core/node.*` 是所有階段都能讀的；格式專屬的 type 移到格式自己的 namespace，在 manifest 宣告為階段內部 type，框架不交給其他階段。`core/node.connector`、`core/node.shape` 改為 `pptx/connector`、`pptx/shape`。**BREAKING**
- **共用屬性**：每筆共用 node 帶可見性（D136）與來源（D133）。共用 type 的 payload 由框架依 JSON Schema 驗證。
- **以讀者看到的畫面為準**（D128、D129）：看不到的內容不產出 node，只記檢查結果；作者保留的內容（隱藏投影片、備忘稿）擷取並標記，標記帶到 envelope；看得到的內容（母片、背景、圖片填滿）不得遺漏。
- **位置**（D131、D135）：locator 增加容器種類、儲存格範圍、閱讀順序；新增 `core/node.container`。payload 不再放頁碼與範圍框，框架在提交時為每筆 record 算出對應的來源位置（`lineage.locators`）。**BREAKING**（A1 第 1 節、1.3）
- **文字帶角色與格式**（D132、D134）：標題與層級、清單層級、圖說、頁首頁尾、備忘稿；上下標、刪除線、與主要樣式不同的強調、儲存格底色。
- **關係合併**（D133）：`core/node.block` 與 `core/node.layout` 合併為 `core/node.structure`。**BREAKING**
- **表格**：一張表一筆 node，內含儲存格（合併、表頭、底色），取代每列一筆。**BREAKING**
- **檢查結果新增 `info` 級別**：記錄而不送審，用於被排除的內容。（A1 3.5）
- **pptx 解析修正**：實測確認的六個錯誤（畫布外的元素、圖片未套用裁切與旋轉、段落內換行被吃掉、隱藏的圖形與投影片無標記、散佈圖數值遺失、合併儲存格表頭錯位），並補上母片與版面配置、背景圖、圖片填滿、EMF／WMF、備忘稿、替代文字、清單層級、超連結。
- **合格檢查**：一組所有格式的 Extract plugin 都要通過的檢查，以及一份專門放陷阱的合成樣本。

不在本次範圍：pdf、docx、xlsx 的解析 plugin（共用 type 本次只以 pptx 驗證）；Densify 改為原子事實；SmartArt、嵌入的活頁簿、方程式、動畫、pptx 的註解（只記檢查結果）；超大表格的切分；嵌入物件與跨文件連結（只表態，見 design.md）。

**前置**：先封存 `extract-components`，本變更對 `extract-pptx` 的修改才有基準。

## Capabilities

### New Capabilities
- `extract-shared-types`：Extract 輸出的兩層 type、各共用 type 的意義、共用屬性、位置與身分規則、框架的檢查。
- `extract-visibility`：以讀者看到的畫面為準的規則，三種可見性各自的處理，以及標記如何帶到下游。
- `extract-conformance`：所有格式的 Extract plugin 都要通過的合格檢查與陷阱樣本。

### Modified Capabilities
- `sdk-interfaces`：manifest 新增 `internal_types`；`Check` 新增 `info` 級別；locator 與 record 的 `lineage` 新增欄位；提供共用 type 的 schema。
- `stage-components`：plugin 的輸入與輸出可以是同一個 type（讀不到自己的輸出），只禁止不同 plugin 之間的循環。（實作時追加，見 design 第 12 節）
- `extract-pptx`：解析、版面區塊、整頁解讀的輸出改用共用 type；新增可見性、圖片外觀、母片內容、文字角色與格式、表格、圖表的要求。（此 capability 由 `extract-components` 建立，須先封存）

## Impact

- 契約：`spec/A1-contract-and-interfaces.md` 第 1 節（`lineage.locators`）、1.3（locator）、第 2 節（type 表、階段內部 type、schema 驗證）、3.5（`info`）、5.1（`internal_types`）、5.5（Extract 的補充）、7.1（envelope 的 `retained`）。
- SDK：`kmp.contract`、`kmp.plugin`，新增共用 type 的 schema。
- 框架：`pipeline`（階段內部 type、schema 驗證、`lineage.locators`、來源屬性檢查）、`artifact`（改讀 `lineage.locators`、envelope 的 `retained`）。
- Plugin：`extract_*` 八個全部要改 payload；`densify_basic` 改讀新的 type 與位置。已存在的 project 須重跑 Extract 以後的階段。
- 測試與樣本：新增 `samples/sample-03`（陷阱樣本）與合格檢查；驗收測試 1 的門檻不變，結果不得退步。
- 依賴：圖片裁切與旋轉用已安裝的 Pillow；EMF／WMF 轉檔用已隨 `extract_render` 使用的 LibreOffice。沒有新增依賴。
