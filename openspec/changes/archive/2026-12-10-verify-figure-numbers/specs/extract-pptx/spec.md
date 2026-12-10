## ADDED Requirements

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
