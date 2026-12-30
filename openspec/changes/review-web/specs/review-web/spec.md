## ADDED Requirements

### Requirement: 以頁為單位校驗
平台 SHALL 提供網頁，左邊顯示原檔的一頁，右邊顯示這一頁讀到的內容與由它寫出的句子。平台 SHALL 分開顯示人看過、只有程式檢查與還沒看的筆數。原檔有而讀到的內容沒有的字 SHALL 標出來。比不出來時 SHALL 告訴人。

#### Scenario: 整頁通過
- **WHEN** 人看完一頁並按通過
- **THEN** 平台只核准畫面上已經顯示過、還沒有決定的紀錄

#### Scenario: 原檔轉不成畫面
- **WHEN** 電腦沒有轉換需要的程式
- **THEN** 網頁說明原因，並讓人下載原檔

### Requirement: 送出決定
API SHALL 逐筆檢查並回報收下與沒有收下的決定。同一個 `review_id` SHALL 只處理一次。讀取之後內容或決定改變時，平台 SHALL 拒絕那一筆。

#### Scenario: 重送
- **WHEN** 呼叫者用同一個 `review_id` 送出相同的內容兩次
- **THEN** 平台只寫入一次，第二次回傳第一次的結果

#### Scenario: 別人剛改正
- **WHEN** 甲打開一頁之後，乙改正了其中一筆，甲再按通過
- **THEN** 平台拒絕那一筆，乙的改正仍然有效

### Requirement: 背景工作
套用與發佈 SHALL 在背景執行，並可以查詢進度。一個 project SHALL 同時只有一個工作。伺服器在工作途中停止時，狀態 SHALL 是中斷，SHALL NOT 是進行中。

#### Scenario: 重新啟動
- **WHEN** 伺服器在套用途中停止，之後重新啟動
- **THEN** 網頁顯示工作中斷了，並說明再按一次會接著做

#### Scenario: 還沒看完就發佈
- **WHEN** 審核政策是 `all`，而有內容沒有人看過
- **THEN** 平台拒絕發佈，網頁列出還差哪些頁

### Requirement: 比較兩個版本
平台 SHALL 用和 MCP server 相同的函式，對兩個版本執行同一個查詢並標出不同。平台 SHALL 列出兩個版本的內容差異，以及造成它的人的決定。

#### Scenario: 改正一個數字
- **WHEN** 人改正一個 OCR 讀錯的數字，並 release 新的版本
- **THEN** 同一個查詢在舊版得到錯的數字，在新版得到對的數字

### Requirement: 審核狀態的標示
發佈時，人看過的知識 SHALL 標明「已經人工審核」，它的主題 SHALL 帶 `review: human-reviewed`。沒有人看過的 SHALL 維持「未經審核」。平台 SHALL NOT 修改紀錄與紀錄的 id。

#### Scenario: 人看過一句重點
- **WHEN** 人通過一句 model 寫的重點，然後發佈
- **THEN** agent 讀到的標題寫「已經人工審核」，之前的版本仍寫「未經審核」

### Requirement: 存取限制
伺服器 SHALL 預設只聽本機。其他位址 SHALL 需要權杖。伺服器 SHALL 拒絕 Host 或 Origin 不符的請求。文件的內容 SHALL 只當成文字顯示。

#### Scenario: 其他網頁送來的請求
- **WHEN** 另一個網站的網頁對本機的伺服器送出決定
- **THEN** 伺服器拒絕，不寫入任何決定

#### Scenario: 檔案含程式
- **WHEN** 檔名、文字或 SVG 含有 script
- **THEN** 瀏覽器不執行它
