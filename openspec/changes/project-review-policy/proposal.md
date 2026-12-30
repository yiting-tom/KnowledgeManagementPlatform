## Why

沒有人看過的內容現在一律可以發佈。有些資料必須全部看過才能用（D42、D44）。需求方在 2026-12-30 要求由資料提供者設定（D291）。

## What Changes

- 每個資料管理 project 有一個審核政策：`none`（預設）或 `all`。
- `all` 時，只要有一個項目沒有人看過，平台就拒絕整次發佈。
- 新增查詢，列出成品用到而還沒有人看過的紀錄。
- 新增批次提交，每筆仍檢查 `fingerprint`。

不做：依階段設定、`flagged`、`sample`、介面。

## Capabilities

### New Capabilities

- `review-policy`: 沒有人看過的內容能不能發佈，以及怎麼查與確認

### Modified Capabilities

無。

## Impact

- 改動 `kmp_platform` 的 `review`、`artifact`、`profile`、`pipeline`、`storage`。
- `samples/pipeline/run.py` 新增 `review-policy` 指令。
- 不加新的資料表。plugin 名稱 `review_policy` 由平台保留。
