## ADDED Requirements

### Requirement: 範本內容標示且只記一次
每頁重複出現的範本內容（母片、版面配置、頁首頁尾）SHALL 在共用 node 的 payload 帶 `template`，值為定義處：`master`、`layout` 或 `placeholder`（容器上的頁尾、日期、頁碼）。其餘 node MUST NOT 帶 `template`。同一份文件中 type 與 payload 相同的範本 node SHALL 只有一筆，其 `support` 列出讀者看得到它的每一個容器的 locator。範本內容 MUST NOT 因此被丟棄。

#### Scenario: 母片上的機密標示
- **WHEN** 一份 6 頁的簡報，母片上有「機密等級：內部使用」，其中第 6 頁隱藏了背景圖形
- **THEN** 只有一筆含該文字的 `core/node.text`，`template` 為 `master`，`lineage.locators` 的頁為 1 到 5

#### Scenario: 從任一頁查到範本內容
- **WHEN** 查詢第 3 頁適用的範本內容
- **THEN** `lineage.locators` 含第 3 頁、且帶 `template` 的 node 就是答案

#### Scenario: 投影片自己的內容不帶標示
- **WHEN** 一頁有標題與內文
- **THEN** 它們的 payload 沒有 `template`

#### Scenario: 內容不同的不合併
- **WHEN** 三頁的頁碼版位分別是 1、2、5
- **THEN** 產出三筆 `template` 為 `placeholder` 的文字 node，各指向自己的頁
