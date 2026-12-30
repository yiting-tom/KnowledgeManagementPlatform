## ADDED Requirements

### Requirement: 只讀 AAS metamodel V3 的 JSON
Extract SHALL 提供一個確定性的 plugin `core.extract.aas`，manifest 宣告 `formats: ["json"]`。它 SHALL 接受 V3.0、V3.1、V3.2 的 Environment，以及只有一個 Submodel、一個 AssetAdministrationShell 或一個 ConceptDescription 的檔。它 MUST NOT 呼叫 model，MUST NOT 連線。其他 JSON 與 Value-only 的寫法 SHALL 拒收 `json_not_aas`，說明 SHALL 寫「只支援 AAS 的 JSON」與下一步。V2 的結構 SHALL 拒收 `aas_v2_unsupported`。

#### Scenario: 普通的 JSON
- **WHEN** 上傳內容是 `{"name": "x"}` 的 `config.json`
- **THEN** 處理報告的狀態是 `failed`，說明含「只支援 AAS 的 JSON」

#### Scenario: Value-only 的寫法
- **WHEN** 檔案的內容是 `{"Nameplate": {"SerialNumber": "1"}}`
- **THEN** 拒收 `json_not_aas`，訊息不含檔案內容

### Requirement: 每個元素是一列
每個 SubmodelElement SHALL 在元素表有一列，帶資產、submodel、路徑、modelType、值、單位。`parent1`、`parent2`… 與 `idShort` 依序以「.」相連 SHALL 等於官方的 idShortPath。SubmodelElementList 的元素 SHALL 以位置命名。不認識的 modelType SHALL 仍有一列，並留 warning `unknown_model_type`。Blob 的內容 MUST NOT 輸出，SHALL 只寫大小與類型。

#### Scenario: 查一個屬性
- **WHEN** 發佈後以 MCP 的 `select` 查 `asset = P-101`、`idshort = RatedVoltage`
- **THEN** 得到 submodel、值 `400` 與單位 `V`

#### Scenario: 共用的 submodel
- **WHEN** 兩個 AAS 參照同一個 submodel
- **THEN** 元素只輸出一次，`asset` 欄列出兩個資產

### Requirement: 值照原字串
`value` SHALL 等於檔案的原字串，MUST NOT 經過 float。數字 SHALL 另存在 `number`。超出 bigint、INF、NaN 或不合 `valueType` 時，`number` SHALL 是空的。一格太長時 SHALL 分成數列，MUST NOT 截斷。

#### Scenario: 有尾零與前導零的值
- **WHEN** 兩個值是 `1.10` 與 `007`
- **THEN** `value` 是 `1.10` 與 `007`

### Requirement: 單位與定義取自語意，找不到就留空
單位與定義 SHALL 取自元素自己的資料規格，或 `semanticId` 指到的 ConceptDescription。只有 `unitId` 時 SHALL 取它指到的符號。找不到時 SHALL 留空並留 info `concept_missing`，MUST NOT 猜。全部語言的名稱、說明、定義 SHALL 寫進 `semantics` 表並標語言。相同的內容 SHALL 只寫一次。

#### Scenario: 概念不在檔內
- **WHEN** 屬性的 `semanticId` 指到檔內沒有的概念
- **THEN** `unit` 是空的，處理報告有 `concept_missing`

### Requirement: 大的 submodel 不逐列變成事實
頁上 SHALL 只有標題與資料清單，所以 Densify MUST NOT 為它呼叫 model。一般長度的屬性 MUST NOT 逐列變成事實。

#### Scenario: 一千個以上的屬性
- **WHEN** 一種 submodel 共有 2,000 個以上的元素
- **THEN** 這張表只有一筆表說明的事實

### Requirement: 太大的元素表分成數張
一張元素表估計超過 130 MB 時 SHALL 分成數張，因為 PostgreSQL 的一筆 jsonb 不能超過 268,435,455 位元組。每張 SHALL 自成一頁，欄位相同，表名以 `part001`、`part002`… 開頭。每一列 SHALL 只出現在一張。切點 SHALL 由內容決定，MUST NOT 由列號決定。總覽的 `submodels` 與 `assetSubmodels` 表 SHALL 以 `table` 欄寫每個 submodel 在哪一張，並留 info `table_split`。沒有分表時，輸出 MUST NOT 多出這一欄。

#### Scenario: 改一個 submodel
- **WHEN** 一份分成 8 張以上的檔，其中一個 submodel 多一個屬性
- **THEN** 最多兩張元素表的雜湊改變

#### Scenario: 一個很大的 submodel
- **WHEN** 只有一個 submodel，而且它超過一張表的大小
- **THEN** 它也分成數張，`table` 欄列出全部

### Requirement: 不安全或太大的檔拒收
重複的 key、NaN、Infinity、太深的巢狀、讀不出的編碼、不完整的 JSON SHALL 以固定的代碼拒收。超過元素、格數、文字量、表數、AAS 與 submodel 數量的上限時 SHALL 拒收，MUST NOT 截斷。訊息 MUST NOT 含檔案內容。

#### Scenario: 重複的 key
- **WHEN** 同一個物件有兩個 `id`
- **THEN** 拒收 `json_duplicate_key`

### Requirement: 檔內的順序不影響紀錄
內容相同、順序不同的檔 SHALL 得到相同的 payload。SubmodelElementList 的順序是內容的一部分，不在此限。

#### Scenario: 順序相反
- **WHEN** submodel、AAS、概念與元素的順序都反過來
- **THEN** 每筆紀錄的雜湊都不變
