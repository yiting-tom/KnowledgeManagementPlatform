# extract-pptx Specification

## Purpose
TBD - created by archiving change extract-components. Update Purpose after archive.
## Requirements
### Requirement: 解析產出帶位置的元素
`core.extract.pptx` SHALL 從 pptx 的原生結構產出共用的文字、表格、原生圖表、圖片、容器 node，以及階段內部的 `pptx/connector` 與 `pptx/shape`。每個 node 的 `support` SHALL 指向來源版本，locator 含投影片序號、範圍框與圖形編號（`anchor`）；payload MUST NOT 含這些位置資訊。圖片落在表格的儲存格內（疊放或作為儲存格背景）時，其 payload SHALL 帶所在列與欄的表頭。輸出的順序 SHALL 穩定：先依投影片，再依元素的位置。

#### Scenario: 元素帶位置
- **WHEN** 解析樣本簡報
- **THEN** 每個文字、表格、圖表、圖片 node 的 locator 都有投影片序號與範圍框，payload 沒有

#### Scenario: 連接線
- **WHEN** 一頁上有以箭頭連接線相連的圖形
- **THEN** 產出 `pptx/connector`，記錄起點與終點的圖形與方向

#### Scenario: 讀不了的圖片格式
- **WHEN** 圖片為 emf 或 wmf 且轉檔失敗
- **THEN** 仍產出圖片 node，並記錄 warning `unsupported_image`

### Requirement: 頁面影像
`core.extract.render` SHALL 為每一頁產出一張影像，存為 asset，並以 node 記錄頁碼與影像的參照。

#### Scenario: 每頁一張
- **WHEN** 處理 10 頁的樣本簡報
- **THEN** 產出 10 筆頁面影像 node

### Requirement: 版面區塊由程式劃分
`core.extract.blocks` SHALL 不呼叫 model，依原生結構把元素劃為 `core/node.structure`：連接線相連的圖形（`flow`）、表格與其格內圖片（`cell`）、群組圖形（`group`）、範圍包住其他元素的圖形（`contain`）。每筆的 `support` SHALL 指向成員元素，`origin` 為 `program`；`flow` SHALL 記錄成員之間的方向。

#### Scenario: 流程區塊
- **WHEN** 四個方框依序以箭頭相連
- **THEN** 產出一筆 `kind` 為 `flow` 的 `core/node.structure`，成員為這四個元素，含三條有方向的邊

### Requirement: OCR 先於視覺 model 且各自保存
`core.extract.ocr` SHALL 對每張圖片與每頁影像產出一筆 OCR node，內容為文字行、各行的 bbox 與信心值，`support` 指向該圖片或頁面影像。原生文字 MUST NOT 經過 OCR。OCR node 與圖片描述 node SHALL 是不同的 record，任一方 MUST NOT 取代另一方。信心值低於設定門檻的文字行 SHALL 記錄 warning `ocr_low_confidence`。

#### Scenario: 兩筆並存
- **WHEN** 一張含文字的圖片處理完成
- **THEN** 存在一筆 OCR node 與一筆描述 node，兩者的 `support` 都含該圖片

### Requirement: 圖片先分類再描述
`core.extract.figure_type` SHALL 依設定的類型清單為每張圖片判定一個類型。`core.extract.figure` SHALL 使用該類型的提示詞，輸入含圖片、該圖片的 OCR 文字、頁標題、鄰近文字與所在表格的表頭。類型設定為不描述者（例如 logo）SHALL 不產出描述。無影像或面積低於設定門檻的圖片 SHALL 略過並記錄原因。

#### Scenario: 類型決定提示詞
- **WHEN** 一張圖片被判定為 `chart`
- **THEN** 描述使用設定中 `chart` 的提示詞

#### Scenario: 視覺 model 回答看不到圖片
- **WHEN** 描述含設定的重試關鍵字
- **THEN** plugin 不讀快取重問，達到重試上限仍如此則該圖片記錄 error，不產出描述

### Requirement: 描述須涵蓋 OCR 的內容
`core.extract.figure` SHALL 檢查 OCR 文字中的數字與關鍵詞是否出現在描述中。有缺漏時 SHALL 附上缺漏清單重試一次；仍缺漏 SHALL 記錄 warning `ocr_not_covered`，target 為該圖片。

#### Scenario: 描述漏掉 OCR 讀到的數字
- **WHEN** OCR 讀到 `92.5%` 而兩次描述都沒有這個數字
- **THEN** 描述仍被保存，並有一筆 `ocr_not_covered` 的 warning

### Requirement: 整頁解讀只輸出關係
`core.extract.page` SHALL 以整頁影像與該頁已有的元素（含 OCR 與圖片描述）為輸入，為每一筆關係產出一筆 `core/node.structure`，`origin` 為 `model`，`kind` 為 `caption_of`、`group`、`emphasis` 或 `order`。關係的成員 MUST 是該頁已存在的元素。引用不存在的元素時 SHALL 重試一次，仍有則丟棄該筆關係並記錄 warning。頁面上沒有元素對應的內容 SHALL 產出為以頁面影像為對象的 `core/node.figure`（`figure_type` 為 `page`，`origin` 為 `model`）。

#### Scenario: 引用都存在
- **WHEN** 一頁的整頁解讀完成
- **THEN** 其每筆關係的成員都在該頁的元素中，且 `support` 含這些元素與頁面影像

#### Scenario: 沒有元素對應的內容
- **WHEN** 視覺 model 回報頁面上有一段不屬於任何元素的內容
- **THEN** 產出一筆 `core/node.figure`，`target` 為該頁的頁面影像

### Requirement: 新的 Extract 維持驗收結果
以新的 Extract 部件執行驗收測試 1 時，結構條件 SHALL 成立，計分題命中率 SHALL 不低於門檻。門檻 MUST NOT 因本次變更調整。

#### Scenario: 測試 1
- **WHEN** 以實際的 gateway 與 OCR 服務執行 `pytest -m m1`
- **THEN** 測試通過

### Requirement: 排除畫布外與隱藏的元素
`core.extract.pptx` SHALL 不產出完全在畫布外的元素與標為隱藏的圖形，並各以 `info` 記錄 `excluded_off_canvas`、`excluded_hidden`。部分在畫布外的元素 SHALL 把範圍框裁到畫布；若為圖片，影像 SHALL 同樣裁切。

#### Scenario: 畫布外的文字方塊
- **WHEN** 一個文字方塊整個在投影片範圍之外
- **THEN** 輸出中沒有它的文字，檢查結果有一筆 `excluded_off_canvas`

#### Scenario: 隱藏的圖形
- **WHEN** 一個圖形在選取窗格中被設為隱藏
- **THEN** 輸出中沒有它的文字，檢查結果有一筆 `excluded_hidden`

### Requirement: 圖片取讀者看到的樣子
圖片 node 的影像 SHALL 是套用裁切、旋轉、翻轉之後的結果。未套用的原始影像 MUST NOT 被保存或送往 OCR 與視覺 model。

#### Scenario: 裁切
- **WHEN** 一張 400×200 的圖片左半被裁掉
- **THEN** 保存的影像寬度約為 200，不含被裁掉的區域

#### Scenario: 旋轉
- **WHEN** 一張圖片旋轉 90 度
- **THEN** 保存的影像已旋轉，長寬比與它在頁面上的範圍框相符

### Requirement: 被遮住的內容
元素被疊在上層、實心填滿且不透明的矩形或圖片完全蓋住時，`core.extract.pptx` SHALL 不產出該元素，並以 `info` 記錄 `excluded_occluded`。圖片被部分蓋住時，影像上被蓋住的區域 SHALL 被塗掉。文字或表格被部分蓋住、或遮蓋者不是矩形時，SHALL 保留該元素並記錄 warning `partly_occluded`。

#### Scenario: 以白色方塊遮住圖片的一部分
- **WHEN** 一個不透明的白色矩形蓋住圖片的右半
- **THEN** 保存的影像右半是白色，OCR 讀不到原本在那裡的文字

#### Scenario: 完全蓋住的文字
- **WHEN** 一個文字方塊被上層的圖片完全蓋住
- **THEN** 輸出中沒有它的文字，檢查結果有一筆 `excluded_occluded`

### Requirement: 隱藏的投影片與備忘稿
隱藏的投影片 SHALL 照常擷取，其容器與所有 node 的 `visibility` 為 `retained`。每張投影片的備忘稿 SHALL 產出為文字 node，`role` 為 `note`，`visibility` 為 `retained`。

#### Scenario: 隱藏的投影片
- **WHEN** 簡報的第 2 張投影片被設為隱藏
- **THEN** 該頁的內容都被擷取，且都標為 `retained`

#### Scenario: 備忘稿
- **WHEN** 第 5 張投影片有備忘稿
- **THEN** 產出一筆或多筆 `role` 為 `note` 的文字 node，位置指向第 5 張投影片

### Requirement: 母片、背景與圖片填滿
`core.extract.pptx` SHALL 擷取每張投影片上讀者看得到的範本內容：版面配置與母片上的圖形、頁尾、日期與頁碼版位、背景圖、以圖片填滿的圖形。範本上的文字 `role` SHALL 為 `header` 或 `footer`。EMF 與 WMF 圖片 SHALL 轉成可讀的格式後產出。

範本內容 SHALL 帶 `template`：母片上的圖形與背景為 `master`，版面配置上的為 `layout`，投影片上的頁尾、日期、頁碼版位為 `placeholder`；投影片自己的背景圖不帶。同一份簡報中 type 與 payload 相同的範本內容 SHALL 只產出一筆，`support` 依頁序列出看得到它的每張投影片的 locator。被完全蓋住、投影片隱藏了背景圖形、或被投影片自己的背景取代的頁 MUST NOT 列入。範本上的圖片 SHALL 存範本上的樣子（套用裁切、旋轉、翻轉），不塗各頁疊在上面的內容。

#### Scenario: 母片上的機密標示
- **WHEN** 母片的角落有「機密」字樣
- **THEN** 只有一筆含「機密」的文字 node，`role` 為 `header` 或 `footer`，`template` 為 `master`，support 指向每張看得到它的投影片

#### Scenario: 同一張標誌只描述一次
- **WHEN** 母片上的標誌出現在第 1 到 4 頁，第 5 頁被投影片上的白色矩形完全蓋住
- **THEN** 只有一筆標誌的圖片 node，support 為第 1 到 4 頁，第 5 頁記 `excluded_occluded`

#### Scenario: 背景圖
- **WHEN** 母片有背景圖，第 4 頁有自己的背景圖，各頁疊著不同的內容
- **THEN** 母片的背景圖一筆，`template` 為 `master`，support 不含第 4 頁；第 4 頁的背景另一筆，沒有 `template`

#### Scenario: 頁尾版位
- **WHEN** 第 1、2、4、5 頁的頁尾版位填了同一段文字
- **THEN** 一筆 `role` 為 `footer`、`template` 為 `placeholder` 的文字 node，support 為這四頁

#### Scenario: 以圖片填滿的圖形
- **WHEN** 一個圓角矩形以一張圖片填滿
- **THEN** 產出一筆圖片 node

#### Scenario: EMF 圖片
- **WHEN** 一張從試算表貼上的 EMF 圖片
- **THEN** 產出可解碼的圖片 node，後續的 OCR 與描述照常進行

### Requirement: 文字的角色、層級與格式
`core.extract.pptx` SHALL 依版位與段落屬性設定文字的 `role` 與 `level`，保留段落內的換行，並依共用規格保留上下標、刪除線、與主要樣式不同的強調、超連結。圖片的替代文字 SHALL 放在圖片 node 的 `alt`。

#### Scenario: 清單層級
- **WHEN** 一個文字方塊有兩層項目符號
- **THEN** 第二層的段落 `role` 為 `list_item`，`level` 比第一層大

#### Scenario: 刪除線
- **WHEN** 一段文字中的 `45 sccm` 加了刪除線
- **THEN** 該 node 有一個刪除線的區段標記涵蓋 `45 sccm`

### Requirement: 表格與圖表的完整資料
表格 SHALL 產出為一筆含儲存格的 `core/node.table`，正確處理合併儲存格與儲存格底色。原生圖表 SHALL 帶圖表種類、標題、座標軸標題與各數列的資料；散佈圖與泡泡圖 SHALL 帶 x 與 y 的數值。

#### Scenario: 合併儲存格
- **WHEN** 表頭的第一格橫跨兩欄
- **THEN** 可讀文字中第二列的兩個值都帶這個表頭

#### Scenario: 散佈圖
- **WHEN** 一個散佈圖的數列有兩個點 (1, 2)、(3, 4)
- **THEN** 圖表 node 的資料含這四個數值

### Requirement: 讀不到的內容一律留下紀錄
SmartArt、嵌入的物件、方程式、動畫、註解在本版不擷取。遇到時 `core.extract.pptx` SHALL 記錄 warning，說明種類與所在投影片；MUST NOT 無聲略過。

#### Scenario: SmartArt
- **WHEN** 第 6 張投影片含 SmartArt
- **THEN** 檢查結果有一筆 warning 指出第 6 張投影片有未擷取的 SmartArt

### Requirement: 解讀疊在其他元素上的標記
Extract SHALL 找出疊在或指向其他元素的標記（打勾、打叉、圈選、框、底線、箭頭、色塊），並產出 `core/node.structure`（`kind` 為 `mark`），記錄標記的種類與它標記的確切內容。被標記的文字 SHALL 是對象原生文字的一段。

#### Scenario: 圈起文字的一部分
- **WHEN** 一個橢圓圖形疊在一段文字的某個數值上
- **THEN** 產出一筆 `mark`，種類為 `circle`，`target_text` 是該數值

#### Scenario: 箭頭指向表格的一格
- **WHEN** 一個箭頭的端點落在表格的某個儲存格
- **THEN** 產出一筆 `mark`，種類為 `arrow`，並指出該儲存格的列與欄

### Requirement: 方格勾選
文字或儲存格裡有方格選項，且有標記疊在上面時，Extract SHALL 在 `mark` 中列出已勾選與未勾選的選項。方格為文字符號或另外畫的圖形時 SHALL 都適用。

#### Scenario: 文字裡的方格
- **WHEN** 文字為「□ 合格 □ 不合格」，一個勾疊在第一個方格上
- **THEN** `checked` 為「合格」，`unchecked` 為「不合格」

#### Scenario: 小貼圖的勾
- **WHEN** 打勾是一張小圖片
- **THEN** 結果與圖形的勾相同

### Requirement: 標記不得無聲消失
程式找到候選、但解讀沒有通過核對時，Extract SHALL 留下 warning 並註明所在頁面。

#### Scenario: model 回覆的文字不在原文裡
- **WHEN** model 兩次回覆的 `target_text` 都不是對象原生文字的一段
- **THEN** 不產出 `mark`，檢查結果有一筆 warning `mark_unresolved`

### Requirement: 嵌入的活頁簿
嵌入的 xlsx 活頁簿 SHALL 由程式讀出，產出 `core/node.table`，`origin` 為 `native`。

#### Scenario: 嵌入的 Excel 表格
- **WHEN** 投影片嵌入一份 xlsx
- **THEN** 產出一筆表格，儲存格的值與活頁簿顯示的範圍相同，不再有 `unsupported_embedded`

### Requirement: 貼圖的表格
被分類為表格的圖片 SHALL 另外產出一筆 `core/node.table`，`origin` 為 `ocr`，support 指向該圖片。表格的結構與文字 SHALL 由表格辨識引擎與 OCR 取得，MUST NOT 由生成式 model 轉寫。OCR 讀到的文字未出現在表格中時 SHALL 留下 warning。

#### Scenario: 表格的截圖
- **WHEN** 投影片上貼了一張表格的截圖
- **THEN** 產出一筆表格，列數與欄數與截圖相符，`origin` 為 `ocr`

#### Scenario: 不經視覺 model
- **WHEN** 處理一張表格的截圖
- **THEN** 產出表格的過程沒有任何生成式 model 的呼叫紀錄

### Requirement: 儲存格底色取自頁面影像
表格儲存格的底色 SHALL 反映頁面影像上實際顯示的顏色，包含表格樣式帶來的底色。重複出現的裝飾性配色（表頭、隔列變色）SHALL NOT 逐格輸出。

#### Scenario: 套用樣式的表格中有一格標紅
- **WHEN** 表格套用隔列變色的樣式，其中一格另外填成紅色
- **THEN** 只有那一格帶有底色，名稱為紅

### Requirement: 整頁解讀只在需要時呼叫 model
`core.extract.page` SHALL 在呼叫視覺 model 之前，只依該頁已擷取的元素與其位置、頁面影像的 OCR、頁面影像判斷是否需要整頁解讀；判斷 MUST NOT 呼叫任何 model。下列任一成立即 SHALL 解讀：頁面上有圖片或圖表；有沒有文字的圖形（整頁大小的背景除外）；有沒有接上兩個圖形的箭頭；有兩個有內容的元素左右並排；OCR 在頁面影像上讀到不屬於任何元素的文字；元素範圍以外的非背景區域超過門檻。都不成立的頁 SHALL 跳過。門檻 SHALL 可由設定調整。

#### Scenario: 純文字與原生表格
- **WHEN** 一頁只有標題、由上而下排列的文字與一張原生表格，OCR 讀到的字都在元素範圍內
- **THEN** 不呼叫視覺 model，該頁沒有整頁解讀的輸出

#### Scenario: 表格旁的說明文字
- **WHEN** 一頁的原生表格右側並排著一段說明文字
- **THEN** 該頁照常解讀

#### Scenario: 沒有成為元素的內容
- **WHEN** OCR 在頁面影像上讀到一行不在任何元素範圍內的文字
- **THEN** 該頁照常解讀

### Requirement: 跳過的頁留下紀錄
被跳過的頁 SHALL 留一筆 `info` 檢查 `page_not_read`，target 為該頁的頁面影像，detail 寫明頁碼與原因；頁面影像 SHALL 列在 `dropped`，原因寫明未解讀。

#### Scenario: 跳過一頁
- **WHEN** 一份文件有一頁被判斷為不需要解讀
- **THEN** 執行紀錄中有一筆 `page_not_read`，指向該頁的頁面影像

### Requirement: 可設定為一律解讀
設定 `always` 為 true 時，`core.extract.page` SHALL 每一頁都呼叫視覺 model，行為與輸出等同改動前。預設為 false。沒有被跳過的頁，提示詞 SHALL 與一律解讀時相同。

#### Scenario: 一律解讀
- **WHEN** project 把 `core.extract.page` 的 `always` 設為 true
- **THEN** 每一頁都呼叫一次視覺 model，沒有 `page_not_read`

#### Scenario: 沒跳過的頁輸出不變
- **WHEN** 同一份文件先以一律解讀、再以預設設定執行
- **THEN** 第二次沒跳過的頁，整頁解讀的輸出與第一次相同，model 的回覆取自快取

### Requirement: 描述裡的數值須有圖上的依據
`core.extract.figure` SHALL 從描述中取出數值與代碼（以字母開頭、含數字的英數串），經 NFKC、去千分位後與該圖片的 OCR 文字比對；周圍文字 MUST NOT 算作依據。數值 SHALL 整個對上，不得只是較長數值的一部分。前面標有「≈」或「約」的估計值 SHALL 不核對；提示詞 SHALL 由程式附加要求 model 對估讀與計數的數值加上「≈」。找不到依據時 SHALL 附上清單重問一次；仍不符 SHALL 保留描述，記 warning `figure_number_unsupported`（detail 列出數值），並在 payload 的 `unsupported` 列出這些數值。描述的文字 MUST NOT 被程式刪改。

#### Scenario: 編造的批號
- **WHEN** OCR 讀到 `LT-24107`，兩次描述都寫了 `LT-99999`
- **THEN** 描述被保存，`unsupported` 為 `["LT-99999"]`，並有一筆 `figure_number_unsupported` 的 warning

#### Scenario: 抄錯一位數
- **WHEN** OCR 讀到 `112.5`，描述寫 `12.5`
- **THEN** `12.5` 被列為沒有依據

#### Scenario: 估讀的數值
- **WHEN** 圖表沒有資料標籤，描述寫「最高 ≈45%」
- **THEN** 不重問，也沒有 warning

#### Scenario: 全形數字
- **WHEN** OCR 讀到 `92.5%`，描述寫 `９２．５％`
- **THEN** 視為有依據

#### Scenario: 重問後補上標示
- **WHEN** 第一次描述寫了圖上沒有的 `3 個`，重問後改成 `≈3 個`
- **THEN** 採用重問後的描述，沒有 warning，payload 沒有 `unsupported`

#### Scenario: 日期漏寫一段
- **WHEN** OCR 讀到 `2026/10/09`，描述寫 `2026/09`
- **THEN** `2026/09` 被列為沒有依據

