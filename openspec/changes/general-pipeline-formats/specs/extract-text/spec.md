## ADDED Requirements

### Requirement: txt 與 md 產出共用層的紀錄
Extract SHALL 提供一個確定性的 plugin `core.extract.text`，manifest 宣告 `formats: ["txt", "md"]`。它 SHALL 只輸出 `core/node.container`、`core/node.text`、`core/node.table`、`core/node.picture`，MUST NOT 呼叫 model。每頁 SHALL 有一筆 container。每筆 node 的 locator SHALL 帶 `page`、`kind: document`、`label`、`order` 與 `anchor`。plugin 的 `pyproject.toml` SHALL 宣告 `markdown-it-py`。

#### Scenario: 通過合格檢查
- **WHEN** 以 `tests/conformance/extract.py` 檢查 txt 與 md 的輸出
- **THEN** 沒有違反項目

### Requirement: 頁的大小以估計 token 計算
頁 SHALL 以估計 token（中日韓字數加上其他字元數除以 2）計算大小。md SHALL 只在層級小於等於 `split_level` 的標題處切頁。同一個父標題下相鄰的小段 SHALL 合併到 `page_target`。超過 `page_max` 的段 SHALL 平均切開。頁 MUST NOT 重疊。續頁與合併的頁 SHALL 先輸出標題路徑的 `heading`。txt 與 md 的文字 SHALL 依空行、換行、句末、逗號類標點或空白的順序找切點，都沒有時 SHALL 硬切並留 `paragraph_split`。切點 MUST NOT 落在一個字元之內（surrogate pair、組合字元、零寬連接字之前），MUST NOT 落在數字與它的單位之間（例如 `15.3%`、`7 mTorr`、`1,234`）。很長的一行 SHALL 切成數頁。每頁 SHALL 不超過 `page_max`，例外只有不能切的單一表列，這時 SHALL 留 info `block_over_page_max`。table SHALL 依列切開並在每段重複表頭。段落超過 `node_max` 時 SHALL 依句子切成數筆 text。

#### Scenario: 操作手冊型的 md
- **WHEN** 一份 md 有許多只含一兩段的 level 2 小節
- **THEN** 相鄰的小節合併到接近 `page_target`，每頁的第一筆是共同的父標題路徑

#### Scenario: 小數點不是句末
- **WHEN** 一段沒有空行的長文含「漏率為 1.5 sccm」
- **THEN** 切點不落在 `1.` 與 `5` 之間

#### Scenario: 一萬字的單行
- **WHEN** 一份 txt 或 md 只有一行，長 10,000 字
- **THEN** 這一行切成數頁，每頁不超過 `page_max`，數字與單位、組合字元都不被切開

### Requirement: 頁的編號是字元位移，位置說明寫在 label
每頁的 `page` SHALL 是頁首在正規化後文字中的字元位移，從 1 起算。正規化 SHALL 是：解碼、`\r\n` 與 `\r` 轉成 `\n`、移除 C0 控制字元與 `\f`。`page` SHALL 在一份文件內唯一且遞增，只用來排序與分組。頁首不動時 `page` SHALL 不變。同一頁的 container 與每筆 node SHALL 帶相同的 `label`。一般的頁 `label` SHALL 是「第 N 行起」。同一行內的續頁，txt SHALL 寫「第 N 行第 K 字起」，K 是原檔那一行的字元位置。md 經過 render，位置只是近似值，SHALL 寫「第 N 行（續 k）」，MUST NOT 寫可能錯的字數。`anchor` SHALL 寫 `line:起-迄` 與標題路徑。txt 一筆從行中間開始時，`anchor` SHALL 另寫 `col:起-迄`。行號 SHALL 以 `\n` 切行計算，MUST NOT 使用 `str.splitlines()`。

#### Scenario: 改設定不改變起點相同的頁
- **WHEN** 同一份 md 以不同的 `page_target` 處理兩次
- **THEN** 兩次都從第 120 行開始的頁，`page` 相同，`label` 都是「第 120 行起」

#### Scenario: 同一行內的續頁
- **WHEN** 一份 txt 的第 1 行長 10,000 字，切成數頁
- **THEN** 第二頁起的 `label` 是「第 1 行第 K 字起」，原檔第 1 行從第 K 字起的文字就是這一頁的第一筆

### Requirement: md 以 markdown-it-py 解析
md SHALL 以 markdown-it-py（commonmark 加 table 與 strikethrough）解析。解析前 SHALL 先取出 front matter、註腳定義，並保護數學式的原文。標題 SHALL 輸出 `role: heading` 與層級。程式碼區塊內的 `#` MUST NOT 被當成標題。刪除線的文字 SHALL 加「〔已刪除〕」。HTML 註解 SHALL 輸出成 `visibility: retained`、`retained_as: comment`。連結的網址 SHALL 寫進 `spans`。網址與相對路徑的圖片 MUST NOT 被讀取或連線，SHALL 輸出 alt 文字並留 `image_reference_not_loaded`。`data:` URI 的 PNG、JPEG、WebP SHALL 輸出成 picture。

#### Scenario: 數學式
- **WHEN** md 含 `$a*b*c$`
- **THEN** 輸出的文字是 `$a*b*c$`

#### Scenario: 註腳
- **WHEN** md 含 `[^1]: 量測條件為 25°C`
- **THEN** 輸出一筆 `role: footnote` 的文字「量測條件為 25°C」

#### Scenario: 圖片參照
- **WHEN** md 含 `![流程圖](images/flow.png)`
- **THEN** 輸出「〔圖片：流程圖〕」，有一筆 `image_reference_not_loaded`，沒有任何讀檔或連線

### Requirement: txt 的內容
txt 的 `\f` SHALL 是強制的頁界。C0 控制字元（Tab、換行、`\f` 除外）SHALL 被移除並留 `control_chars_removed`。行首空白 SHALL 保留。超過一半的非空行以日期時間開頭時 SHALL 留 `looks_like_log`。

#### Scenario: 固定寬度的表
- **WHEN** txt 含以空白對齊的表
- **THEN** 每行的行首空白保留

### Requirement: 編碼、空檔與上限
plugin SHALL 以 `kmp.safety` 依序判斷：BOM、UTF-16 的 NUL 樣式、二進位、嚴格 UTF-8、cp950 加 `looks_gb`。判斷不出時 SHALL 以 `text_encoding_unknown` 拒收，訊息 SHALL 寫嘗試過的編碼與「請以 UTF-8 另存後重新上傳」。內容是 ZIP、PDF、PNG、JPEG、GIF、WebP、CFB 的簽章時 SHALL 以 `format_mismatch` 拒收。沒有可讀文字時 SHALL 以 `empty_file` 拒收。頁數超過 `max_pages` 時，預設 SHALL 以 `too_many_pages` 拒收，`on_limit: truncate` 時 SHALL 只處理前面的頁並留 `text_truncated`。

#### Scenario: 沒有 BOM 的英文 UTF-16
- **WHEN** 上傳一份沒有 BOM 的 UTF-16LE 英文 txt
- **THEN** 文字正確解碼

#### Scenario: 短的 GBK 文字
- **WHEN** 上傳一份 20 個中文字的 GBK txt
- **THEN** 處理單位為 failed，訊息含 `text_encoding_unknown`，不含檔案內容

#### Scenario: 改了副檔名的 PDF
- **WHEN** 一份 PDF 被改名成 md
- **THEN** 處理單位為 failed，訊息含 `format_mismatch` 與偵測到的格式
