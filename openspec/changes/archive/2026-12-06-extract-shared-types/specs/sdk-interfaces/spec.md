## ADDED Requirements

### Requirement: 階段內部 type 的宣告
`kmp.plugin` 的 manifest SHALL 接受選填的 `internal_types`。其中每一項 MUST 也列在 `output_types` 中。

#### Scenario: 宣告階段內部 type
- **WHEN** 一個 plugin 的 manifest 列出 `internal_types: ["pptx/connector@0"]` 且 `output_types` 含同一項
- **THEN** 安裝成功

#### Scenario: 列了沒有產出的 type
- **WHEN** `internal_types` 中有一項不在 `output_types`
- **THEN** 安裝被拒絕

### Requirement: 檢查結果的 info 級別
`kmp.plugin` 的 `Check` SHALL 接受 `info` 級別，並可帶說明文字。`info` 只被記錄，MUST NOT 改變 record 的審核狀態或處理單位的執行狀態。

#### Scenario: 只有 info
- **WHEN** plugin 回傳的檢查結果只有 `info`
- **THEN** 處理單位為成功，產出的 record 沒有被標為待審

### Requirement: 位置與來源位置的型別
`kmp.contract` 的 locator SHALL 含 A1 1.3 的欄位：容器序號、容器種類、範圍框、儲存格範圍、閱讀順序、原生識別。Record 的 `lineage` SHALL 含框架記錄的 `locators`。Envelope SHALL 含選填的 `retained`。

#### Scenario: 欄位與 A1 一致
- **WHEN** 比對 `kmp.contract` 的 locator、`lineage`、envelope 與 A1 1、1.3、7.1 節
- **THEN** 欄位集合相同

### Requirement: 共用 type 的 schema
SDK SHALL 提供 Extract 每個共用 type 的 payload JSON Schema，供框架驗證與 plugin 開發者查閱。Schema MUST 不依賴平台套件。

#### Scenario: 只裝 SDK 就能驗證
- **WHEN** 開發者只安裝 SDK，以其中的 schema 驗證自己產出的 `core/node.table` payload
- **THEN** 可以完成驗證，不需要平台套件
