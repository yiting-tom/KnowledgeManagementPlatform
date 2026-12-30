## Why

平台已經能收下人的決定（D288）並要求看過才發佈（D291），但只有 Python 函式。需求方在 2026-12-30 要求讓校驗團隊用網頁真的走一次，讓 agent 取到校驗後的資料，並能比較校驗前後（D292）。

## What Changes

- 新增 HTTP API：讀取頁與紀錄、送出決定、背景工作、發佈、release、比較。
- 新增校驗網頁，只使用這組 API。以頁為單位。
- 平台把 16 種格式的原檔轉成可以對照的畫面，不寫入紀錄。
- `samples/pipeline/run.py` 新增 `review` 指令。
- 新增示範資料與評測程式 `samples/review_demo/`。

不做：校驗人的身分驗證、HTTPS、套件檔案。

## Capabilities

### New Capabilities

- `review-web`: 用網頁或 HTTP API 校驗、套用、發佈與比較

### Modified Capabilities

無。

## Impact

- 新增 `kmp_platform` 的 `review_web`、`preview` 與 `web/`。既有的模組只改 `artifact.item`：發佈時依審核結果改寫「未經審核」的標示。
- `kmp-platform` 明確相依 `starlette`、`uvicorn`、`pypdfium2`、`pillow`、`openpyxl`。它們原本就在 `uv.lock`。
- 平台的資料格式、A1 的契約與紀錄的 id 不變。
