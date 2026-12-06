# sdk-interfaces Specification

## Purpose
TBD - created by archiving change acceptance-test-harness. Update Purpose after archive.
## Requirements
### Requirement: 契約型別
`kmp.contract` SHALL 以型別宣告 A1 第 1、4、6、7.1 節的資料形狀：record（含 `lineage`、`acl`、`version`、`state`）、locator、審核紀錄、artifact version、envelope。欄位名稱與必填與否 MUST 與 A1 一致。

#### Scenario: 欄位與 A1 一致
- **WHEN** 比對 `kmp.contract` 中 record 與 envelope 的欄位名稱與 A1 1 節、7.1 節的範例
- **THEN** 兩者的欄位集合相同

#### Scenario: 列舉值與 A1 一致
- **WHEN** 檢視 `state`、classification、審核動作、審核狀態的型別
- **THEN** 可接受的值分別為 A1 1.6、1.4、第 4 節所列，classification 的順序為 A > B > C > property

### Requirement: Plugin 介面
`kmp.plugin` SHALL 宣告 A1 第 5 節的介面：`run(ctx, inputs, prev, cfg) -> StageResult` 的簽名、`StageResult`、`Draft`、`Dropped`、`Proposal`、`Check`、manifest 的欄位（含 `optional`），以及 `StageContext` 的 handle：`model.call`（含 `cache` 選項）、`ocr.read`、`blob.read`、`blob.put`、`source.fetch`、`log`、`metric`。`StageContext` MUST NOT 提供 A1 5.2 以外的 handle。

#### Scenario: 以 SDK 撰寫一個 Extract plugin
- **WHEN** 開發者只 import `kmp.plugin` 與 `kmp.contract` 撰寫一個回傳 `StageResult` 的 `run` 函式
- **THEN** 該模組可被 import，且型別檢查不需要平台套件

#### Scenario: Draft 不含框架填寫的欄位
- **WHEN** 檢視 `Draft` 的欄位
- **THEN** 只有 `type`、`payload`、`support`，沒有 `id`、`acl`、`version`、`state`

#### Scenario: OCR handle
- **WHEN** 檢視 `StageContext`
- **THEN** 有 `ocr.read(engine, image, media_type)`，回傳含文字、bbox、信心值的清單

### Requirement: Agent 介面
`kmp.agent` SHALL 宣告 A1 第 8 節的介面：`async handle(ctx, request)` 的簽名、manifest 的欄位、`Request`，以及 `AgentContext` 的五種邊界的 handle：`knowledge.query` / `knowledge.trace`、`model.call`、`memory.put` / `memory.get`、`tools.call` / `peers.send`、`emit`。

#### Scenario: 以 SDK 撰寫一個 agent
- **WHEN** 開發者只 import `kmp.agent` 撰寫一個 `handle` 函式
- **THEN** 該模組可被 import，且型別檢查不需要平台套件

### Requirement: Access 介面
`kmp.access` SHALL 宣告 A1 7.2 節的請求欄位（`principal`、`access_project`、`on_behalf_of`）與 7.3 節五個操作的簽名：`query`、`trace`、`discover`、`request_grant`、`report`。

#### Scenario: 操作簽名與 A1 一致
- **WHEN** 比對 `kmp.access` 的五個操作與 A1 7.3 節
- **THEN** 名稱、參數與回傳型別相同

### Requirement: 本次只有宣告
本次變更中 `kmp-sdk` MUST NOT 包含行為：不計算 id、不計算指紋、不做 schema 驗證。

#### Scenario: 匯入 SDK 沒有副作用
- **WHEN** 在沒有網路與任何設定的環境中 import `kmp.contract`、`kmp.plugin`、`kmp.agent`、`kmp.access`
- **THEN** 匯入成功，不讀取檔案、不連線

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

