## MODIFIED Requirements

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
