## ADDED Requirements

### Requirement: 數字以數值與 token 邊界核對
`kmp.reading.unsupported` SHALL 以整個 token 比對，MUST NOT 以子字串比對。數字 SHALL 先正規化（千分位、尾零、科學記號、正負號、中文量級字）再比對。百分比等於小數、日期的不同寫法 SHALL 是可以關掉的規則，預設開啟。陳述的單位不在來源任何地方、而同一個數在來源帶了別的單位時，SHALL 回報不受支持。

#### Scenario: 部分相同的數字
- **WHEN** 事實寫「值為 5」，來源只有「值為 15.3」
- **THEN** `5` 被回報為不受支持

#### Scenario: 同一個值的不同寫法
- **WHEN** 事實寫「1234 片」，來源寫「1,234 片」
- **THEN** 這個事實通過核對

#### Scenario: 正負號
- **WHEN** 事實寫「-5°C」，來源只有「5°C」
- **THEN** `-5` 被回報為不受支持

### Requirement: 估讀值保留估計的標記
來源中一個數值只以「≈」或「約」的形式出現時，引用這個數值的事實 SHALL 也帶「≈」或「約」，否則這個數值 SHALL 被回報為不受支持。圖片描述中沒有核對過的數值，寫出時 SHALL 加「〔未核對〕」。

#### Scenario: 圖表的估讀值
- **WHEN** 來源的表格寫「| 1月 | ≈45% |」，事實寫「1月良率為45%」
- **THEN** 這個事實被拒收

### Requirement: 事實帶取得方式
事實引用的 node 含 OCR 文字、圖片描述，或圖片描述中帶「≈」的數值時，事實 SHALL 帶 `derived`，值是 `ocr`、`figure`、`chart_estimate` 的集合。原生 chart 與原生文字的事實 MUST NOT 帶 `derived`。

#### Scenario: OCR 來的事實
- **WHEN** 一筆事實引用一張圖的 OCR 文字
- **THEN** 它的 `derived` 含 `ocr`

### Requirement: 回覆不合格時分成兩半重問
model 的回覆不是合格的 JSON 時，plugin SHALL 把這一頁交給 model 的元素分成兩半，每一半問一次。成功那一半的事實 SHALL 保留。仍失敗的那一半 SHALL 記 error `fact_reply_invalid`。只有一個元素時 plugin SHALL 不分，直接記 `fact_reply_invalid`。`fact_reply_invalid` 的 detail SHALL 寫回覆的字數，並說明可能超過 `max_tokens`。detail MUST NOT 含回覆的內容。回覆合格時，plugin SHALL 一頁只問一次，prompt 與快取的使用不變。

#### Scenario: 回覆被截斷
- **WHEN** 一頁四個元素的回覆是截斷的 JSON，前兩個元素的回覆合格，後兩個元素的回覆仍是截斷的 JSON
- **THEN** 前兩個元素的事實保留，後一半記 error `fact_reply_invalid`，這一頁不記 `no_fact`

#### Scenario: 只有一個元素
- **WHEN** 只有一個元素的頁，回覆是截斷的 JSON
- **THEN** plugin 只問一次，記 error `fact_reply_invalid`

#### Scenario: 正常的回覆
- **WHEN** 回覆是合格的 JSON
- **THEN** plugin 一頁只呼叫 model 一次，prompt 與改動前相同，讀快取
