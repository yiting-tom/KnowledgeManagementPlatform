# 與校驗平台的交接格式

| | |
|---|---|
| 狀態 | 草案 v0（2026-12-25）。做法已由需求方同意。欄位待校驗團隊確認。**還沒實作** |
| 讀者 | 校驗平台的開發者、平台開發者 |
| 決策 | `design-notes.html` D233（沿用規則）、D234（分工與交接） |
| 相關 | [`../engineering/04-artifacts-and-mcp.md`](../engineering/04-artifacts-and-mcp.md) |

## 1. 分工

| 誰 | 做什麼 |
|---|---|
| 我們的平台 | 產生套件、保證每筆紀錄都屬於 meta type、保存歷次決定、判斷哪些決定可以沿用、檢查交回的結果、publish |
| 校驗平台 | 顯示紀錄與舊決定、收集人的決定、交回決定 |

校驗平台不必實作沿用規則。規則只有一份，在我們這邊。

流程：

1. pipeline 執行完，我們產生一個套件。
2. 校驗平台讀取套件，由 data provider 校驗。
3. 校驗平台交回一份校驗結果。
4. 我們檢查結果。檢查通過後才 publish。

## 2. 我們交出的套件

一個套件對應一個 artifact 的一個候選版本。套件產生後不再修改。套件有三個檔案。

### 2.1 `package.json`

| 欄位 | 內容 |
|---|---|
| `schema_version` | 交接格式的版本，現在是 `"0"` |
| `package_id` | 套件的唯一 id |
| `artifact` | artifact 名稱，`<project>/<名稱>` |
| `base_version` | 這次合併以哪個已 publish 的版本為底。新建 artifact 時是 `null` |
| `created_at` | 建立時間，ISO 8601，含時區 |
| `parts` | part 清單，每個 part 有 `name` 與 `type`（`retrieval`、`rdb`、`files`、`graph`） |
| `records_sha256` | `records.jsonl` 檔案內容的 SHA-256 |

### 2.2 `records.jsonl`

一行一筆紀錄：

| 欄位 | 內容 |
|---|---|
| `id` | 紀錄 id。內容與依據都相同時，id 才會相同 |
| `part` | 所屬的 part 名稱 |
| `type` | 紀錄型別，見第 5 節 |
| `payload` | 紀錄內容 |
| `classification` | 機密等級。校驗平台顯示紀錄前要依它控管 |
| `locators` | 原文位置：來源檔案與頁等資訊 |
| `lineage_ids` | 上游紀錄與來源的 id |
| `carry` | 沿用判斷，見第 3 節 |

例：

```json
{"id": "s1/compose-1a2b3c4d", "part": "insights", "type": "core/chunk@0",
 "payload": {"text": "設備 A 的上週平均值為 12.4 nm", "key": "k1"},
 "classification": "internal", "locators": [{"source": "s1", "page": 3}],
 "lineage_ids": ["s1/densify-5e6f7a8b", "s1"],
 "carry": {"status": "suggest", "why": "wording_only",
           "prior": {"record_id": "s1/compose-9c8d7e6f", "action": "approve", "record": null,
                     "reason": "", "reviewer": "reviewer-01", "decided_at": "2026-12-20T10:00:00+08:00"}}}
```

### 2.3 `unmatched.jsonl`

舊決定在這次的紀錄裡找不到對應時，列在這裡。每行是一筆舊決定，格式和 `carry.prior` 相同。人改過的紀錄若列在這裡，處理完之前不能 release。

## 3. 沿用判斷

`carry.status` 有三個值：

| `status` | 意思 | 校驗平台要做的事 |
|---|---|---|
| `auto` | 舊決定已自動套用 | 顯示為已決定。人可以改 |
| `suggest` | 有舊決定可參考 | 顯示舊決定，提供一鍵確認 |
| `review` | 要重新校驗 | 有 `prior` 時並排顯示。沒有 `prior` 時是新紀錄 |

判斷規則。由上往下，先符合的先用：

| `why` | 情況 | `status` |
|---|---|---|
| `new` | 沒有舊決定 | `review` |
| `same` | id 相同，舊決定是核准，依據都仍有效 | `auto` |
| `same_edited` | id 與上次的機器原文相同，舊決定是修改 | `auto`，套用人的修改 |
| `same_rejected` | id 相同，舊決定是退回 | `auto`，維持退回並列出 |
| `support_changed` | 依據被移除或被更正 | `review` |
| `ambiguous` | 有多筆舊紀錄可能對應 | `review` |
| `value_changed` | 數字、單位、否定或對象改變 | `review` |
| `edited_changed` | 舊決定是修改，機器原文這次改變 | `review`，並排顯示人的文字與新版本 |
| `like_rejected` | 和退回過的紀錄相似 | `suggest` |
| `support_added` | 文字相同，依據增加 | `suggest` |
| `wording_only` | 只改用字，依據相同 | `suggest` |
| `rewritten` | 文字與依據都改變 | `review` |

相似度只用來找對應的舊紀錄，不能用來自動核准。無法確定屬於哪一種情況時，用 `review`。

彙總型的紀錄（例如目錄與報告）在每次合併時都可能改變。它們通常會落在 `review`。要不要讓它們免校驗還沒定。

## 4. 校驗平台交回的結果

> **這一節可能會改。** 現在寫的是修改 compose 後的紀錄。2026-12-29 的方向是改源頭，再由平台重新產生後面的內容，見 `design-notes.html` 的 D281。

一份 JSON：

| 欄位 | 內容 |
|---|---|
| `schema_version` | `"0"` |
| `review_id` | 這次校驗的唯一 id。同一個 `review_id` 重送時，我們只處理一次 |
| `package_id` | 對應的套件 |
| `records_sha256` | 從 `package.json` 原樣帶回 |
| `decisions` | 決定的清單 |

每筆決定：

| 欄位 | 必填 | 內容 |
|---|---|---|
| `record_id` | 是 | 套件裡的紀錄 id |
| `part` | 是 | 套件裡的 part 名稱 |
| `action` | 是 | `approve`、`edit` 或 `reject` |
| `payload` | `edit` 時必填 | 修改後的完整 `payload`，不是差異 |
| `reason` | `edit`、`reject` 時必填 | 原因 |
| `reviewer` | 是 | 校驗人的識別碼 |
| `decided_at` | 是 | 決定時間，ISO 8601，含時區 |

例：

```json
{"schema_version": "0", "review_id": "rv-001", "package_id": "pk-001", "records_sha256": "…",
 "decisions": [
   {"record_id": "s1/compose-1a2b3c4d", "part": "insights", "action": "edit",
    "payload": {"text": "設備 A 的上週平均值為 12.5 nm", "key": "k1"},
    "reason": "原文是 12.5", "reviewer": "reviewer-01", "decided_at": "2026-12-25T10:00:00+08:00"}]}
```

沒有交回決定的紀錄：

- `carry.status` 是 `auto`：用舊決定。
- 其他：視為未校驗，不會 publish。

校驗平台不能新增紀錄。漏掉的知識要從來源文件或 pipeline 補。

## 5. 修改時要守的規則

修改後的紀錄仍要屬於原本的 meta type：

| meta type | 紀錄型別 | `payload` 必填 |
|---|---|---|
| `retrieval` | `core/chunk@0` | `text` |
| `rdb` | `core/row@0` | `table`、`values` |
| `files` | `core/file@0` | `path`、`media_type`，以及 `text` 或 `asset` 其中一個 |
| `graph` | `core/graph.node@0` | `key`、`kind` |
| `graph` | `core/graph.edge@0` | `from`、`to`、`kind` |

- `id`、`type` 與 `part` 不能改。
- `payload` 裡的 `key`、`refs`、`part`、`path`、`table`、`from`、`to` 不能改。其他紀錄用它們指過來，或平台用它們定位。
- 完整的 schema 在 `packages/kmp-sdk/src/kmp/types.py` 的 `CONTAINER_SCHEMAS`。

## 6. 我們收件時的檢查

任何一項不過，整份結果都不收，並回傳全部錯誤：

1. `package_id` 存在，`records_sha256` 相符。
2. 每個 `record_id` 與 `part` 都在套件裡，且最多一個決定。
3. 必填欄位齊全。
4. 修改後的 `payload` 符合第 5 節。
5. 要 publish 的紀錄，其 `refs` 指到的紀錄也要 publish。

graph 的 edge 是例外。端點沒有要 publish 時，我們移除這條 edge 並列在回覆裡，不算錯誤。

有一種情況只警告：人修改或退回了一筆事實，但引用同一事實的綜合知識仍是核准。校驗人要再看一次那筆綜合知識。

回覆：

```json
{"review_id": "rv-001", "accepted": false,
 "errors": [{"record_id": "s1/compose-1a2b3c4d", "code": "schema", "message": "缺少 text"}],
 "warnings": [], "dropped_edges": [], "held": 0}
```

`held` 是未校驗而沒有 publish 的筆數。

校驗期間若已有更新的版本 publish，我們不會整份退回。我們逐筆比對：id 仍相同的決定照用，其他的放進下一個套件。

## 7. 還沒定的事

需要校驗團隊確認：

1. 傳送方式：檔案（MinIO）或 API。
2. 校驗平台怎麼取得原文頁面供校驗人比對。這牽涉來源文件的讀取權限。
3. `reviewer` 用哪個識別碼。
4. 一個套件的筆數上限。

需要我們設計：

1. 人對成品紀錄的修改不會改到上游。下次合併時，Synthesize 仍會讀到修改前的事實。`support_changed` 會把受影響的知識送回校驗，但 model 的輸出可能重複同樣的錯。
2. 同一事實出現在多個 part 時，校驗人現在要改多次。
