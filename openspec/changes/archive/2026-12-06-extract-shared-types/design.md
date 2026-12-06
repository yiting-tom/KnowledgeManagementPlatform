## Context

`extract-components` 把 Extract 拆成七個 plugin，產出 12 個 `core/node.*` type。這些 type 是實作 pptx 時順手定的，只在兩份合成樣本上驗過。2026-12-06 以一份合成的測試簡報實跑現有的解析 plugin，確認了六個錯誤，根源是同一件事：**檔案的原生結構不等於讀者看到的畫面**。

現有實作還有一處與 A1 不符：A1 1.2 規定指紋不得包含位置資訊，但每筆 node 的 payload 都帶 `page` 與 `bbox`，所以在文件前面插入一頁，後面所有 node 的 id 與指紋都會改變，已審核的內容全部對不回。

限制：不能取得真實資料，樣本一律合成；A1 規定 id 由框架配發，plugin 在同一次執行中產出的 record 之間無法以 id 互相引用。

## Goals / Non-Goals

**Goals:**
- 定出跨格式通用的 Extract 輸出，使加入新格式時只需要寫該格式的解析 plugin。
- 落實 D128、D129：以讀者看到的畫面為準。
- 讓 id 與指紋與位置無關。
- 修正 pptx 解析已確認的錯誤。
- 提供所有格式的 Extract plugin 都要通過的合格檢查。

**Non-Goals:**
- 不實作 pdf、docx、xlsx 的解析。
- 不改 Densify 的方法（只讓 `densify_basic` 能讀新的 type）。
- 不處理 SmartArt、嵌入的活頁簿、方程式、動畫、pptx 的註解。
- 不定義超大表格的切分規則。

## Decisions

### 1. 兩層 type，由框架擋住階段內部 type（D130）

| 層 | type | 誰可以讀 |
|---|---|---|
| 共用內容 | `core/node.text`、`table`、`picture`、`chart`、`container` | 所有階段 |
| 共用解讀 | `core/node.page_image`、`ocr`、`figure_type`、`figure`、`structure` | 所有階段 |
| 格式專屬 | `pptx/connector`、`pptx/shape` | 只有 Extract |

Manifest 新增 `internal_types`（`output_types` 的子集）。框架的 `_inputs` 不把階段內部 type 交給其他階段；其他階段的 plugin 的 `input_types` 與任何已安裝 plugin 的 `internal_types` 相符時，安裝即被拒絕。

- 考慮過在 type registry 上加屬性：M1 沒有實作 registry，為此建一個太重。Manifest 是現成的宣告處。
- 考慮過只靠 namespace 慣例：A1 規定其他 namespace 屬於 plugin 開發者，下游讀第三方 type 是合法的，所以不能用「下游只能讀 `core/`」來擋。

### 2. 位置：locator 加欄位，不改成巢狀（D131、D137-1）

```jsonc
{ "page": 3,                  // 必填：容器的序號，從 1 起算。沒有容器的檔案（單張圖片、不分頁的文件）為 1
  "kind": "slide",            // 選填：page | slide | sheet | document。未填視為 page
  "region": [x0, y0, x1, y1], // 選填：版面固定的容器內，正規化到 0–1
  "range": "B2:D9",           // 選填：格狀容器內的儲存格範圍
  "order": 17,                // 選填：容器內的閱讀順序
  "anchor": "shape:17" }      // 選填：格式原生的識別，框架不解讀
```

- 考慮過 `container: {kind, index}` 的巢狀結構：意義相同，但驗收測試、envelope、`artifact` 都讀 `locator.page`，改名是純粹的破壞。
- 章節這類邏輯階層**不是**容器：pdf 的一段文字同時在第 5 頁與 2.1 節，兩者是不同的軸。章節以 `structure` 的 `section` 關係表達（標題加成員），由程式依標題層級與閱讀順序推導。

`core/node.container` 每個容器一筆：`kind`、`title`、`name`（工作表名稱、版面名稱）、`width`、`height`。元素與容器以 locator 的 `page` 對應，因為同一次執行中無法以 id 引用。

### 3. 位置不進 payload，由框架算出每筆 record 的來源位置（D135、D137-2）

Payload 移除 `page`、`bbox`、`shape_id`。位置只在指向來源版本的 `support[].locator`，`shape_id` 改放 `anchor`。

衍生的 node（OCR、圖片描述、關係）指向其他 node 而不是來源，下游目前靠 payload 的 `page` 得知位置。改為由框架在提交時計算 `lineage.locators`：沿 `support` 走到來源版本所得的 locator 聯集，同一來源同一容器有多個區域時收斂為只到容器。它是框架記錄的欄位，與 `inputs` 相同，不計入 id 與指紋。

- 考慮過讓衍生 node 的 `support` 也帶 locator：`artifact.lineage_of` 與驗收測試以「有 locator」判斷這筆 support 指向來源，會被誤判。
- 考慮過提供 helper 讓 plugin 自己沿 lineage 找：`densify_basic` 的輸入沒有圖片，圖片描述找不到上一層。由框架計算則每個階段都直接可用，`artifact.lineage_of` 也可以簡化。

改動後，同一頁上內容完全相同的兩個元素雜湊相同，依 A1 1.1 第 4 點以出現順序加序號。解析 plugin 必須以穩定的順序輸出（容器序號、再依閱讀順序）。

內容有改動時如何把新 node 對回舊 node（以 `anchor` 比對並產生更新提議），屬於 A1 3.4 的機制，本次只把 `anchor` 備妥，不實作比對。

### 4. 共用屬性：可見性與來源（D133、D136）

每筆共用 node 的 payload 帶：

- `visibility`：`visible` 或 `retained`。`retained` 時另帶 `retained_as`：`hidden_container`（隱藏的投影片、工作表）、`notes`、`comment`、`revision`、`hidden_range`（隱藏的欄列）。省略時視為 `visible`。
- `origin`：`native`（直接取自來源檔案）、`ocr`、`model`、`program`（由程式從其他 node 推導）。

框架檢查 `origin`：`native` 的 `support` 必須指向來源版本；`ocr` 與 `model` 必須有 gateway 回報的 `producer.model`。不符為 error。

看不到的內容不產出 node。解析 plugin 以 `info` 級別的檢查結果記錄，`code` 為 `excluded_off_canvas`、`excluded_occluded`、`excluded_hidden`、`excluded_cropped`，`target` 為來源版本，`detail` 為容器序號與數量。

`retained` 的標記如何到達使用者：`artifact.publish` 沿 lineage 收集 Extract node 的 `retained_as`，寫入 envelope 的 `retained`（陣列，沒有時省略）。下游 plugin 不需要自己傳遞，所以不會漏。代價是一個 chunk 只要有一部分來自備忘稿就整個被標記；Densify 改為原子事實後粒度自然變細。

### 5. 各共用 type 的意義

欄位為 `@0`（alpha），同一個 major 內可以加欄位。

| type | 意義 | payload 的重點 |
|---|---|---|
| `text` | 一段文字 | `text`、`role`、`level`、`spans` |
| `table` | 一張表 | `rows`、`cols`、`header_rows`、`cells`、`text` |
| `picture` | 一張圖，**讀者看到的樣子** | `asset`、`media_type`、`alt`、`cell`（落在表格內時） |
| `chart` | 原生圖表的資料 | `kind`、`title`、`axes`、`series`、`text` |
| `container` | 頁、投影片、工作表 | `kind`、`title`、`name` |
| `page_image` | 容器轉成的影像 | `asset`、`width`、`height` |
| `ocr` | 影像上辨識出的文字 | `target`、`lines`、`text` |
| `figure_type` | 圖片的類型 | `target`、`figure_type` |
| `figure` | 圖片的描述 | `target`、`text`、`figure_type` |
| `structure` | 元素之間的關係 | `kind`、`members`、`edges`、`note` |

- **`text.role`**（D132）：`title`、`heading`、`body`、`list_item`、`caption`、`footnote`、`header`、`footer`、`note`、`comment`。`level` 用於 `heading` 與 `list_item`。段落內的換行保留為換行字元。
- **`text.spans`**（D134）：`[{start, end, marks}]`，只列出有標記的區段。`marks`：`sup`、`sub`、`strike` 一律記；`bold`、`italic`、`underline`、`color`、`highlight` 只在與所在元素的主要樣式（字數最多的樣式）不同時記；`link` 帶網址。顏色記為 `{name, hex}`，`name` 取最接近的基本色名。
  - 考慮過在文字裡嵌入標記語法：檢索的文字會混入符號，A1 3.3 的數字比對也要先去標記。區段與純文字分開，下游需要時才套用。
- **`table`**（D137-4）：一張表一筆。`cells` 為 `[{row, col, rowspan, colspan, text, header, fill, spans}]`，只列出每個合併區的起點格。`text` 為整張表的可讀文字（每列帶表頭），供檢索與 A1 3.3 的比對。
  - 現行每列一筆是為了讓 node 可以單獨閱讀，但合併儲存格與多層表頭無法表達，也正是已確認的錯誤之一。引用的精度由列退到表，本次接受：測試只驗到頁。
  - 超大表格（例如十萬列的工作表）要切成多筆、每筆重複表頭，規則留到 xlsx 的變更。
- **`structure`**（D133、D137-3）：合併 `block` 與 `layout`。`kind`：`flow`（有方向的連接）、`group`、`contain`、`cell`（表格與格內圖片）、`caption_of`、`emphasis`、`order`、`section`。來源以 `origin` 區分（程式或 model）。
  - 不叫 `relation`：`core/relation` 是 Cluster 的輸出，指知識之間的關係，兩者不同層。
- **`picture`**：`asset` 是套用裁切、旋轉、翻轉、遮蓋之後的影像。原始檔不另存（D128：被裁掉的區域不進系統）。

### 6. 框架驗證共用 type 的 payload（D137-6）

共用 type 的 JSON Schema 放在 `kmp-sdk`（`kmp/types.py`）。框架在提交前驗證 `core/node.*` 的 payload，不符者該筆為 error。非 `core/` 的 type 不驗證。A1 第 2 節原本就規定框架做 schema 驗證，M1 沒有實作。

### 7. `info` 級別（D137-5）

A1 3.5 只有 `error` 與 `warning`，而 `warning` 會使 record 進入待審。被排除的內容是照規則處理的正常結果，不需要審核，但必須有紀錄。新增 `info`：只記錄，不改變 record 與處理單位的狀態。

### 8. pptx：什麼算看不到

| 情況 | 判定 | 處理 |
|---|---|---|
| 元素完全在畫布外 | 範圍框與畫布不相交 | 不產出，`excluded_off_canvas` |
| 元素部分在畫布外 | 相交但超出 | 範圍框裁到畫布；圖片的影像同樣裁切 |
| 圖片有裁切、旋轉、翻轉 | `srcRect`、`rot`、`flipH/V` | 影像依序套用後才存 |
| 圖形或投影片標為隱藏 | `hidden="1"`；`show="0"` | 圖形不產出，`excluded_hidden`；投影片的內容標為 `retained` |
| 被上層的不透明圖形完全蓋住 | 上層為實心填滿且無透明度的矩形或圖片，範圍框完全包住 | 不產出，`excluded_occluded` |
| 圖片被部分蓋住 | 同上，部分相交 | 影像上被蓋住的區域以遮蓋者的顏色塗掉 |
| 文字、表格被部分蓋住 | 同上 | 保留，warning `partly_occluded` 送審 |

遮蓋只認矩形與圖片：橢圓、箭頭等形狀以範圍框判斷會過度遮蓋，寧可少判。非矩形的不透明圖形蓋到其他元素時記 warning `partly_occluded`。這是已知的上限，之後可改為依實際輪廓判斷。

群組圖形的旋轉本次不換算（少見），遇到時記 warning `group_rotated`。

### 9. pptx：看得到但目前沒讀的

- **母片與版面配置**：非版位的圖形、頁尾、日期、頁碼版位。文字的 `role` 為 `header` 或 `footer`。每張投影片各產出一份，位置指向該投影片，因為讀者是在每一頁上看到它。
- **背景圖、以圖片填滿的圖形**：產出 `picture`。
- **EMF／WMF**：以 LibreOffice 轉成 PNG 後產出 `picture`。轉檔失敗才記 `unsupported_image`。
- **備忘稿**：`role: note`，`retained_as: notes`。
- **替代文字**放 `picture.alt`；**清單層級**放 `text.level`；**超連結**放 `spans` 的 `link`。
- **圖表**：補上散佈圖與泡泡圖的 x、y 值、座標軸標題、數值格式。

### 10. 暫緩項目的立場（D137-7）

只表態，不實作，供之後的變更沿用：

- **嵌入物件**（投影片裡的活頁簿、文件裡的簡報）：是同一份來源的一部分，不另成來源；內容以共用 type 產出，locator 的 `anchor` 指到嵌入物件。
- **公式**：同時保留算式與顯示值，`text` 用顯示值（讀者看到的是它）。
- **跨頁的表格**：Extract 不接回，各頁各一筆；接回是 `structure` 的事。
- **跨文件的連結與參照**：記在 `spans` 的 `link`，不解析對象。

### 11. 合格檢查

`tests/conformance/extract.py` 提供一個函式，輸入一個 project 的 Extract 輸出，回傳違反清單。與格式無關的檢查：

- 每筆共用 node 通過 schema；`lineage.locators` 不為空；payload 沒有位置欄位。
- `origin` 與 lineage、`producer` 相符；`visibility` 的值合法。
- `text` 不為空；同一容器內沒有內容與位置都相同的重複 node。
- `table` 的儲存格不重疊、不超出列欄數。
- `picture` 的影像可解碼，長寬比與 locator 的範圍框相符（容許誤差），用來抓出未套用裁切的情況。
- `structure` 的成員都存在；`ocr`、`figure`、`figure_type` 的 `target` 存在。
- 每個容器有一筆 `container`；Extract 以外的階段沒有收到階段內部 type。

另以陷阱樣本 `samples/sample-03.pptx`（由 `samples/gen_sample03.py` 產生）搭配 `sample-03.expected.json` 驗證 pptx 的具體行為：每個陷阱列出「必須出現」與「不得出現」的文字，以及預期的檢查結果。新格式的 plugin 要附自己的陷阱樣本。

### 12. 實作時的修正（D138）

實作時發現兩件原設計沒有處理的事：

- **整頁解讀要讀「關係」又要輸出「關係」**。D133 把程式劃出的與 model 判定的關係合併成同一個 type，於是整頁解讀的輸入與輸出都是 `core/node.structure`，被 D118 的「plugin 的 `input_types` 不得涵蓋自己的 `output_types`」擋下。框架原本就不把 plugin 自己的輸出交回給它，那條限制防的事不會發生，所以放寬為只禁止不同 plugin 之間的循環。
  - 考慮過讓整頁解讀不讀程式劃出的關係：提示詞少了「已知的區塊」，model 會重複回報已知的群組。
  - 考慮過讓兩種來源用不同的 type：違反 D133。
- **頁面上沒有元素對應的內容**原訂以文字 node 回報。但圖片描述要讀文字作為上下文、整頁解讀又要讀圖片描述，會形成跨 plugin 的循環。改為以頁面影像為對象的 `core/node.figure`（`figure_type: page`）：它本來就是 model 對一張影像的描述，語意上也比「文字」準確。

另外三項實作上的取捨：

- **容器的寬高**寫在 `core/node.container`，合格檢查用它把 locator 的範圍框換算成長寬比。
- **表格被圖片蓋住**只在蓋到有文字的儲存格時才記 `partly_occluded`：圖片疊在空的儲存格上是常見的排法。
- **EMF／WMF 先認檔頭再轉檔**：LibreOffice 會把認不得的內容當成文字檔，轉出一張印著亂碼的圖。

## Risks / Trade-offs

- [改動面大：八個 Extract plugin、Densify、artifact、A1 同時改] → 依 tasks 的順序分段，每段結束時單元測試與假系統的測試都要通過；最後以實際系統重跑驗收測試 1。
- [共用 type 只以 pptx 驗證，套到其他格式時可能要改] → type 維持 `@0`（alpha），同一個 major 內只加欄位；設計時已逐一對照 pdf、docx、xlsx 的結構，但沒有實作佐證。
- [遮蓋判定保守，仍可能漏掉以非矩形圖形遮蔽的內容] → 記 warning 送審；合格檢查與陷阱樣本涵蓋矩形與圖片兩種。
- [母片內容每頁各一份，node 數量增加，頁首頁尾可能干擾檢索] → 帶 `role`，`densify_basic` 預設不把 `header`、`footer` 併入內文，但保留在 lineage 可查。
- [測試 1 可能因輸出改變而退步，目前餘裕只有一題] → 門檻不調整；退步時先分析原因再決定，不以放寬條件處理。
- [表格的引用精度由列退到表] → 接受；原子事實會以儲存格為依據重新取得精度。
- [已存在的 project 的 record 與新 type 不相容] → 開發階段沒有需要保留的資料，重跑即可；不寫 migration。

## Migration Plan

1. 封存 `extract-components`。
2. A1 升版，SDK 與框架先行（此時舊 plugin 仍可執行，因為 schema 驗證只在新 type 上生效）。
3. 逐一改 plugin，每改一個跑一次單元測試。
4. 既有的開發用 project 不遷移，重新建立。

## Open Questions

- 轉檔主機缺字型時，LibreOffice 轉出的頁面影像與 PowerPoint 裡看到的不同，頁面 OCR 與整頁解讀看的是這個版本。是否要在轉檔時檢查字型替換並記 warning，待確認主機上可安裝哪些字型。
- 註解與追蹤修訂歸為「作者保留」。它們常是他人的審閱意見或已刪除的舊文字，實際遇到 docx 時再確認是否改為排除。
- Project 能否以設定排除 `retained` 的內容（D129 暫緩）。
