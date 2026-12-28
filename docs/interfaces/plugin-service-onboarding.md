# Plugin 服務接入指南

| | |
|---|---|
| 狀態 | 草稿（2026-12-09）。範本、註冊、呼叫、健康檢查、Dagster 排程已於 2026-12-10 實作 |
| 讀者 | pipeline 提供者：要把自己的 plugin 架成服務、註冊到平台，由平台排程呼叫與監控 |
| 依據 | 變更提案 `openspec/changes/host-plugin-services/`、`openspec/changes/run-on-dagster/`；`packages/kmp-sdk/`；`docs/architecture/responsibilities.md`、`threat-model.md` |

> **已實作（2026-12-10）。** 服務範本在 `packages/kmp-service`。註冊與呼叫在 `kmp_platform.services`。健康檢查與排程在 `packages/kmp-dagster`。一步步跑一次見 [`pipeline-provider-quickstart.md`](pipeline-provider-quickstart.md)。本文是完整的規則。標【提案，待確認】的規則已照提案實作，但需求方還沒確認，可能改。
>
> 要寫的是 **Compose**（產生成品的部件）時，另見 [`compose-guide-graphrag.md`](compose-guide-graphrag.md)：以平台實跑的 GraphRAG Compose 為例，說明四種型別的紀錄怎麼交、部件之間怎麼引用、交出去之前怎麼檢查。部件的規則是提案。平台端有最小版本：`kmp/compose.py` 的共用規則與 `artifact.publish_parts`。
>
> 本文標記：**【提案，待確認】** 為提案中需求方尚未確認的決定，可能改變；**【未定】** 為提案沒有定的事。其餘的規則出自提案中已定的部分或現行程式。

---

## 1. 這份指南在講什麼

知識管理平台把一個資料管理 project（以下簡稱 project）的文件，經過一連串階段（Extract 擷取、Densify 整理、Cluster 分群、Synthesize 綜合、Compose 組成）加工成可以查詢的知識。每個階段的實際工作由 **plugin** 完成：plugin 是一個 Python 函式，收到一批輸入資料、回傳一批輸出資料。

平台內建了一組 plugin。如果您想用自己的方法（例如換一個 OCR 引擎、用自己的 model 描述圖片、自訂 Compose 產生的成品），做法是：

1. 用平台的 SDK 寫一個 plugin；
2. 用平台提供的**範本**把它包成一個 HTTP 服務，在您自己的主機上執行；
3. 把服務的網址**註冊**到平台；
4. 平台的排程器（Dagster）在有待處理的資料時**呼叫**您的服務，把結果存回平台；
5. 平台定期**檢查**您的服務是否在線，並在 Dagster 的介面上顯示每次執行的狀態。

**平台不管您用什麼 model、什麼方法**，也看不到服務內部做了什麼；平台只負責呼叫、檢查回來的結果、存檔與監控。相對地，服務的可用性、您選用的 model 與它的費用、服務收到的內容如何保管，都由您負責（第 10 節）。

### 1.1 名詞

| 名詞 | 意思 |
|---|---|
| Record | 平台中每一筆資料的固定形狀：`id`、`type`、`payload`（內容）、`lineage`（出處）、`acl`（所屬 project 與 `classification` 標籤）、`version`、`state`。Plugin 只產出 `type`、`payload`、`support`（依據），其餘由平台填寫 |
| Type | Record 的種類，格式為 `<namespace>/<name>@<版本>`，例如 `core/node.ocr@0`。`core/` 保留給平台 |
| 處理單位 | 平台每次呼叫 plugin 時交給它的範圍：`document`（一份文件）、`group`（一個群組）或 `project`（整個 project） |
| Manifest | Plugin 的宣告檔 `manifest.yaml`：名稱、版本、階段、讀寫哪些 type 等 |
| 內建 plugin | 平台團隊撰寫、在平台程式內執行的 plugin（`plugins/` 下） |
| 服務型 plugin | 您用範本架成服務、註冊到平台的 plugin |
| Build id（建置識別碼） | 識別服務目前跑的是哪一份程式的字串（第 6 節） |
| `classification` | 原為每筆資料的機密等級（`A`、`B`、`C`、`property`）。D177（2026-12-09：平台不再處理機密等級，存取只靠 grant）之後暫定保留為 pipeline 提供者自填的標籤，平台不解讀（D177 解讀，待確認；另一選項是整個移除）。實作現況：程式仍計算，待後續移除或改為純標籤 |

### 1.2 整體流程

```
寫 plugin ──▶ 用範本啟動服務 ──▶ 註冊到平台 ──▶ 平台呼叫 POST /run ──▶ 平台檢查並存檔
 (第 3 節)      (第 4 節)          (第 7 節)        (第 5、8 節)           │
                                      ▲                                   ▼
                                      └──── 平台每 60 秒 GET /manifest（第 11 節）
```

---

## 2. 您需要準備什麼

- **一個資料管理 project**，且您是它的負責人。註冊時要指定服務屬於哪個 project。
- **一個 plugin 目錄**：`manifest.yaml`、匯出 `run` 的 `__init__.py`，可選的 `defaults.yaml`（第 3 節）。
- **一台平台連得到的主機**：Python 環境，安裝 `kmp-sdk` 與 `pyyaml`（範本只相依這兩個套件）。平台與您的主機之間的網路如何打通【未定】，請先與平台團隊確認。
- **服務要用的 model 或 OCR 端點與金鑰**（若 plugin 會呼叫）。這些由您自己申請與付費，不經平台。
- **決定兩個註冊參數**：單次呼叫的逾時秒數、服務名稱（第 7 節）。原提案的「服務可接收的最高機密等級」已由 D177 取消。

---

## 3. 步驟一：寫 plugin

Plugin 的寫法與內建 plugin 完全相同，同一個目錄既可以由平台內建執行，也可以用範本啟動成服務，**程式不需要修改**。

### 3.1 函式

```python
def run(ctx, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult: ...
```

| 參數 | 內容 |
|---|---|
| `inputs` | 這個處理單位的輸入 record（經審核疊加後的版本）。只含 manifest `input_types` 所列的 type |
| `prev` | 這個處理單位上一次執行的輸出；第一次為空 |
| `cfg` | 生效的設定：`defaults.yaml` 加上 project 的覆蓋 |
| `ctx` | 對外的唯一管道：`ctx.blob.read`、`ctx.blob.put`、`ctx.model.call`、`ctx.ocr.*`、`ctx.map`、`ctx.log`、`ctx.metric`（服務中的行為見第 4.2 節） |

回傳 `StageResult`（`kmp.plugin`）：`outputs`（`Draft` 的清單：`type`、`payload`、`support`）、`dropped`（沒有用到的輸入與理由）、`proposals`、`checks`（`level` 為 `error`、`warning`、`info`，加上 `code`、`target`、`detail`）、`metrics`。

規則（平台在提交前檢查，第 8 節）：

- 每筆輸出的 `support` 不可為空，且只能指向這次的輸入。
- 每筆輸入要嘛被某筆輸出的 `support` 引用，要嘛列在 `dropped` 並寫理由。
- `payload` 不得含位置資訊（頁碼、座標）；位置由 `support` 推得。
- 不要在兩次呼叫之間保存狀態，也不要自己開執行緒（用 `ctx.map`）。服務在您的環境中執行，平台無法強制這些，但違反時重跑的結果會不一致。

### 3.2 範例（合成）

以下是一個把圖片做 OCR 的 Extract plugin，改寫自內建的 `plugins/extract_ocr`。

`manifest.yaml`：

```yaml
name: teamdemo.extract.ocr_alt       # 全平台唯一；不要用 core. 開頭
version: 0.1.0
stage: extract                       # 不可為 acquire
input_types: ["core/node.picture@0"]
output_types: ["core/node.ocr@0"]
deterministic: true
models: ["demo-ocr-1.0"]             # 對服務只是宣告，平台不核對
unit_of_work: document
optional: true
config_schema:
  type: object
  additionalProperties: false
  properties:
    engine: {type: string}
```

`defaults.yaml`：

```yaml
engine: demo-ocr-1.0
```

`__init__.py`：

```python
from kmp.plugin import Draft, Dropped, StageResult


def run(ctx, inputs, prev, cfg):
    out, dropped = [], []
    for n in inputs:
        p = n["payload"]
        if not p.get("asset"):
            dropped.append(Dropped(n["id"], "沒有影像"))
            continue
        lines = ctx.ocr.read(cfg["engine"], ctx.blob.read(p["asset"]), p["media_type"])
        out.append(Draft("core/node.ocr@0",
                         {"origin": "ocr", "target": n["id"], "target_type": "picture",
                          "lines": lines, "text": "\n".join(l["text"] for l in lines)},
                         [{"id": n["id"], "rev": n["version"]["rev"]}]))
    return StageResult(outputs=out, dropped=dropped)
```

`core/` 開頭的 type 的 payload 由平台依 SDK 附的 schema 驗證（`kmp.types`）；`origin` 為 `ocr` 或 `model` 時，回應的 `models` 不可為空（第 5.2 節）。

---

## 4. 步驟二：用範本啟動服務

### 4.1 啟動

```
python -m kmp_service ./teamdemo_extract_ocr_alt --port 8080
```

| 環境變數 | 用途 | 預設 |
|---|---|---|
| `KMP_SVC_BUILD` | Build id（第 6 節）。以映像檔部署時請填映像的 digest | plugin 目錄內所有檔案內容雜湊的前 12 碼 |
| `KMP_SVC_MODEL_URL` | `ctx.model.call` 送往的 OpenAI 相容端點（`/v1/chat/completions`） | 無；未設定時呼叫即丟出例外 |
| `KMP_SVC_MODEL_KEY` | 呼叫上述端點時帶的金鑰 | 無 |
| `KMP_SVC_OCR_URL` | `ctx.ocr.read`、`table`、`document` 送往的端點（`/ocr`、`/table`、`/document`，形狀與平台現用的 OCR 服務相同） | 無；未設定時呼叫即丟出例外 |
| `KMP_WORKERS` | `ctx.map` 的執行緒數上限 | 4 |

範本以 Python 標準函式庫的 `ThreadingHTTPServer` 提供 HTTP，不需要網頁框架。

### 4.2 範本中的 `ctx`

| Handle | 在服務中的行為 |
|---|---|
| `blob.read(name)` | 只能讀這次請求 `blobs` 中帶來的檔案；讀其他名稱丟出 `PermissionError`（比內建 plugin 嚴格） |
| `blob.put(data, media_type)` | 以 `assets/<sha256>` 命名，放進回應的 `blobs`，回傳這個名稱供 payload 的 `asset` 使用 |
| `model.call`、`ocr.*` | 送往上表的端點，並自動記下用到的 model 或引擎，放進回應的 `models`。範本不快取、不重試、不檢查 manifest 的 `models` |
| `map` | 執行緒池，上限 `KMP_WORKERS`；結果依項目順序回傳 |
| `log`、`metric` | 空實作 |

`model.call` 與 `ocr.*` 只是預設做法，讓現有 plugin 不改程式就能跑。您要用其他方法時可以自行修改範本，平台不管；但修改後平台看不出您用的是哪一版範本（第 12 節）。

---

## 5. 協定

平台與服務之間只有兩個端點。一次請求帶齊這個處理單位需要的所有資料，服務**不回呼平台**，也不需要任何平台的憑證。

### 5.1 `GET /manifest`

註冊時、每次健康檢查時呼叫。

```jsonc
// 200
{ "manifest": { /* manifest.yaml 的內容 */ },
  "defaults": { /* defaults.yaml 的內容，沒有時為 {} */ },
  "build":    "3f2a9c1e0b7d" }
```

### 5.2 `POST /run`

每個處理單位呼叫一次。

**請求**

| 欄位 | 內容 |
|---|---|
| `inputs` | `run()` 的 `inputs`：完整的 record |
| `prev` | `run()` 的 `prev` |
| `cfg` | `run()` 的 `cfg` |
| `blobs` | `{名稱: base64}`：輸入中每筆來源文件 record 的原始檔（名稱為該 record 的 id），以及每筆輸入 payload 的 `asset` 所指的檔案（名稱即 `asset` 的值） |

請求不帶 project 名稱欄位、處理單位 id、請求 id 或任何憑證。但請注意 `inputs` 中每筆 record 的 `acl.project` 本身就寫著所屬的 project。

**成功的回應（200）**

| 欄位 | 內容 |
|---|---|
| `version` | manifest 的 `version`，平台比對 |
| `build` | 目前的 build id，平台比對 |
| `outputs`、`dropped`、`proposals`、`checks`、`metrics` | `StageResult` 的五個欄位 |
| `models` | 這次實際用到的 model 與 OCR 引擎（範本自動填）。平台不核對 |
| `blobs` | `{"assets/<sha256>": base64}`：`ctx.blob.put` 新存的檔案 |

**Plugin 丟出例外時（500）**

```json
{ "error": "ValueError", "detail": "訊息，最多 500 字" }
```

### 5.3 範例（合成）

請求：

```json
{
  "inputs": [{
    "id": "v_0a1b2c3d/n-5e6f7a8b",
    "type": "core/node.picture@0",
    "payload": {"origin": "native", "asset": "assets/9f86d081884c7d65", "media_type": "image/png", "alt": ""},
    "lineage": {
      "support": [{"id": "v_0a1b2c3d", "rev": 1, "locator": {"page": 3, "kind": "slide", "region": [0.10, 0.20, 0.60, 0.50]}}],
      "inputs_fp": "3b1f…",
      "locators": [{"source": "v_0a1b2c3d", "page": 3, "kind": "slide", "region": [0.10, 0.20, 0.60, 0.50]}]
    },
    "acl": {"project": "dp_demo", "classification": "C"},
    "version": {"rev": 1, "at": "2026-12-09T10:00:00+08:00",
                "producer": {"plugin": "core.extract.pptx", "plugin_version": "0.9.0"}, "fingerprint": "sha256:1111…"},
    "state": "active",
    "review": "auto-passed"
  }],
  "prev": [],
  "cfg": {"engine": "demo-ocr-1.0"},
  "blobs": {"assets/9f86d081884c7d65": "iVBORw0KGgo…"}
}
```

回應：

```json
{
  "version": "0.1.0",
  "build": "3f2a9c1e0b7d",
  "outputs": [{
    "type": "core/node.ocr@0",
    "payload": {"origin": "ocr", "target": "v_0a1b2c3d/n-5e6f7a8b", "target_type": "picture",
                "lines": [{"text": "良率 98.2%", "bbox": [0.05, 0.10, 0.40, 0.18], "confidence": 0.97}],
                "text": "良率 98.2%"},
    "support": [{"id": "v_0a1b2c3d/n-5e6f7a8b", "rev": 1}]
  }],
  "dropped": [],
  "proposals": [],
  "checks": [],
  "metrics": {},
  "models": ["demo-ocr-1.0"],
  "blobs": {}
}
```

輸出的 `id`、`acl`（含 `classification`）、`lineage.inputs_fp`、`lineage.locators`、`version` 由平台在收到回應後計算並填寫，服務無法設定。

---

## 6. 版本與 build id

- **Build id** 的來源：`KMP_SVC_BUILD`；沒有設定時為 plugin 目錄內所有檔案（依相對路徑排序）內容雜湊的前 12 碼。只能含英數、`-`、`.`。
- 目錄雜湊看不到相依套件的升級。以映像檔部署時，請把映像的 digest 填進 `KMP_SVC_BUILD`；換了程式卻沒換 build id，平台會以為舊輸出仍然有效。
- 平台把服務的版本記為 `<manifest.version>+<build>`，例如 `0.1.0+3f2a9c1e0b7d`。每筆輸出的 `producer.plugin_version` 記的就是這個字串，可以追溯是哪一份程式產生的。

**什麼時候會觸發重跑**

| 您做了什麼 | 平台的反應 |
|---|---|
| 換了程式（build id 改變），manifest 與 defaults 沒變 | 下一次健康檢查看到新 build，自動更新註冊；這個 plugin 的**所有處理單位**重新待處理，下游跟著重跑。只改註解也一樣 |
| 改了 manifest 的 `version`，其他沒變 | 同上 |
| 改了 manifest 其他欄位（type、階段、設定 schema 等）或 `defaults.yaml` | 健康檢查標為 `changed`，平台**停止呼叫**，要您重新註冊 |
| Project 改了這個 plugin 的設定 | 受影響的處理單位重新待處理 |
| 輸入的資料變了 | 該處理單位重新待處理 |
| 呼叫途中換了 build（回應的 version 或 build 與註冊的不同） | 這次的輸出不存、該單位記為失敗（`build_mismatch`），平台立刻做一次健康檢查；若 build 真的換了，該單位自動重新待處理 |

平台以「輸入指紋」判斷是否待處理：它包含 plugin 的版本字串、生效設定的雜湊與每筆輸入的指紋。指紋相同且上次已成功時不再呼叫。

---

## 7. 步驟三：註冊

### 7.1 要提供什麼

| 項目 | 說明 |
|---|---|
| 服務網址 | 平台呼叫的 base URL |
| 所屬 project | 註冊這個服務的資料管理 project |
| 逾時秒數（`timeout`） | 單次 `POST /run` 最多等多久；預設 600 秒 |
| 執行者（`by`） | 記錄是誰註冊的 |

註冊指令是 `python -m kmp_dagster register <url> --project … [--timeout …]`（原提案的 `--max-classification` 已由 D177 取消），移除為 `python -m kmp_dagster remove <name>`。指令需要平台資料庫的連線設定，所以實際上由誰執行【未定】；威脅模型建議由平台團隊代為執行，並在執行前確認申請人是該 project 的負責人。註冊成功後平台會重新載入 Dagster 的定義，服務才會出現在 Dagster 上並開始被呼叫。2026-12-10 實測：重新載入後 asset 清單多出該服務，移除後消失（[`pipeline-provider-quickstart.md`](pipeline-provider-quickstart.md) 2.3）。

### 7.2 註冊時平台檢查什麼

不通過時註冊被拒絕，什麼都不會改變。

- `GET /manifest` 要回 200；回 3xx 轉址時拒絕（平台不跟隨轉址）。
- 網址的主機與埠不得與平台自己的端點相同（model gateway、OCR、embedding、PostgreSQL、MinIO、Milvus、Dagster 的介面）。
- Manifest 通過與內建 plugin 相同的檢查：設定與 `config_schema` 相符、同階段的 plugin 之間不因 type 形成循環、階段內部 type 的規則。
- `stage` 不得為 `acquire`（上傳由平台進行）。
- 名稱不得與內建 plugin 相同；名稱中的 `.` 換成 `_` 後不得與其他 plugin 相同（Dagster 的名稱只允許英數與底線）。
- `build` 只含英數、`-`、`.`。

### 7.3 名稱、更新與移除

- **名稱全平台唯一。** 其他 project 已註冊的名稱，您不能再用（`name_taken`），不論對方的服務是否在線。
- **同一個 project 以同一個名稱再註冊就是更新。** 但若已有**其他 project 啟用**了您的服務，更新時**換網址**會被拒絕（`consent_required`，錯誤會列出已啟用的 project）：那些 project 同意的是原來的網址。網址不變的更新照常進行。要換網址，請先請那些 project 關閉，或移除服務後重新註冊。
- **移除**時，平台在同一個交易內：讓這個服務在所有 project 的輸出不再是現行輸出（下游隨之重算）、把這個名稱從每個 project 的設定中刪除、刪除註冊。之後同名服務重新註冊時，其他 project 一律從「未啟用」開始。已發佈的 artifact 版本不可變，要等該 project 重新發佈才不含這些內容。

### 7.4 在哪些 project 執行【提案，待確認】

- 服務只在**註冊它的 project** 預設啟用。
- 其他 project 要由自己的設定明確啟用（`{<服務名稱>: {enabled: true}}`），設定的每次修改都會記下修改者與時間。沒有啟用的 project 的內容不會送到您的服務。
- 其他 project 啟用您的服務時，平台**不會通知您**。
- **送不送由內容所屬 project 決定，平台不依等級擋。** D177（2026-12-09：平台不再處理機密等級，存取只靠 grant）之後，平台不再依機密等級判斷內容能否送到您的服務；某個 project 的內容會不會送來，只看該 project 有沒有啟用您的服務。規劃者建議：由該 project 的 pipeline 提供者在啟用時決定（待需求方確認，見 `design-notes.html` 第 12 節「D177 後續：送往服務與外部 model 的把關」）。
- 每筆 `inputs` 與 `prev` 都是完整 record、帶 `acl.project`。服務若需要依 project 分開處理或保存，做得到；平台不強制。

---

## 8. 平台會檢查什麼

除了註冊時的檢查（7.2），每次呼叫前後平台都會檢查。「提案」欄為「是」者是專為服務型 plugin 新增的檢查，2026-12-10 已實作。「否」者內建 plugin 本來就有。

| 檢查 | 時機 | 不通過時 | 提案 |
|---|---|---|---|
| 不跟隨轉址 | 每次呼叫 | `POST /run` 回 3xx 記為失敗（`unexpected_status`） | 是 |
| 回應大小上限 64 MB（暫定，量測後調整） | 讀回應時 | 讀到上限即停止，記為失敗（`response_too_large`） | 是 |
| 回應的 `version`、`build` 與註冊的相同 | 收到回應時 | 不存，記為失敗（`build_mismatch`），立刻健康檢查 | 是 |
| 回應中被輸出引用的 blob，名稱與內容的 sha256 相符；未被引用的 blob 不存 | 收到回應時 | 名稱不符：這次輸出全部不存，記為失敗（`blob_name_mismatch`）；未被引用的直接丟棄 | 是 |
| 輸出的 type 在 manifest 的 `output_types` 內 | 提交前 | 該筆不存，記 error `undeclared_output_type`，其他輸出照常 | 是 |
| `support` 的 `within` 落在上游 record 的範圍內 | 提交前 | 移除該筆 support，記 warning `within_out_of_range`；移除後沒有 support 則該筆不存（`empty_support`） | 是 |
| `support` 不為空、只指向本次輸入 | 提交前 | 移除不合法的引用並記 warning；沒有 support 則為 error | 否 |
| 每筆輸入都被引用或列在 `dropped` | 提交前 | 記錄問題 | 否 |
| `core/` type 的 payload 符合 schema | 提交前 | 該筆記 error、不存 | 否 |
| `origin` 為 `ocr`、`model` 時 `models` 不為空；`native` 必須指向來源文件 | 提交前 | 記 `origin_mismatch` | 否 |

依設計，warning 會讓該筆資料的審核狀態成為 `flagged`，送人工審核。審核還沒實作。現行程式發佈時一律寫 `auto-passed`（`kmp_platform/artifact.py`）。人工校驗平台由另一個團隊開發（D234）。`classification`、id、出處由平台計算，服務無法改寫。

平台**不**檢查：內容是否正確（由 project 的審核把關）、`models` 是否屬實、服務內部把內容送去哪裡。

---

## 9. 失敗與逾時

| 情況 | 處理單位 | 之後 |
|---|---|---|
| 200 且檢查通過 | 成功，輸出存檔 | — |
| 500（plugin 丟出例外） | 失敗，check 的 code 為例外類別，detail 為訊息 | 同樣輸入不再自動執行 |
| 有回應但無效：502–504 以外的非 200（含 3xx）、無法解析、超過大小上限、blob 名稱不符 | 失敗，code 依序為 `unexpected_status`、`bad_response`、`response_too_large`、`blob_name_mismatch` | 同上 |
| version 或 build 不符 | 失敗（`build_mismatch`） | 若 build 確實換了，自動重新待處理 |
| **連不上**：連線被拒、連線逾時、回應讀完前中斷、502、504、其他的 503 | **不存、不算失敗**，仍為待處理；平台把服務標為 `down` | 下一次健康檢查連得上時（狀態由 `down` 變回 `up`），平台自動再送一次。**同一單位、同樣輸入斷線滿 3 次**後，平台不再自動送，要由人在 Dagster 介面重跑。單位仍是待處理，不記為失敗。補完之前，受影響的成品不能發佈（D253） |
| **太慢**：連得上，但超過註冊的 `timeout`（預設 600 秒） | **不存、不算失敗**，仍為待處理。服務仍是 `up`，其他單位照常送 | 平台在第 1 次之後等 10 分鐘、第 2 次之後等 60 分鐘再送。滿 3 次後由人重跑。同樣擋住發佈（D255、D256） |
| **您用的 model 或 OCR 斷線**：回 503，本文是 `{"error": "ServiceUnavailable"}` | 同上 | 同上 |

「同樣輸入不再自動執行」的單位，要等輸入指紋改變（您換了 build、改了設定或輸入變了）才會重跑，或由人在 Dagster 介面上手動重跑。誰去按重跑只能靠約定。

**您該怎麼做**

- 讓服務能在主機重開機或崩潰後自動重啟；連不上的單位會在恢復後自動補跑。
- 修好 bug 後換 build id（沒設 `KMP_SVC_BUILD` 時改程式就會自動換），失敗的單位會自動重跑。
- 若某份文件每次都讓服務崩潰，平台在第 3 次後不再自動送出，也不發佈受影響的成品。請修好後換 build，平台會自動重跑。來不及修時，請 data project 的負責人選一個：用修好的檔取代那份文件、還原它的舊版、關閉選用的 plugin、移除服務。
- 沒有修好的檔時，data project 的負責人也可以移除那份文件：`pipeline.remove(<project>, <來源id>)`。它只停用，不刪除，可以還原（D254）。
- 經範本的 `ctx.model` 與 `ctx.ocr` 呼叫的服務斷線時，範本自動回 503。逾時、連不上、429、5xx 算斷線。其他 4xx 仍回 500，單位記為失敗。範本不核對 OCR 服務的引擎名稱：引擎不符時 `ctx.ocr` 丟出 `HTTPError`（400），您的 plugin 不要把它當成單張圖的問題而略過。
- 自己呼叫 model 時，範本不知道原因，會回 500。要讓平台保留等待，請讓 `/run` 回 503，本文是 `{"error": "ServiceUnavailable"}`。回 503 但沒有這個本文時，平台把服務標為 `down`，在下一次健康檢查之前不送任何單位。
- 之前的範本一律回 500。要更新範本，這項規則才適用。
- 平台放棄等待時，不會通知您的服務停止計算。再送時，服務可能同時算同一份輸入兩次。
- 範本呼叫 model 最多等 600 秒。註冊的 `timeout` 不大於它時，model 沒有回應會顯示成服務「太慢」。
- 處理時間長的服務，註冊時設較長的 `timeout`。重新註冊較長的 `timeout` 後，已滿 3 次的單位要由人重跑一次。平台不支援非同步呼叫（送出後輪詢）。
- 每個服務型執行在等待回應期間佔用平台全體共用的同時執行數（預設 2）的一格，最長為您的 `timeout`。一個單位最多自動送 3 次，所以最多占用 3 × `timeout`。服務掛住而不回應時，會拖慢所有 project。是否另設上限【提案，待確認】。

---

## 10. 責任分界

- **您（pipeline 提供者）負責**：服務的可用性、容量與重啟。Model 與 OCR 的選用、金鑰、費用。服務收到的內容如何保管，包括日誌（建議不記錄請求與輸出的內容）。Build id 誠實反映程式。輸出內容的正確性。Compose 如實回報依據（`support`）。
- **平台團隊負責**：檢查輸出符合契約（第 8 節）、健康檢查、範本與協定的維護。平台的執行紀錄只記 id、名稱、狀態、check code，不含內容。平台的撤回清除不到您那裡的副本。
- **雙方都負責**：事故通報。目前沒有通報管道，平台能做的是移除服務。逐項的分工見 [`responsibilities.md`](../architecture/responsibilities.md)。

---

## 11. 監控

- **健康檢查**：平台每 60 秒對每個已註冊的服務呼叫 `GET /manifest`，逾時 5 秒。結果：
  - 連不上或非 200 → `down`：不再送出新的執行；
  - manifest（版本以外）或 defaults 與註冊的不同 → `changed`：停止呼叫，需要重新註冊；
  - 只有版本或 build 不同 → 更新註冊，`up`；
  - 其餘 → `up`。
- **在哪裡看**：每個 plugin 在 Dagster 上是一個節點，可以看到每個處理單位的狀態、只重跑一格【提案，待確認】。不在線或 `changed` 的服務列在健康檢查 sensor 的紀錄中。**沒有告警**：沒有人去看就不會被發現。您是否能使用 Dagster 的介面【未定】。
- **觸發**：Dagster 的 sensor 依平台的待處理清單觸發執行（間隔預設 30 秒）。服務不是 `up` 時不觸發。
- 服務內部的監控（CPU、記憶體、model 錯誤率）由您自理。

---

## 12. 目前的限制與未決事項

以下照提案與威脅模型如實列出。請在決定把哪些內容送進服務之前讀完。

**安全**

1. **沒有身分驗證。** 平台不驗證回應真的來自您的服務；您的服務也無法確認請求真的來自平台。任何連得到您服務的人都能送 `POST /run`，以您的 model 金鑰替他做事，`GET /manifest` 也會交出您的 defaults（可能含提示詞）。在決定驗證方式之前，請用主機的網路設定只允許平台連入。
2. **沒有傳輸加密。** 平台與服務之間是明文 HTTP，請求中帶著文件內容。平台現有的 OCR 與 embedding 呼叫也是如此。公司對內網明文傳送文件內容的規範【未定】。
3. **沒有「負責人」的權限檢查。** 平台不知道誰是 project 的負責人，註冊、啟用都只記執行者，不檢查權限。在補上之前，建議由平台團隊代為註冊並人工確認申請人。
4. **內容送出後平台管不到。** 平台的撤回、安全性撤回清除不到服務端的副本；服務內部送往哪個 model、是否留存，平台看不到。是否接受服務留存內容【未定】，提案建議以「服務不留存請求與輸出」作為註冊條件，由您在註冊時聲明。
5. **其他 project 啟用您的服務時，內容會在服務內混放**（同一個行程、日誌、model 帳號）。這是否可以接受【未定】。
6. **註冊網址的防護有限。** 平台只拒絕自己的端點與轉址；指向其他內部服務或轉送代理的網址仍可註冊。

**運作**

7. **請求沒有大小上限。** 請求內嵌來源檔（以 base64），大小與檔案成正比；以 project 為單位的服務（例如 Compose）一次收到整個 project 的資料。實際大小尚未量測。
8. **協定沒有版本欄位。** 平台無法判斷您用的是哪一版範本，相容性只能靠約定。
9. **追溯只到 build。** `producer.model` 由服務自填，平台不核對；服務內沒有平台端的快取，強制重跑只是再呼叫一次。
10. **同時執行數共用**：全平台預設 2 格，服務型執行最多佔一格到逾時為止，每個單位最多 3 次（第 9 節）。
11. **不支援長時間的非同步呼叫**，只能加長逾時。
12. **註冊後出現在 Dagster** 靠重新載入定義。2026-12-10 在 `dagster dev` 下實測可行，其他部署方式未測。
13. **服務停掉但沒有移除時**，舊輸出一直是現行輸出，新文件一直待處理；何時由誰移除沒有規定。

**待需求方確認的決定**

- 內容流向：只在註冊的 project 預設啟用、其他 project 明確啟用（D158 的這部分仍待確認）。D158 的等級上限部分（超過上限不送）已由 D177 取消。
- 每個 plugin 在 Dagster 上一個節點（D159）。
- 服務取代內建 plugin 是否需要平台團隊審核（目前規則「換內建 plugin 須平台團隊審核」與「pipeline 提供者自行註冊服務」衝突）。
- 平台的 OCR 服務是否開放給服務直接呼叫，容量與紀錄由誰負責。
- 服務型執行是否另設同時執行數上限。
- 提案中由設計者決定的事項（協定一次帶齊、build 併入版本、連不上的處理、600 秒逾時的預設值、用 `GET /manifest` 當健康檢查、範本只用標準函式庫）仍待確認（D161）。

---

## 附錄：數字與規則的出處

| 規則 | 值 | 出處 |
|---|---|---|
| 協定兩個端點、一次帶齊、不回呼 | — | host-plugin-services design 1；D161（1） |
| 500 的 detail 長度 | 最多 500 字 | design 1 |
| 請求帶哪些 blob；服務內 `blob.read` 的範圍 | — | design 2；spec「服務範本」 |
| 只存被引用的 blob、重算 sha256 | — | design 2；spec「平台與服務之間的協定」 |
| Build id 的來源、字元、12 碼 | — | design 3 |
| 版本字串 `<version>+<build>` | — | design 3；D161（2） |
| `models` 自填不核對 | — | design 4；D157；D161（3） |
| 範本的指令、環境變數、`KMP_WORKERS` 預設 4 | — | design 5 |
| 回應大小上限 | 64 MB（暫定） | design 1、6；tasks 2.10 |
| 各種失敗的處理與 code | — | design 6；spec「逾時與錯誤」 |
| 連不上滿幾次算失敗 | 3 次 | design 6；D161 同日修正 |
| 逾時預設 | 600 秒 | design 7；D161（5） |
| 註冊欄位、檢查、名稱唯一、`consent_required`、移除 | — | design 8；spec 中註冊與啟用的 requirement |
| 預設只對註冊的 project 啟用 | — | design 8；D158（提案，待確認；等級上限部分已由 D177 取消） |
| 健康檢查的狀態 | `GET /manifest`，逾時 5 秒 | design 9；D161（6） |
| 健康檢查的頻率 | 60 秒 | run-on-dagster design 5 |
| Sensor 間隔 | 預設 30 秒 | run-on-dagster Risks |
| 註冊指令與重新載入 | — | run-on-dagster design 6 |
| 同時執行數 | `max_concurrent_runs: 2` | run-on-dagster design 9 |
| 輸出 type 與 `within` 的額外檢查 | — | design 11；threat-model T9、T10 |
| 責任表 | — | `docs/architecture/responsibilities.md` |
| 限制 1–6 | — | threat-model T1–T3、T5、T14、T15、T19；第 5 節 |
| 待確認的決定 | — | `design-notes.html` D158、D159、D161 與第 12 節「服務型 plugin 待需求方決定的事項」 |
