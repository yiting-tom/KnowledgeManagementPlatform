## ADDED Requirements

### Requirement: 一張影像一頁
Extract SHALL 提供一個確定性的 plugin `core.extract.image`，manifest 宣告 `formats: ["png", "jpg", "jpeg", "webp", "tif", "tiff", "svg"]`。每張影像 SHALL 是一頁，多頁 TIFF 的每個 frame SHALL 是一頁。每頁 SHALL 輸出一筆 `core/node.container`、一筆 `core/node.page_image` 與至少一筆 `core/node.picture`。picture SHALL 帶 `standalone: true`。它 MUST NOT 呼叫 model。

#### Scenario: 現有的圖片 plugin 直接接手
- **WHEN** 上傳一張螢幕擷圖，並裝了 OCR、圖片分類、圖片描述、貼圖表格四個 plugin
- **THEN** OCR 的文字與圖片描述進入這一頁的頁單元

#### Scenario: 多頁 TIFF
- **WHEN** 上傳一份三頁的 TIFF
- **THEN** 產出頁碼 1 到 3 的三組 container、page_image、picture

### Requirement: 影像的頁標示
locator 的 `page` SHALL 是 frame 的序號，`kind` SHALL 是 `page`。`label` SHALL 在單張影像寫「影像」，在多頁 TIFF 寫「第 N 個 frame」。同一頁的每筆 node SHALL 帶相同的 `label`。長擷圖的片 SHALL 在 `anchor` 寫「tile:第幾片/共幾片 y:起-迄」（橫的長圖寫 x），單位是像素。

#### Scenario: 多頁 TIFF 的出處
- **WHEN** 一份三頁的 TIFF 的第 2 頁被引用
- **THEN** 出處寫「第 2 個 frame」

### Requirement: 影像正規化
asset SHALL 是 8-bit RGB 的 PNG。存檔 MUST NOT 帶 EXIF、XMP、PNG 的文字 chunk。EXIF 方向 SHALL 被套用，多頁 TIFF 每頁各自套用。有 ICC 時 SHALL 轉成 sRGB。16-bit、12-bit、浮點影像 SHALL 依實際的最小與最大值線性拉伸並留 `image_rescaled`。透明影像 SHALL 依不透明像素的亮度選黑底或白底並留 `image_flattened`。動畫 WebP 與 APNG SHALL 只取第一格並留 `animation_first_frame`。

#### Scenario: 含 GPS 的照片
- **WHEN** 一張 WebP 的 XMP 含 GPS 位置
- **THEN** asset 沒有 `eXIf`、`tEXt`、`iTXt`、`zTXt`，任何 node 的 payload 都沒有 GPS 位置

#### Scenario: 白字的透明 PNG
- **WHEN** 一張透明背景的 PNG 只有白色的字
- **THEN** asset 的字疊在黑底上，看得見

#### Scenario: 16-bit 灰階
- **WHEN** 一張 16-bit 灰階 TIFF 的值在 0 到 4095 之間
- **THEN** asset 不是全白也不是全黑，有 `image_rescaled`

### Requirement: 尺寸與長擷圖
像素數 SHALL 在開檔之後、解碼之前比對。超過 `max_pixels` 時 SHALL 以 `image_too_large` 拒收。長寬比超過 `tile_aspect` 時 SHALL 切成重疊的片，每片一筆 picture，整張一筆 page_image，並留 `image_tiled`。其他超過 `max_side` 的影像 SHALL 等比例縮小並留 `image_downscaled`。任一邊小於 `min_side` 時 SHALL 不輸出 picture 並留 `image_too_small`。TIFF 頁數超過 `max_pages` 時預設 SHALL 以 `too_many_pages` 拒收。

#### Scenario: 解壓縮炸彈
- **WHEN** 影像的宣告尺寸超過 `max_pixels`
- **THEN** 處理單位為 failed，訊息含 `image_too_large`，影像沒有被解碼

#### Scenario: 長擷圖
- **WHEN** 上傳一張 1080×20000 的擷圖
- **THEN** 產出數筆重疊的 picture，每片的寬度是 1080，有 `image_tiled`

### Requirement: 單獨上傳的影像不重複讀
`core.extract.image` 的 page_image SHALL 帶 `standalone: true`。`core.extract.ocr` MUST NOT 把 `standalone` 的 page_image 送 OCR。`core.extract.page` SHALL 跳過 `standalone` 的頁並留 info `page_not_read`，`always: true` 時也一樣。pptx 與 pdf 的 page_image SHALL 照常處理。片因 `max_side` 被縮小時 SHALL 留 info `image_tiles_downscaled`。

#### Scenario: 長擷圖的整張影像
- **WHEN** 一張長擷圖切成數片
- **THEN** 只有各片送 OCR，整張的 page_image 沒有送出，也沒有整頁解讀

### Requirement: 長擷圖的 OCR 在 Densify 只讀一次
`kmp.reading` SHALL 把長擷圖每一行 OCR 文字只歸給一片。每一行都有位置時 SHALL 依行的中心與相鄰兩片重疊區的中線分配。有一行沒有位置時 SHALL 比對相鄰兩片的文字，去掉前一片結尾與後一片開頭的重疊。OCR 的紀錄 MUST NOT 被刪減。

#### Scenario: 每 40 px 一行的長擷圖
- **WHEN** 一張 1080×20000 的擷圖每 40 px 有一行編號，OCR 依位置回傳文字，被切線切到的行只讀出一部分
- **THEN** Densify 讀到的文字中每個編號恰好出現一次，順序正確

### Requirement: SVG 當成不可信的輸入
SVG SHALL 以 `kmp.safety` 的 pyexpat 防護解析。外部 entity、外部 DTD、參數 entity、unparsed entity SHALL 以 `xml_dtd` 拒收。內部 entity SHALL 只在值是純文字、不含 `&`、不超過 1,024 字時接受。轉圖前 SHALL 移除 script、`foreignObject`、`on*` 屬性、`xi:include`、不是 `#` 或 PNG、JPEG、WebP 的 `data:` 參照、CSS 的 `@import` 與外部 `url()`，並重新寫出不含 DOCTYPE 的 SVG。`<use>` 展開後的元素數超過 `svg_max_elements` 時 SHALL 不轉圖並留 `svg_render_failed`。plugin MUST NOT 連線。轉圖失敗時 SHALL 仍輸出文字。

#### Scenario: Illustrator 式的 SVG
- **WHEN** SVG 有 DOCTYPE 與短的純文字內部 entity
- **THEN** 它被解析並轉成影像

#### Scenario: 含 script 與外部圖片的 SVG
- **WHEN** SVG 含 `<script>` 與指向網址的 `<image href>`
- **THEN** 轉出的影像不含它們，沒有任何連線，有 `svg_script_removed` 與 `svg_external_removed`

#### Scenario: UTF-16 的 billion laughs
- **WHEN** 一份 UTF-16 編碼的 SVG 含巢狀的 entity
- **THEN** 處理單位為 failed，訊息含 `xml_dtd`

### Requirement: SVG 的轉圖工具
SVG SHALL 以 resvg（`resvg_py`）轉成 PNG。`resvg_py` 不能 import 時 SHALL 以 LibreOffice 轉 PDF 再以 pypdfium2 轉圖，並留 `svg_rendered_by_libreoffice`。兩者都不可用時 SHALL 不輸出 picture，留 `svg_render_failed`，文字仍 SHALL 輸出。

#### Scenario: 沒有 resvg
- **WHEN** 環境沒有 `resvg_py`，但有 LibreOffice
- **THEN** picture 由 LibreOffice 轉出，有 `svg_rendered_by_libreoffice`

### Requirement: 圖片分類與描述知道圖片的來源
`core.extract.figure_type` 與 `core.extract.figure` 的提示詞 SHALL 有變數 `{origin}`。picture 帶 `standalone: true` 時 SHALL 填「單獨上傳的影像檔，沒有周圍的文字」，locator 的 `kind` 是 `slide` 時 SHALL 填「簡報中的圖片」，其他 SHALL 填「文件中的圖片」。單獨上傳的影像檔的圖片類別 SHALL 包含 `screen` 與 `code`。簡報與文件中的圖片 SHALL 以預設設定送出和加入影像檔之前逐字相同的提示詞，既有 project 的快取才會命中。

#### Scenario: 單獨上傳的擷圖
- **WHEN** 圖片分類處理一張單獨上傳的影像
- **THEN** 送出的提示詞含「單獨上傳的影像檔」，類別清單含 `screen` 與 `code`

#### Scenario: 既有的 pptx
- **WHEN** 圖片分類與圖片描述處理 pptx 與 pdf 的圖片
- **THEN** 送出的提示詞和改動前逐字相同

### Requirement: OCR 的單張失敗
任一邊小於 `min_side` 的圖片 MUST NOT 送 OCR、分類與描述。單獨上傳的影像檔 MUST NOT 因 `min_area` 被略過。單張圖的 OCR 回 4xx 時，SHALL 只對這張圖留 `ocr_failed`，其他圖 SHALL 照常處理，這張圖的描述 SHALL 留 `figure_without_ocr`。

#### Scenario: 一張圖被 OCR 拒絕
- **WHEN** 一份文件有三張圖，OCR 對其中一張回 400
- **THEN** 另外兩張有 OCR 文字，被拒絕的那張有 `ocr_failed`，處理單位不是 failed
