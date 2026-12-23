## ADDED Requirements

### Requirement: 加密的 PDF 以固定代碼拒收
`core.extract.pdf` 開檔時 pypdfium2 的錯誤碼是 4 時，SHALL 以 `encrypted` 拒收，detail SHALL 是 `pdf_password`。錯誤碼是 5 時 detail SHALL 是 `pdf_security_unsupported`。檔案有 `/Encrypt`、不給密碼可以開啟時，SHALL 照常處理並留 `pdf_permissions_only`。拒收訊息 MUST NOT 含函式庫的例外文字。

#### Scenario: 有開啟密碼的 PDF
- **WHEN** 上傳一份有 user 密碼的 PDF
- **THEN** 處理單位為 failed，訊息含 `encrypted` 與 `pdf_password`

#### Scenario: 只有權限密碼的 PDF
- **WHEN** 上傳一份只有 owner 密碼的 PDF
- **THEN** 內容照常輸出，有一筆 `pdf_permissions_only`
