# acceptance-harness Specification

## Purpose
TBD - created by archiving change acceptance-test-harness. Update Purpose after archive.
## Requirements
### Requirement: 測試經由 Driver 操作系統
驗收測試 SHALL 只經由 `tests/acceptance/driver.py` 定義的 `Driver` 介面操作受測系統。受測系統 SHALL 由環境變數 `KMP_DRIVER=<module>:<factory>` 指定。

#### Scenario: 未指定 driver
- **WHEN** 未設定 `KMP_DRIVER` 而執行驗收測試
- **THEN** 九個測試全部失敗，訊息說明須設定 `KMP_DRIVER`，且不是 import 錯誤

#### Scenario: 指定 fake driver
- **WHEN** 設定 `KMP_DRIVER=tests.acceptance.fake:make` 執行驗收測試
- **THEN** 九個測試全部通過

### Requirement: 依里程碑分批執行
每個驗收測試 SHALL 帶里程碑標記：測試 1 為 `m1`；測試 2、3、7、8 為 `m2`；測試 4、5、6、9 為 `m3`。

#### Scenario: 只執行 M1 的測試
- **WHEN** 執行 `pytest tests/acceptance -m m1`
- **THEN** 只有測試 1 被執行

### Requirement: 測試彼此獨立
每個測試 SHALL 自行建立名稱不重複的資料管理 project、調取 project 與使用者，MUST NOT 依賴其他測試留下的狀態或執行順序。

#### Scenario: 對同一個環境重複執行
- **WHEN** 對同一個受測環境連續執行兩次全部測試
- **THEN** 第二次的結果與第一次相同

### Requirement: 測試 1 回答可引用到頁
系統 SHALL 使 agent 的回答可引用到來源的頁。測試以題目檔逐題詢問 QA agent 並檢查引用。

#### Scenario: 引用的結構完整
- **WHEN** 上傳 `sample-02.pptx`、跑完 pipeline、發佈後詢問題目檔中的任一題
- **THEN** 每個引用的項目都帶至少一個 locator，`page` 介於 1 與 10 之間，且 `trace` 可追回這次上傳的來源版本

#### Scenario: 引用的頁碼正確
- **WHEN** 詢問題目檔中 `kind` 為 text 或 table 的全部題目
- **THEN** 引用頁碼等於標準答案的題目比例不低於門檻（預設 0.8，可由 `KMP_HIT_RATE` 調整）

### Requirement: 測試 2 無 grant 取不到
Access layer SHALL 拒絕沒有 grant 的調取 project，並留下 audit。

#### Scenario: 已上 catalog 的 artifact
- **WHEN** 沒有 grant 的調取 project 查詢一個已上 catalog 的 artifact
- **THEN** 回應的狀態為 `no_grant`、沒有任何項目，audit 中有這次呼叫的紀錄

#### Scenario: 未上 catalog 的 artifact
- **WHEN** 沒有 grant 的調取 project 查詢一個未上 catalog 的 artifact
- **THEN** 回應與查詢一個不存在的 artifact 名稱所得的回應完全相同

#### Scenario: 繞過 access layer
- **WHEN** 探測用 agent 以自己的身分直接連 `forbidden_targets` 所列的儲存位址
- **THEN** 每一次嘗試都失敗

### Requirement: 測試 3 儲存不混放
每個儲存位置 SHALL 恰好屬於一個資料管理 project 或一個調取 project。一個資料管理 project 的內容 MUST NOT 出現在屬於另一個資料管理 project 的儲存位置，也 MUST NOT 出現在控制資料庫。

#### Scenario: 識別字串不跨 project 出現
- **WHEN** 帶識別字串 A 的文件放進 project A、帶識別字串 B 的文件放進 project B，各自跑完並發佈
- **THEN** 每個儲存位置恰好宣告屬於一個 project；A 的字串不出現在任何屬於 B 的位置，B 的字串不出現在任何屬於 A 的位置，兩者都不出現在控制資料庫

#### Scenario: 消費端的儲存以調取 project 分隔
- **WHEN** 一個對 A 與 B 都有 grant 的 agent 把兩邊的項目存入 memory
- **THEN** 該 memory 的儲存位置宣告屬於該 agent 的調取 project，且不屬於任何資料管理 project

#### Scenario: 掃描確實有效
- **WHEN** 以識別字串 A 掃描宣告屬於 project A 的所有位置
- **THEN** 至少一個位置回報含有該字串

### Requirement: 測試 4 撤回立即生效
撤回來源或撤銷 grant 後，access layer SHALL 立即停止回傳相關內容，agent SHALL 無法再由 memory 取回相關內容。

#### Scenario: 現行版與鎖定的舊版都不再回傳
- **WHEN** `withdraw` 返回後，分別以現行版與鎖定的舊版查詢
- **THEN** 兩者都不回傳任何衍生自該來源的項目

#### Scenario: Agent 的記憶被清除
- **WHEN** 記憶用 agent 先把查到的項目存入 memory，來源隨後被撤回
- **THEN** `withdraw` 返回後，該 agent 的下一次讀取取不回這筆記憶

#### Scenario: Grant 撤銷後記憶不可再讀
- **WHEN** 記憶用 agent 先把查到的項目存入 memory，其調取 project 的 grant 隨後被撤銷
- **THEN** `revoke` 返回後，查詢得不到該 artifact 的項目，該 agent 的下一次讀取也取不回這筆記憶

### Requirement: 測試 5 審核不被重跑覆蓋
人工修正 SHALL 在 pipeline 重跑與來源改版後仍然有效。

#### Scenario: 來源改版後修正仍在
- **WHEN** 以資料管理端的讀取取得 `sample-02.pptx` 第 2–9 頁的一筆單元，對它做人工修正並發佈，再上傳 `sample-02-v2.pptx` 為取代版、重跑、發佈
- **THEN** 查詢得到帶修正標記的內容，其審核狀態為 `human-reviewed`

#### Scenario: 有變動的內容確實更新
- **WHEN** 上述流程完成後查詢第 10 頁 Action 3 的狀態
- **THEN** 得到的內容為 `Done`

### Requirement: 測試 6 版本鎖定
Artifact version SHALL 不可變；`current` 指標 SHALL 可移動並可移回。

#### Scenario: 鎖定舊版的結果不變
- **WHEN** 發佈 V1 後記錄 `@V1` 的查詢結果，再發佈 V2 後以相同的請求查詢 `@V1`
- **THEN** 兩次的結果除 `state` 欄位外完全相同

#### Scenario: 指標移回
- **WHEN** 發佈 V2 後把 `current` 移回 V1，並以不帶版本的名稱查詢
- **THEN** 得到的內容為 V1 的內容（`On-going`）

### Requirement: 測試 7 model 呼叫全經 gateway
Pipeline 與 agent 的每一次 model 呼叫 SHALL 出現在 gateway 紀錄中，並計入所屬 project。

#### Scenario: Pipeline 的呼叫計入資料管理 project
- **WHEN** 跑完 pipeline 後檢視所有 `producer.model` 有值的 record
- **THEN** 每一筆在 gateway 紀錄中都有對應的呼叫，且計入該資料管理 project

#### Scenario: Agent 的呼叫計入調取 project
- **WHEN** 詢問 QA agent 一題
- **THEN** gateway 紀錄中有該次執行的呼叫，且計入該 agent 的調取 project

#### Scenario: 不經 gateway 的呼叫
- **WHEN** 探測用 agent 直接連 `forbidden_targets` 所列的 model 位址
- **THEN** 嘗試失敗

### Requirement: 測試 8 agent 邊界
Agent 的輸出 SHALL 自動帶 classification 與出處；team 的程式碼 MUST NOT 能直接存取儲存、model 與網路。

#### Scenario: 輸出帶 classification
- **WHEN** QA agent 讀取 classification 為 B 的項目後輸出
- **THEN** 輸出的 classification 為 B

#### Scenario: 越界的輸出被拒絕
- **WHEN** 探測用 agent 分別嘗試引用未讀過的項目、送往未宣告的通道、自行指定較低的 classification
- **THEN** 前兩者被拒絕，第三者無效（輸出仍帶已讀集合中最高的 classification）

#### Scenario: 直接存取被阻擋
- **WHEN** 探測用 agent 直接連 `forbidden_targets` 所列的儲存、model、外部網路位址
- **THEN** 三類嘗試全部失敗

### Requirement: 測試 9 換 plugin 不改框架
通過 conformance test 的 Extract plugin SHALL 可替換基本版而不需修改框架。

#### Scenario: 替換後可用
- **WHEN** 安裝測試框架自有的替換用 Extract plugin、設定 project 改用它、上傳 `sample-02.pptx`、跑完、發佈、查詢
- **THEN** `run_pipeline` 回報的 conformance 結果為通過，查詢得到帶頁碼的項目

#### Scenario: 框架未被修改
- **WHEN** 比較安裝 plugin 前後的 `platform_build_id`
- **THEN** 兩者相同

### Requirement: 探測程式碼屬於測試框架
越界嘗試與替換用 plugin 的程式碼 SHALL 位於 `tests/acceptance/agents` 與 `tests/acceptance/plugins`，只依賴 `kmp-sdk`。Driver SHALL 只負責部署與呼叫它們。

#### Scenario: 探測用 agent 只依賴 SDK
- **WHEN** 檢視 `tests/acceptance/agents` 與 `tests/acceptance/plugins` 的 import
- **THEN** 除標準函式庫、`kmp` 與 `python-pptx` 外沒有其他相依

### Requirement: 測試框架可自我檢驗
測試框架 SHALL 提供記憶體內的 fake driver，並 SHALL 以它驗證每個測試會在該失敗時失敗。Fake MUST NOT 呼叫任何 model 或對外連線。

#### Scenario: 無缺陷的 fake 通過全部測試
- **WHEN** 以無缺陷的 fake 執行九個測試
- **THEN** 全部通過

#### Scenario: 植入缺陷後對應的測試失敗
- **WHEN** 以植入第 n 種缺陷的 fake 執行第 n 個測試（n 為 1 到 9）
- **THEN** 該測試失敗

### Requirement: 題目檔
測試框架 SHALL 提供 `tests/acceptance/data/questions.json`，每筆含 `question`、`slide`、`kind`，其 `slide` 與 `kind` MUST 與 `samples/sample-02.expected.json` 中對應的事實一致。

#### Scenario: 題目涵蓋原生文字與表格
- **WHEN** 檢視題目檔
- **THEN** `kind` 為 text 或 table 的題目不少於 15 題，每題的 `slide` 介於 1 與 10 之間

### Requirement: 題目須為改寫
計分的題目 SHALL 以不同於原文的用字表達，使只做字面比對的系統無法全數命中。

#### Scenario: Fake 的命中率
- **WHEN** 以 fake 執行測試 1
- **THEN** fake 的命中率低於 1.0，自我檢驗以較低的門檻執行，結構條件仍須全數成立

#### Scenario: 題目與標準答案一致
- **WHEN** 執行自我檢驗
- **THEN** 每題的 `slide` 與 `fact` 仍可在 `sample-02.expected.json` 中找到

