## ADDED Requirements

### Requirement: ppt 在 plugin 內轉成 pptx
`core.extract.pptx` 與 `core.extract.render` 的 manifest SHALL 宣告 `formats` 含 `ppt`。檔頭是舊格式的 ppt SHALL 以 `kmp.office` 轉成 pptx，再照 pptx 處理，並留 `converted_from_legacy`。兩個 plugin 的頁碼 SHALL 一致。檔頭是 HTML 或文字時 SHALL 以 `format_mismatch` 拒收。轉檔失敗 SHALL 以 `conversion_failed` 拒收，逾時 SHALL 以 `conversion_timeout` 拒收。原檔 MUST NOT 被改寫。

#### Scenario: 上傳 ppt
- **WHEN** 上傳一份 10 張投影片的 ppt
- **THEN** 產出 10 張投影片的元素與頁面影像，locator 的來源是原本的 ppt

#### Scenario: 被改名的 pptx
- **WHEN** 一份副檔名是 ppt 的檔案內容是 zip
- **THEN** 它照 pptx 處理，不經過轉檔

### Requirement: pptx 開檔前的安全檢查
`core.extract.pptx` 開檔前 SHALL 以 `kmp.safety` 檢查大小與 zip 的上限，不通過時 SHALL 以 `zip_limits` 或 `too_large` 拒收。有密碼的檔案 SHALL 以 `encrypted` 拒收，detail SHALL 是 `ooxml_password` 或 `legacy_password`。

#### Scenario: 加密的 pptx
- **WHEN** 上傳一份有密碼的 pptx
- **THEN** 處理單位為 failed，訊息含 `encrypted` 與 `ooxml_password`

### Requirement: 內嵌 workbook 用共用的數字格式化
`core.extract.pptx` 讀內嵌 workbook 的 cell 時 SHALL 以 `kmp.tables.show` 產生顯示字串，和 `core.extract.sheet` 使用同一套規則。

#### Scenario: 千分位
- **WHEN** 內嵌 workbook 的一個 cell 值是 1234.5，number format 是 `#,##0`
- **THEN** 它的文字是 `1,235`
