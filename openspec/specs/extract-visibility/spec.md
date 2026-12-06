# extract-visibility Specification

## Purpose
TBD - created by archiving change extract-shared-types. Update Purpose after archive.
## Requirements
### Requirement: 以讀者看到的畫面為準
Extract SHALL 以讀者在放映或列印時實際看到的畫面為準，而不是檔案的原生結構。讀者看不到的內容 MUST NOT 產出 node；讀者看得到的內容 MUST NOT 因為它不在一般的元素清單中而遺漏。此規則適用所有格式。

#### Scenario: 看不到的不進系統
- **WHEN** 來源檔案含有畫面外的元素、被裁掉的影像區域、被完全遮住的元素或標為隱藏的元素
- **THEN** Extract 的輸出中沒有來自這些內容的文字或影像

#### Scenario: 看得到的不遺漏
- **WHEN** 來源檔案的範本層（母片、版面配置、背景）上有讀者看得到的文字或圖片
- **THEN** Extract 的輸出含這些內容

### Requirement: 被排除的內容留下紀錄
看不到的內容被排除時，解析 plugin SHALL 以 `info` 級別的檢查結果記錄原因、所在容器與數量。被排除的內容本身 MUST NOT 出現在檢查結果中。

#### Scenario: 審核者知道有內容被排除
- **WHEN** 第 3 頁有兩個畫布外的元素
- **THEN** 檢查結果有一筆 `info`，指出第 3 頁排除了 2 個畫布外的元素，且不含它們的文字

#### Scenario: 不觸發送審
- **WHEN** 一個處理單位只有 `info` 級別的檢查結果
- **THEN** 該單位的狀態為成功，沒有 record 因此進入待審

### Requirement: 作者保留的內容擷取並標記
不在畫面上、但作者刻意保留的內容 SHALL 被擷取，其 node 的 `visibility` 為 `retained`，並以 `retained_as` 說明種類：隱藏的容器、備忘稿、註解、追蹤修訂、隱藏的欄列。其餘 node 的 `visibility` 為 `visible`。

#### Scenario: 隱藏的容器
- **WHEN** 一份文件的某個容器被標為隱藏
- **THEN** 該容器與其上的每筆 node 都是 `retained`，種類為隱藏的容器

#### Scenario: 備忘稿
- **WHEN** 一個容器帶有備忘稿
- **THEN** 備忘稿產出為文字 node，`role` 為 `note`，`visibility` 為 `retained`

### Requirement: 標記帶到取用端
發佈 artifact 時，平台 SHALL 沿 lineage 找出每個項目所依據的 Extract node；其中有 `retained` 者，envelope SHALL 帶 `retained`，列出種類。此標記 MUST NOT 依賴下游 plugin 自行傳遞。

#### Scenario: 答案引用了備忘稿
- **WHEN** 查詢回傳的項目有一部分內容來自備忘稿
- **THEN** 該項目的 envelope 的 `retained` 含備忘稿

#### Scenario: 一般內容沒有標記
- **WHEN** 查詢回傳的項目只依據看得到的內容
- **THEN** envelope 沒有 `retained`

