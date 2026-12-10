# A1 審閱紀錄：0.3-draft 到 0.10-draft

> **歷史紀錄**（2026-12-10 封存）：原為 `spec/A1-contract-and-interfaces.md` 第 10 節 10.2–10.10，逐字搬出。這些修正都已寫進 A1 的條文。現行的契約以 A1 為準，已決定的事項見 A1 10.1。

## 10.2 複審的修正（0.3-draft）

0.2 版經複審後發現下列問題，已在本版修正。前五項會影響實作，請團隊再確認一次。

| # | 問題 | 修正 | 節 |
|---|---|---|---|
| 1 | 指紋把來源檔案也算進去。檔案改一個字，整份文件所有節點的指紋都變，審核紀錄全部對不回，違反「指紋不含位置」的本意 | 指向來源版本的 support 不計入指紋 | 1.2 |
| 2 | 交代不變量套在 Cluster 上不成立：多數單元沒有任何關係，全都得列入捨棄清單 | Cluster 例外 | 3.2 |
| 3 | 內容不變量套在 Extract 上無法檢查：輸入是二進位檔，沒有文字可比對 | Extract 例外，改由 conformance test 抽樣 | 3.3 |
| 4 | Composer 需要讀整個 snapshot，但 `project` 這個處理單位原本只開放給 Cluster；沒有關係的單元在 Synthesize 也沒有歸屬的群組 | `project` 開放給 Compose；未成群的單元自成一群 | 5.4 |
| 5 | 人透過 agent 提問時，請求裡只有 agent 的身分，沒有那個人。Audit 查不到是誰問的，也無法確認那個人有權看到回答 | 新增 `on_behalf_of`，該人須為同一調取 project 的成員 [D103] | 7.2 |
| 6 | 「不洩漏存在性」與 catalog 矛盾：catalog 本來就公開列出 artifact，卻要求回應與「不存在」無法區分，呼叫者無從知道該去申請 | 依是否上 catalog 區分 [D104] | 7.3 |
| 7 | Connector 要連到來源系統取檔，但 plugin 不得存取網路 | 保留 `ctx.source` handle；skeleton 不提供 | 5.2 |
| 8 | 「payload 永不改變」與「安全性撤回時清除 payload」互相矛盾 | 明列為唯一例外 | 1.5 |
| 9 | Record 沒有時間欄位 | 新增 `version.at` | 1.5 |
| 10 | 「一次執行」沒有定義，taint 的範圍不明 | 定義為一次 `handle` 呼叫 | 8.3（已移除，依 D173） |
| 11 | Python 函式無法在同一個行程內被強制隔離 | 註明隔離邊界在行程，函式簽名是 SDK 層。**已取代（依 D176，2026-12-09）**：沒有隔離行程，內建 plugin 在平台行程內執行 | 5.2 |

## 10.3 資料流圖檢查後的修正（0.4-draft）

畫出資料流圖（`docs/architecture/`）並逐條檢查後發現下列問題，需求方已於 2026-12-06 決定採用所列的修正。

| # | 問題 | 修正 | 節 |
|---|---|---|---|
| 1 | Team 的程式碼與 `ctx` 在同一個行程，可直接取用憑證繞過 template 的檢查 | 檢查與憑證移到 agent 邊界代理 [D105] | 8.2、8.3（已移除，依 D173） |
| 2 | 「儲存不混放」沒有說明適用範圍；agent memory 必然含有多個資料管理 project 的內容 | 資料端以資料管理 project、消費端以調取 project 分隔 [D106] | 1.4 |
| 3 | Gateway 的內容紀錄若為單一儲存，會混放不同 project 的內容 | 依呼叫方的 project 分開存放 [D107] | 5.2 |
| 4 | Grant 撤銷後，agent memory 中的內容仍可取回 | 讀取記憶時核對來源仍可取用；撤回與撤銷同一機制 [D108] | 8.2（已移除，依 D173；義務見 8.4） |
| 5 | `trace` 追回上游時會讀到未發佈的內容；`Lineage` 沒有定義形狀 | Lineage 隨 artifact version 發佈，`trace` 只讀已發佈的部分 [D109] | 6、7.3 |

仍待決定：鎖定舊版時 `state` 是否算在「結果不變」之內；~~`Request` 與 agent 輸出回傳的形狀~~（不在本平台範圍，依 D173）。

## 10.4 實作測試框架後的修正（0.5-draft）

實作驗收測試框架時發現下列七處沒有定義。需求方已於 2026-12-06 決定採用測試框架的暫定做法 [D111]。

| # | 問題 | 修正 | 節 |
|---|---|---|---|
| 1 | Plugin 與 agent 套件的進入點沒有定義 | 目錄含 `manifest.yaml`，`__init__.py` 匯出 `run` / `handle` | 5.1、8.1（`handle` 已移除，依 D173） |
| 2 | `AgentContext` 的 handle 是同步還是非同步沒有定義 | 全部為 `async` | 8.2（已移除，依 D173） |
| 3 | 越界被拒時 team 的程式碼看到什麼沒有定義 | 丟出 `kmp.agent.BoundaryError` | 8.2（已移除，依 D173） |
| 4 | Reviewed view 的審核狀態放在 record 的哪裡沒有定義 | 最上層的 `review` 鍵，不計入指紋 | 4 |
| 5 | Chunk set 的查詢條件與 artifact 名稱沒有定義 | `{text, top_k}` 與 `<資料管理 project>/chunks` | 6、7.3 |
| 6 | 已讀集合為空時輸出的 classification 沒有定義 | 最低等級 | 8.3（已移除，依 D173；義務見 8.4） |
| 7 | 測試 1 的「命中」沒有定義 | 標準答案的頁在引用的頁之中，且引用不超過三頁 | 11 |

## 10.5 Extract 拆成部件後的修正（0.6-draft）

把 Extract 拆成可各自升級的部件時（變更 `extract-components`），介面有下列變動。需求方已於 2026-12-06 決定 [D117–D125]。

| # | 變動 | 節 | 相容性 |
|---|---|---|---|
| 1 | 同階段的 plugin 以 type 串接；循環與自我涵蓋在安裝時拒絕 [D118] | 5.1 | **不相容**：`input_types` 不能再用會涵蓋自己產出的萬用字元 |
| 2 | 執行、略過、提交的單位由（階段, 處理單位）改為（plugin, 處理單位）；上游階段未完成時下游不執行 [D118] | 5.4 | **不相容**：執行紀錄的鍵改變 |
| 3 | 新增 handle `ctx.ocr.read`；OCR 引擎與 model 用同一份核准清單，一律經 gateway [D117] | 5.2 | **不相容**：5.2 的 handle 清單增加一項 |
| 4 | `ctx.model.call` 增加 `cache` 選項；gateway 以 project 為界快取呼叫結果 [D125] | 5.2 | 相容 |
| 5 | Plugin 可使用隔離環境內的暫存空間與隨套件交付的執行檔。**已取代（依 D176，2026-12-09）**：沒有隔離環境，改為「可使用暫存空間與隨套件交付的執行檔」 | 5.2 | 澄清 |
| 6 | manifest 增加 `optional`、`prompt_variables`；套件可附 `defaults.yaml`；`cfg` 為預設加上 project 的覆蓋 [D122, D123] | 5.1、5.2 | 相容 |
| 7 | `producer.cfg`：生效設定的雜湊；輸入指紋含 `cfg` 的雜湊 [D122] | 1.5、5.4 | 相容 |
| 8 | Extract 的「補強不取代」；衍生節點的 `support` 指向節點而非來源 [D117] | 5.5 | 澄清 |

Profile 的儲存、版本、退回與試跑 [D122–D124] 屬於平台的管理介面，不是 plugin 介面，不在本文範圍。

## 10.6 整理 Extract 跨格式共用 type 後的修正（0.7-draft）

為了讓加入新格式時只需要寫該格式的解析 plugin（變更 `extract-shared-types`），並落實「以讀者看到的畫面為準」。需求方已於 2026-12-06 決定 [D128–D136]；D137、D138 為設計者的決定。

| # | 變動 | 節 | 相容性 |
|---|---|---|---|
| 1 | Extract 的輸出分為共用 type 與階段內部 type；manifest 增加 `internal_types` [D130] | 2、5.1 | **不相容**：`core/node.connector`、`shape`、`block`、`layout` 移除或改名 |
| 2 | 位置只在 locator，payload 不得含位置；框架記錄 `lineage.locators` [D135] | 1、1.2、1.3、5.3 | **不相容**：payload 的 `page`、`bbox` 移除；record 增加一個框架欄位 |
| 3 | locator 增加 `kind`、`range`、`order` [D131] | 1.3 | 相容 |
| 4 | 共用 type 的 payload schema 隨 SDK 提供，框架在提交前驗證；每筆帶 `origin`，框架核對 [D133] | 2、5.5 | **不相容**：不符 schema 的 `core/node.*` 不再被提交 |
| 5 | 表格由每列一筆改為一張表一筆，含儲存格、合併、底色 [D137] | 2 | **不相容** |
| 6 | 檢查結果增加 `info` 級別與 `detail` [D137] | 3.5、5.3 | 相容 |
| 7 | Extract 以讀者看到的畫面為準；作者保留的內容擷取並標為 `retained`，標記經 envelope 帶到取用端 [D128, D129, D136] | 5.5、7.1 | 相容：envelope 增加選填欄位 |
| 8 | Plugin 的輸入與輸出可以是同一個 type（讀不到自己的輸出），只禁止不同 plugin 之間的循環 [D138] | 5.1 | 放寬 10.5 第 1 項 |

## 10.7 標記與表格（0.7-draft）

變更 `extract-marks-and-tables` [D140，設計者的決定]。全部相容：只增加選填欄位與列舉值。

| # | 變動 | 節 |
|---|---|---|
| 1 | `core/node.structure` 的 `kind` 增加 `mark`，並增加 `mark`、`target_text`、`cell`、`checked`、`unchecked` | 2 |
| 2 | `core/node.table` 的儲存格增加 `formula`；`fill` 的意義明訂為讀者看到的底色，只記與表格配色不同的格 | 2 |
| 3 | locator 增加 `grid`（表格的格線位置）與 `line`（線條的起點與終點）| 1.3 |

---

## 10.8 原子事實（0.8-draft）

- 新增 `core/unit.fact@0`（第 2 節）[D139]。`core/unit.page@0` 保留，兩者並存。
- `support` 新增選填的 `within`（1.3）：下游的 record 可以把位置縮小到上游 record 的一部分。原本位置只能和上游 record 一樣大，表格的一列無法表示。
- Chunk 的 payload 新增 `unit`（`fact` 或 `page`），標明它來自哪一種單元。

## 10.9 貼圖表格的辨識（0.9-draft）

變更 `recognize-table-images` [D143，設計者的決定]。

| # | 變動 | 節 | 相容性 |
|---|---|---|---|
| 1 | 新增 `ctx.ocr.table`，與 `ctx.ocr.read` 同一套核准清單、紀錄與快取 | 5.2 | 相容：`ocr` handle 增加一個方法 |
| 2 | 貼圖的表格由表格辨識引擎還原，`origin` 由 `model` 改為 `ocr` | 2 | 相容：只改來源說明 |

## 10.10 Extract 的七項改進（0.10-draft）

變更 `mark-template-content`、`verify-figure-numbers`、`run-units-in-parallel`、`extract-pdf-docling` [D150、D151、D153、D154，設計者的決定；D153 的分派方式由需求方於 2026-12-08 同意]。

| # | 變動 | 節 | 相容性 |
|---|---|---|---|
| 1 | 共用欄位新增選填的 `template`；範本內容一份文件一筆，support 列出每個容器 | 2 | 相容：選填欄位；讀 `lineage.locators` 的下游不受影響，只看第一個 locator 的要改 |
| 2 | `core/node.figure` 新增選填的 `unsupported` 與檢查代碼 `figure_number_unsupported` | 2 | 相容：選填欄位 |
| 3 | 新增 `ctx.map` | 5.2 | 相容：context 增加一個 handle |
| 4 | manifest 新增選填的 `formats` | 5.1 | 相容：沒寫就不過濾 |
| 5 | 新增 `ctx.ocr.document` | 5.2 | 相容：`ocr` handle 增加一個方法 |
