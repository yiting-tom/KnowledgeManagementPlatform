## MODIFIED Requirements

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

### Requirement: 版面區塊由程式劃分
`core.extract.blocks` SHALL 不呼叫 model，依原生結構把元素劃為 `core/node.structure`：連接線相連的圖形（`flow`）、表格與其格內圖片（`cell`）、群組圖形（`group`）、範圍包住其他元素的圖形（`contain`）。每筆的 `support` SHALL 指向成員元素，`origin` 為 `program`；`flow` SHALL 記錄成員之間的方向。

#### Scenario: 流程區塊
- **WHEN** 四個方框依序以箭頭相連
- **THEN** 產出一筆 `kind` 為 `flow` 的 `core/node.structure`，成員為這四個元素，含三條有方向的邊

### Requirement: 整頁解讀只輸出關係
`core.extract.page` SHALL 以整頁影像與該頁已有的元素（含 OCR 與圖片描述）為輸入，為每一筆關係產出一筆 `core/node.structure`，`origin` 為 `model`，`kind` 為 `caption_of`、`group`、`emphasis` 或 `order`。關係的成員 MUST 是該頁已存在的元素。引用不存在的元素時 SHALL 重試一次，仍有則丟棄該筆關係並記錄 warning。頁面上沒有元素對應的內容 SHALL 產出為以頁面影像為對象的 `core/node.figure`（`figure_type` 為 `page`，`origin` 為 `model`）。

#### Scenario: 引用都存在
- **WHEN** 一頁的整頁解讀完成
- **THEN** 其每筆關係的成員都在該頁的元素中，且 `support` 含這些元素與頁面影像

#### Scenario: 沒有元素對應的內容
- **WHEN** 視覺 model 回報頁面上有一段不屬於任何元素的內容
- **THEN** 產出一筆 `core/node.figure`，`target` 為該頁的頁面影像

## ADDED Requirements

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

#### Scenario: 母片上的機密標示
- **WHEN** 母片的角落有「機密」字樣
- **THEN** 每張套用該母片的投影片都有一筆含「機密」的文字 node，`role` 為 `header` 或 `footer`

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
