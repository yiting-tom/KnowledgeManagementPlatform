## ADDED Requirements

### Requirement: 決定與原始紀錄分開
平台 SHALL 把人的決定存放在只新增的表，每個資料管理 project 各自一份。提交決定 SHALL NOT 改變任何紀錄。同一個目標 SHALL 以最後一筆決定為準。

#### Scenario: 收回修改
- **WHEN** 人修改一筆紀錄、重跑，再對它提交 `approve` 並重跑
- **THEN** 由它產生的單元與輸出和修改前相同，三次提交都留著紀錄

#### Scenario: 多個連線同時第一次提交
- **WHEN** 一個沒有 `reviews` 表的 project 同時收到 8 筆決定
- **THEN** 8 筆都寫入

### Requirement: 提交前檢查
平台 SHALL 在寫入前檢查目標是現行紀錄、`fingerprint` 與原始紀錄相同、值符合 type 的 schema、`reason` 與 `reviewer` 有填。不合格時 SHALL NOT 寫入。整頁單元與 Compose 的輸出 SHALL 拒絕，並列出它們依據的紀錄。

#### Scenario: 內容已經改變
- **WHEN** 呼叫者帶來的 `fingerprint` 和現行紀錄不同
- **THEN** 平台拒絕，沒有寫入

#### Scenario: 只改一格的文字
- **WHEN** 人把試算表一格的 `text` 由 88 改成 98
- **THEN** 平台把 `value` 改成 98，並重算整張表的 `text`

#### Scenario: 換算不出來
- **WHEN** 原本的值是金額，新的文字換了寫法，平台算不出數值
- **THEN** 平台拒絕，並說明要同時給 `value`

### Requirement: plugin 不用改
平台 SHALL 在讀取輸入時合併決定。交給 plugin 的紀錄 SHALL 有和原本相同的欄位，HTTP 服務也一樣。

#### Scenario: HTTP 服務收到修改後的內容
- **WHEN** 人修改服務會讀到的紀錄並重跑
- **THEN** 服務收到修改後的內容，請求的結構和之前相同

### Requirement: 補上漏讀的內容
平台 SHALL 把人補上的內容存成普通的 Extract 紀錄，`producer.plugin` 是 `human`。平台 SHALL 拒絕安裝名稱是 `human` 的 plugin。

#### Scenario: 補上後重跑 Extract
- **WHEN** 人補上一段文字，之後 Extract 的 plugin 重跑
- **THEN** 補上的文字仍然交給下游

### Requirement: 換新版時沿用
檔案換新版或同一來源重跑後，平台 SHALL 把決定沿用到 type 與原始內容相同的紀錄。內容裡其他紀錄的 id SHALL 以那筆紀錄的內容比對，不受來源版本影響。沿用的值 SHALL 指到新版的紀錄。沿用 SHALL 在新版的下游第一次執行之前生效。對不上或分不出是哪一筆的 `correct`、`reject` 與補上的內容 SHALL 列為待確認。

#### Scenario: 改過的那一行沒有變
- **WHEN** 新版只多了一行，人之前改過的那一行沒有變
- **THEN** 下游第一次執行就讀到修改後的內容

#### Scenario: OCR 的文字
- **WHEN** 人改正一張圖的 OCR 文字，之後上傳新版，而那張圖沒有變
- **THEN** 新版用改正後的文字，它的 `target` 是新版的圖片

#### Scenario: 用原本的內容提交修改
- **WHEN** `correct` 的值和原始內容相同，而新版沒有這筆內容
- **THEN** 平台不擋發佈，和 `approve` 相同

#### Scenario: 只剩一筆相同的內容
- **WHEN** 舊版有兩筆相同的內容，人退回其中一筆，新版只剩一筆
- **THEN** 新版的那一筆仍交給下游，那個決定列為待確認

### Requirement: 發佈前檢查
人的決定還沒有用在成品時，`publish` 與 `publish_parts` SHALL 拒絕，訊息 SHALL 列出 plugin、檔案與下一步。有待確認的決定時也 SHALL 拒絕。已移除的來源 SHALL NOT 擋住發佈。

#### Scenario: 重跑失敗
- **WHEN** 人修改內容後，下游的 plugin 失敗
- **THEN** 平台拒絕發佈，已發佈的版本不變

#### Scenario: 全部退回
- **WHEN** 人退回一份文件的全部紀錄並重跑
- **THEN** 舊的輸出被清掉，發佈的內容沒有這份文件

### Requirement: 真實的審核狀態
有人對紀錄本身做過決定時，它 SHALL 算看過。`producer` 沒有 `model` 的紀錄，上游都看過時也 SHALL 算看過。`producer` 有 `model` 的紀錄 SHALL NOT 由上游繼承。看過的成品項目，`review` SHALL 是 `human-reviewed`。其餘 SHALL 是 `auto-passed`。

#### Scenario: 一頁只看過一段
- **WHEN** 一個整頁的段落依據兩段文字，人只核准一段
- **THEN** 這個段落是 `auto-passed`

#### Scenario: 只看過原文
- **WHEN** 人核准一段原文，沒有看過 model 由它寫出的事實
- **THEN** 這筆事實的段落是 `auto-passed`。人核准事實之後，它是 `human-reviewed`

### Requirement: 沒有決定時不變
沒有決定的 project，輸入指紋、輸出與發佈的內容 SHALL 和之前相同。

#### Scenario: 沒有決定
- **WHEN** project 沒有任何決定
- **THEN** 一次 `plan` 只多一個查詢，沒有單位因此重跑
