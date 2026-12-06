## ADDED Requirements

### Requirement: 契約型別
`kmp.contract` SHALL 以型別宣告 A1 第 1、4、6、7.1 節的資料形狀：record（含 `lineage`、`acl`、`version`、`state`）、locator、審核紀錄、artifact version、envelope。欄位名稱與必填與否 MUST 與 A1 一致。

#### Scenario: 欄位與 A1 一致
- **WHEN** 比對 `kmp.contract` 中 record 與 envelope 的欄位名稱與 A1 1 節、7.1 節的範例
- **THEN** 兩者的欄位集合相同

#### Scenario: 列舉值與 A1 一致
- **WHEN** 檢視 `state`、classification、審核動作、審核狀態的型別
- **THEN** 可接受的值分別為 A1 1.6、1.4、第 4 節所列，classification 的順序為 A > B > C > property

### Requirement: Plugin 介面
`kmp.plugin` SHALL 宣告 A1 第 5 節的介面：`run(ctx, inputs, prev, cfg) -> StageResult` 的簽名、`StageResult`、`Draft`、`Dropped`、`Proposal`、`Check`、manifest 的欄位，以及 `StageContext` 的 handle：`model.call`、`blob.read`、`blob.put`、`source.fetch`、`log`、`metric`。`StageContext` MUST NOT 提供 A1 5.2 以外的 handle。

#### Scenario: 以 SDK 撰寫一個 Extract plugin
- **WHEN** 開發者只 import `kmp.plugin` 與 `kmp.contract` 撰寫一個回傳 `StageResult` 的 `run` 函式
- **THEN** 該模組可被 import，且型別檢查不需要平台套件

#### Scenario: Draft 不含框架填寫的欄位
- **WHEN** 檢視 `Draft` 的欄位
- **THEN** 只有 `type`、`payload`、`support`，沒有 `id`、`acl`、`version`、`state`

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
