## ADDED Requirements

### Requirement: 解析產出帶位置的元素
`core.extract.pptx` SHALL 從 pptx 的原生結構產出文字、表格、原生圖表、圖片與連接線的 node。每個 node 的 `support` SHALL 指向來源版本，locator 含頁碼與 bbox。圖片落在表格的儲存格內（疊放或作為儲存格背景）時，其 payload SHALL 帶所在列與欄的表頭。

#### Scenario: 元素帶 bbox
- **WHEN** 解析樣本簡報
- **THEN** 每個文字、表格、圖表、圖片 node 的 locator 都有頁碼與 bbox

#### Scenario: 連接線
- **WHEN** 一頁上有以箭頭連接線相連的圖形
- **THEN** 產出連接線 node，記錄起點與終點的圖形與方向

#### Scenario: 讀不了的圖片格式
- **WHEN** 圖片為 emf 或 wmf
- **THEN** 仍產出圖片 node，並記錄 warning `unsupported_image`

### Requirement: 頁面影像
`core.extract.render` SHALL 為每一頁產出一張影像，存為 asset，並以 node 記錄頁碼與影像的參照。

#### Scenario: 每頁一張
- **WHEN** 處理 10 頁的樣本簡報
- **THEN** 產出 10 筆頁面影像 node

### Requirement: 版面區塊由程式劃分
`core.extract.blocks` SHALL 不呼叫 model，依原生結構把元素劃為版面區塊：連接線相連的圖形、表格與其格內圖片、群組圖形、範圍包住其他元素的圖形。每筆區塊的 `support` SHALL 指向成員元素；流程區塊 SHALL 記錄成員之間的方向。

#### Scenario: 流程區塊
- **WHEN** 四個方框依序以箭頭相連
- **THEN** 產出一筆區塊，成員為這四個元素，含三條有方向的邊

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
`core.extract.page` SHALL 以整頁影像與該頁已有的元素（含 OCR 與圖片描述）為輸入，每頁產出一筆 node，內容為元素之間的關係：圖說歸屬、分組、被強調的元素、閱讀順序。關係的成員 MUST 是該頁已存在的元素。引用不存在的元素時 SHALL 重試一次，仍有則丟棄該筆關係並記錄 warning。頁面上沒有元素對應的內容 MAY 以描述回報，並 SHALL 標記為僅來自整頁解讀。

#### Scenario: 引用都存在
- **WHEN** 一頁的整頁解讀完成
- **THEN** 其每筆關係的成員都在該頁的元素中，且 `support` 含這些元素與頁面影像

### Requirement: 新的 Extract 維持驗收結果
以新的 Extract 部件執行驗收測試 1 時，結構條件 SHALL 成立，計分題命中率 SHALL 不低於門檻。門檻 MUST NOT 因本次變更調整。

#### Scenario: 測試 1
- **WHEN** 以實際的 gateway 與 OCR 服務執行 `pytest -m m1`
- **THEN** 測試通過
