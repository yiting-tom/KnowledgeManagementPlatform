## MODIFIED Requirements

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
