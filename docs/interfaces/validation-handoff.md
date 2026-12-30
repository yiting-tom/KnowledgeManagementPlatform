# 與校驗平台的交接格式

| | |
|---|---|
| 狀態 | 草案 v1（2026-12-30）。需求方已同意「改源頭，再由平台更新後面」。欄位待校驗團隊確認 |
| 已實作 | 傳送方式是 HTTP API（D292）：讀取紀錄、第 4 節的 JSON 收件、檢查、套用、沿用、發佈。平台也附一個可以直接用的網頁。見 [`review-api.md`](review-api.md) |
| 還沒實作 | 第 2 節的套件檔案。API 直接提供同樣的欄位，所以不需要套件 |
| 讀者 | 校驗平台的開發者、平台開發者 |
| 決策 | `design-notes.html` D234（分工）、D281（改源頭）、D288（平台端的做法）。D288 取代 D233 的沿用規則。D291（審核政策）、D292（網頁與 API） |
| 相關 | [`../engineering/05-operate-and-test.md`](../engineering/05-operate-and-test.md) 4.4 節 |

草案 v0 讓人修改 Compose 之後的成品紀錄。v1 改成修改源頭的紀錄。原因：同一個錯會出現在多個部件，改成品要改多次。下次重跑時，同樣的錯會再出現。

## 1. 分工

| 誰 | 做什麼 |
|---|---|
| 我們的平台 | 交出可以校驗的紀錄、檢查決定、保存決定、重做後面的內容、判斷決定能不能沿用、publish |
| 校驗平台 | 顯示原檔與紀錄、收集人的決定、交回決定 |

流程：

1. pipeline 執行完，校驗平台用 API 讀取紀錄與原檔的畫面。
2. 人在校驗平台對照原檔，一頁一頁決定。
3. 校驗平台用 `POST /api/reviews` 交回決定。
4. 我們檢查決定。合格的才保存。
5. 我們再執行 pipeline。只有受影響的部分會重做。
6. 決定都用在成品之後，才能 publish。

例：OCR 把 35 讀成 53。人只改那一筆讀取的文字。平台重做由它產生的段落、事實與重點。

## 2. 我們交出的套件

**狀態：套件檔案未實作。** 用 API 取得相同的欄位：2.2 節是 `GET /api/pages/{source}/{page}` 的 `records` 與 `GET /api/topics`，2.3 節是 `GET /api/unconfirmed`。以下保留給需要檔案交接的情況。

一個套件對應一個資料管理 project 的一次執行結果。套件產生後不再修改。

### 2.1 `package.json`

| 欄位 | 內容 |
|---|---|
| `schema_version` | 交接格式的版本，現在是 `"1"` |
| `package_id` | 套件的唯一 id |
| `project` | 資料管理 project 的名稱 |
| `created_at` | 建立時間，ISO 8601，含時區 |
| `sources` | 來源檔案的清單，每個有 `id` 與 `filename` |
| `records_sha256` | `records.jsonl` 檔案內容的 SHA-256 |

### 2.2 `records.jsonl`

一行一筆可以由人決定的紀錄。內容是 pipeline 的原始結果，格式和平台內部相同。

| 欄位 | 內容 |
|---|---|
| `id` | 紀錄 id |
| `type` | 紀錄型別，見第 3 節 |
| `stage` | `extract`、`densify`、`cluster` 或 `synthesize` |
| `payload` | 紀錄內容 |
| `fingerprint` | 內容的指紋。交回決定時原樣帶回 |
| `classification` | 機密等級。校驗平台顯示紀錄前要依它控管 |
| `locators` | 原文位置：來源檔案、頁、頁上的區域、試算表的範圍 |
| `support` | 這筆紀錄依據哪些紀錄 |
| `decision` | 現在生效的決定。沒有時是 `null` |

`decision` 有 `target_id`、`action`、`value`、`reason`、`reviewer`、`at`。`target_id` 和這一筆的 `id` 不同時，表示決定是從舊紀錄沿用來的。

例：

```json
{"id": "v_0123456789ab/n-1a2b3c4d5e6f", "type": "core/node.text@0", "stage": "extract",
 "payload": {"origin": "native", "role": "body", "text": "EX-01 的壓力是 53 Pa"},
 "fingerprint": "sha256:…", "classification": "C",
 "locators": [{"source": "v_0123456789ab", "page": 3, "kind": "slide"}],
 "support": ["v_0123456789ab"], "decision": null}
```

### 2.3 `unconfirmed.jsonl`

檔案換新版或重跑之後，找不到剛好對應的舊決定列在這裡。**還有任何一筆時，平台拒絕 publish。**

| 欄位 | 內容 |
|---|---|
| `target_id`、`action`、`value`、`reason`、`reviewer`、`at` | 舊決定 |
| `type`、`stage` | 舊紀錄的型別與階段 |
| `source`、`filename` | 現在的來源檔案 |
| `candidates` | 內容相同的現行紀錄 id，可能是零筆或多筆 |

處理方法：

1. 決定仍然需要時，對新的紀錄提交一次。
2. 對舊的 `target_id` 提交 `approve`，表示不再沿用。
3. 舊的目標是人補上的內容時，改成重新補上，再對舊的 `target_id` 提交 `reject`。

## 3. 哪些紀錄可以改

| 人發現的錯 | 改哪一種紀錄 | `type` |
|---|---|---|
| 讀錯文字、表格、圖表或圖片文字 | 讀取的紀錄 | `core/node.*` |
| 原文讀對，事實寫錯 | 事實 | `core/unit.fact@0` |
| 分群錯誤 | 群 | `core/relation@0` |
| 只是重點寫得不好 | 知識 | `core/knowledge.*` |

整頁的紀錄與成品的紀錄由上面這些產生，所以不能直接改。提交時平台會拒絕，並列出要改哪些紀錄。

原則是改最早出錯的那一筆。只改事實時，原文的舊值仍會留在直接讀整頁的成品裡。

## 4. 校驗平台交回的決定

**狀態：已實作**，用 `POST /api/reviews` 送出。

一份 JSON：

| 欄位 | 內容 |
|---|---|
| `schema_version` | `"1"` |
| `review_id` | 這次校驗的唯一 id。同一個 `review_id` 重送時，我們只處理一次 |
| `package_id` | 對應的套件。選填。API 不使用它 |
| `decisions` | 對既有紀錄的決定 |
| `additions` | 補上漏讀的內容 |

### 4.1 `decisions`

| 欄位 | 必填 | 內容 |
|---|---|---|
| `target_id` | 是 | 紀錄 id |
| `fingerprint` | 是 | 從 `records.jsonl` 原樣帶回 |
| `action` | 是 | `approve`、`reject` 或 `correct` |
| `value` | `correct` 時必填 | 修改後的完整 `payload`，不是差異。其他動作不能帶 |
| `reason` | 是 | 原因 |
| `reviewer` | 是 | 校驗人的識別碼 |
| `seen_at` | 否 | 讀取時的 `decision.at`，沒有決定時是 `null`。之後有人做了新的決定時，平台拒絕這一筆。理由見 [`review-api.md`](review-api.md) 3.2 節 |

| `action` | 效果 |
|---|---|
| `approve` | 使用原始內容。也用來收回之前的 `reject` 或 `correct` |
| `reject` | 這筆紀錄不交給後面的階段 |
| `correct` | 後面的階段讀到 `value` |

同一筆紀錄有多個決定時，以最後一個為準。全部的決定都保留，不刪除。原始紀錄不改變。

### 4.2 `additions`

| 欄位 | 必填 | 內容 |
|---|---|---|
| `source` | 是 | 來源 id |
| `type` | 是 | `core/node.*` 其中一種 |
| `payload` | 是 | 補上的內容 |
| `locator` | 是 | 原文位置。`page` 必填，從 1 起算。試算表的表格還要有 `range`，例如 `A1:D9` |
| `reason`、`reviewer` | 是 | 和 4.1 相同 |

撤掉補上的內容時，對它的 id 提交 `reject`。

例：

```json
{"schema_version": "1", "review_id": "rv-001", "package_id": "pk-001",
 "decisions": [
   {"target_id": "v_0123456789ab/n-1a2b3c4d5e6f", "fingerprint": "sha256:…", "action": "correct",
    "value": {"origin": "native", "role": "body", "text": "EX-01 的壓力是 35 Pa"},
    "reason": "原檔是 35", "reviewer": "reviewer-01"}],
 "additions": [
   {"source": "v_0123456789ab", "type": "core/node.text@0",
    "payload": {"origin": "native", "role": "body", "text": "每週檢查一次"},
    "locator": {"page": 3}, "reason": "漏讀", "reviewer": "reviewer-01"}]}
```

## 5. 修改時要守的規則

- `value` 要符合該 `type` 的 schema。完整的 schema 在 `packages/kmp-sdk/src/kmp/types.py` 的 `SCHEMAS`。
- `id`、`type` 與 `origin` 不能改。
- 表格只要改 `cells[].text`。平台重算 `cells[].value` 與整張表的 `text`。平台算不出來時會拒絕，並說明要補什麼。
- 試算表的表格不能增減列與欄。漏讀的列用 `additions` 補上。
- 群的 `members` 只能減少。群的 `label` 在 project 內不能重複。
- 知識的 `topic` 不能改。它是群的 `label`，請改那個群。
- `value` 不能提到這筆紀錄原本沒有依據的其他紀錄。

## 6. 我們收件時的檢查

平台在寫入前檢查每一筆：

1. 紀錄存在，而且是現行的紀錄。
2. `fingerprint` 和現行的紀錄相同。不同時表示內容可能已經改變，請重新讀取。
3. 必填欄位齊全。
4. `value` 或 `payload` 符合第 5 節。

不合格的決定不會寫入。訊息會寫出原因與改法。

同一來源的其他紀錄可能抄了同一段文字，例如連接線兩端的文字。平台不改它們，只用警告列出，請人一併檢查。

平台逐筆收：合格的寫入，不合格的列在回覆的 `errors`。

```json
{"review_id": "rv-001", "accepted": 1,
 "errors": [{"target_id": "v_0123456789ab/n-1a2b3c4d5e6f", "code": "changed", "message": "fingerprint 和現行的原始紀錄不同。請重新讀取再提交"}],
 "warnings": []}
```

## 7. 沿用與 publish

檔案換新版或重跑之後：

| 情況 | 結果 |
|---|---|
| 新紀錄的 `type` 與原始內容相同，而且分得出是哪一筆 | 決定自動沿用 |
| 找不到，或分不出是哪一筆，舊決定是 `correct`、`reject` 或補上的內容 | 列在 `unconfirmed.jsonl`，要由人確認 |
| 找不到，舊決定是 `approve` | 新紀錄視為還沒有人看過，不擋 publish |

以下情況平台拒絕 publish，已 publish 的版本不變：

- 決定還沒有用在成品。
- 還有待確認的決定。
- 審核政策是 `all`，而有項目沒有人看過。

成品的每個項目帶有 `review`，值是 `human-reviewed` 或 `auto-passed`。一筆紀錄符合下列任一項時算看過：

- 有人對它本身提交過決定。
- 它的 `version.producer` 沒有 `model`，而且它依據的紀錄都看過。

例一：一個段落由兩段文字組成，人只看過一段。這個段落是 `auto-passed`。
例二：人看過原文，沒有看過 model 由它寫出的事實。這筆事實是 `auto-passed`。

**沒有人看過的內容能不能 publish，由資料提供者設定（D291）。** 每個 project 一個審核政策：

| 值 | 效果 |
|---|---|
| `none`（預設） | 可以 publish，標成 `auto-passed` |
| `all` | 只要有一個項目不是 `human-reviewed`，平台就拒絕整次 publish |

- 沿用的決定算看過。新版裡新的內容要再看一次。
- `review.unreviewed` 列出還要看的紀錄，附檔案與頁。每一條路只列最靠近成品的一筆，包含 model 寫的圖片描述、事實、群與知識。
- 列出的全部核准之後，就能 publish。有修改或退回時，重跑後要再列一次。
- 要看的筆數見 [`../engineering/07-measurements.md`](../engineering/07-measurements.md) 10.8 節。
- `review.submit_many` 一次收很多筆。合格的寫入，不合格的列在 `errors`。
- 處理報告由平台產生，不檢查。
- 還沒有做：依階段設定、`flagged`、`sample`。

## 8. 還沒定的事

需要校驗團隊確認：

1. API 的欄位夠不夠用。要不要另外提供第 2 節的檔案。
2. 來源文件的讀取權限。API 現在只用一個權杖，有權杖的人讀得到整個 project。
3. `reviewer` 用哪個識別碼。平台現在不驗證這個人的身分。
4. 一次送出的上限。現在是 20 MB，不限筆數。

已選的做法（D292，待校驗團隊確認）：用 API 傳送、逐筆收件、由 API 提供原檔的畫面。

需求方已決定（2026-12-30）：沒有人看過的內容要不要擋住 publish，由資料提供者設定。見第 7 節。
