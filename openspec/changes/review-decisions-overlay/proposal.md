## Why

Pipeline 會讀錯或漏讀，例如 OCR 把 35 讀成 53。人看得出來，但平台沒有地方存人的決定，也沒有辦法讓後面的階段用到它。A1 第 4 節早就定了審核疊加層，但只有紀錄的形狀，沒有實作。

需求方在 2026-12-30 同意改平台核心，條件是現有的資料格式不改（D288）。

## What Changes

- 每個資料管理 project 可以存人的決定：核准、退回、修改。決定只新增，不改原始紀錄。
- 平台在讀取 plugin 的輸入時合併決定。plugin 收到的紀錄結構不變，所以既有的 plugin 都不用改。
- 人可以補上漏讀的內容。它是一筆普通的 Extract 紀錄，`producer.plugin` 是保留名稱 `human`。
- 檔案換新版時，平台把決定沿用到內容相同的紀錄。對不上時由人確認。
- 決定還沒有用在成品，或有待確認的決定時，平台拒絕發佈。
- 成品項目的 `review` 改成真實狀態。

不做：介面、命令列、與校驗平台交換檔案、`adjudicate`、`flagged`、候選版本、審核者的角色。

## Capabilities

### New Capabilities

- `review-decisions`: 人的決定怎麼提交、合併、沿用，以及發佈前的檢查

### Modified Capabilities

無。

## Impact

- 新增 `kmp_platform.review` 與 `kmp.revise`。
- 改動 `kmp_platform` 的 `pipeline`、`artifact`、`storage`、`driver`，以及 `kmp.tables`。
- `core.extract.sheet` 與 `core.extract.pptx` 改用共用的文字寫法，輸出不變。
- `review-before-publish` 的審核紀錄、合併與沿用由本提案取代。
