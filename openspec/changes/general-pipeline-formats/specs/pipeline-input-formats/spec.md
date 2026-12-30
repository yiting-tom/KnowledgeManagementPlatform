## ADDED Requirements

### Requirement: 預設 pipeline 收 17 種副檔名
`samples/pipeline/run.py build` SHALL 接受副檔名為 ppt、pptx、pdf、xls、xlsx、xlsm、csv、txt、md、json、jpeg、jpg、png、tif、tiff、svg、webp 的檔案（不分大小寫）。`json` 只限 AAS（D289，見 change `extract-aas-json`）。其他副檔名 SHALL 不上傳，處理報告 SHALL 記為 `rejected_format`。sha256 與 project 內現有來源相同的檔案 SHALL 不上傳，處理報告 SHALL 記為 `skipped_duplicate` 並帶已存在的來源。檔名相同、內容不同，而且沒有給 `--replace` 或 `--keep-both` 時，SHALL 說明兩個選項並以非 0 結束，整批都不上傳（D252）。

#### Scenario: 不支援的格式
- **WHEN** 以 `build` 上傳一份 docx 與一份 md
- **THEN** 只有 md 被上傳，處理報告列出 docx 與 `rejected_format`

#### Scenario: 重複上傳
- **WHEN** 同一份檔案以兩個檔名上傳
- **THEN** 只有第一份被上傳，處理報告列出第二份與已存在的來源

### Requirement: 混合格式產生一份 OKF artifact
一個 project 的所有格式的文件 SHALL 經過同一組 Densify、Cluster、Synthesize、Compose，產生一份 `<project>/okf-knowledge`。Densify 之後的 plugin MUST NOT 依副檔名分支。每筆知識 SHALL 能由 locator 的來源與頁追回原檔。

#### Scenario: 同一主題出現在三種格式
- **WHEN** 一個主題同時出現在一份 md、一份 xlsx 的報表與一張 png
- **THEN** 三份文件的事實分在同一群，主題頁列出三個出處

### Requirement: 拒收訊息帶固定代碼與數字
Extract plugin 拒收文件時，例外訊息 SHALL 只含固定的原因代碼、實際值、上限值與建議的作法。訊息 MUST NOT 含檔案內容或函式庫的例外文字。成本上限 SHALL 預設拒收，設定 `on_limit: truncate` 時 SHALL 截斷並留 warning。

#### Scenario: 頁數太多
- **WHEN** 一份 txt 切出 742 頁，`max_pages` 是 500
- **THEN** 處理單位為 failed，訊息含 `too_many_pages`、742 與 500

### Requirement: OCR 服務斷線時之後重試
`build` 遇到 OCR 服務斷線時 SHALL 印出「OCR 服務不在線，稍後再執行 build」並以非 0 結束。已完成的處理單位 SHALL 已提交。服務恢復後再次執行 `build` 時，斷線時未完成的處理單位 SHALL 被執行。每次都讓服務斷線的檔案 SHALL 能以 `run.py remove 來源id` 移除，之後的 `build` SHALL 能發佈其他檔案（D254）。

#### Scenario: 服務恢復
- **WHEN** 第一次 `build` 時 OCR 服務斷線，第二次時恢復
- **THEN** 第二次 `build` 處理第一次未完成的影像，沒有文件停在 failed
