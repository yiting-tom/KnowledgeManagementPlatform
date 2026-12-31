# 自己寫 plugin 並接上平台

- 這份文件回答：怎麼寫一個 plugin、架成服務、註冊到平台，直到 agent 查得到它產生的內容。
- 給誰讀：pipeline 提供者，也就是想用自己的方法處理文件的工程師。
- 先讀：[01-overview.md](01-overview.md)。要替換內建的一段時，另讀 [02-general-pipeline.md](02-general-pipeline.md) 第 13 節。

## 1. 先選作法

| 你的需求 | 作法 | 讀哪一節 |
|---|---|---|
| 換提示詞、門檻、關掉選用的 plugin | 只改設定，不寫程式 | [02 第 10 節](02-general-pipeline.md) |
| 用自己的程式、model 或主機 | **架成服務**。平台用 HTTP 呼叫它 | 第 2 到 9 節 |
| 換掉內建 pipeline 的一段 | 寫同一階段的 plugin，再關掉內建的 | 第 10 節 |
| 支援新的檔案格式 | 寫 Extract plugin | 第 11 節 |
| 已有自己的 pipeline，只要發佈它的輸出檔 | 寫一支直接讀檔的 Compose plugin | 第 9.7 節 |

plugin 的寫法只有一種。同一個目錄可以架成服務，也可以裝進平台的行程。裝進平台行程的 plugin 沒有隔離，所以由平台團隊審核（D176）。

```mermaid
flowchart LR
  A[寫 plugin] --> B[用範本啟動服務]
  B --> C[註冊]
  C --> D[Dagster 呼叫服務]
  D --> E[平台檢查並存下輸出]
  E --> F[publish、build、release]
  F --> G[agent 用 MCP 查]
```

本文的例子是一個 Compose plugin `myteam.compose.codes`。它列出文件裡的代號（EX-07、LT-24107），以及每個代號出現在哪份文件的哪一頁。它不呼叫 model，所以不需要 LLM 閘道。

### 1.1 先看一次完整的示範

repo 有一個不呼叫 model 的示範。它啟動三個服務、註冊、用 Dagster 執行、發佈，再用 MCP 查詢。

```bash
docker compose -f deploy/compose.yaml up -d
uv sync
uv run python samples/graphrag/e2e_service.py          # 執行一次。結束時停掉服務、移除註冊
uv run python samples/graphrag/e2e_service.py clean    # 刪掉示範的資料
```

要在 Dagster 介面看結果時，加 `keep`。服務與註冊會留著。看完要停掉印出的行程，並移除三個註冊。沒有移除時，`tests/test_services.py` 的 `test_service_dagster_publish_mcp` 會因 `name_taken` 失敗。

## 2. 準備

- 這個 repo 與 `uv`。平台的安裝見 [05-operate-and-test.md](05-operate-and-test.md)。
- 一台平台連得到的主機，用來執行你的服務。在自己的電腦試時，用同一台即可。
- plugin 要用的 model 或 OCR 服務。位址、金鑰與費用由你負責，不經過平台。

## 3. 寫 plugin

複製 `packages/kmp-service/example/`，改名成 `my_codes/`。目錄裡有三個檔。

### 3.1 `manifest.yaml`：宣告讀什麼、寫什麼

```yaml
name: myteam.compose.codes          # 全平台唯一。不要用 core. 開頭，也不能是 human
version: 0.1.0
stage: compose
input_types: ["core/unit.page@0"]   # 內建 Densify 的頁單元
output_types: ["core/graph.node@0", "core/row@0"]
deterministic: true
models: []
unit_of_work: project
config_schema:
  type: object
  additionalProperties: false
  properties:
    kinds: {type: object, additionalProperties: {type: string}}
```

| 欄位 | 必填 | 規則 |
|---|---|---|
| `name` | 是 | 英數、`.`、`_`、`-`。全平台不能重複。把 `.` 換成 `_` 後也不能和別的 plugin 相同 |
| `version` | 是 | 改變時，平台重跑這個 plugin |
| `stage` | 是 | `extract`、`densify`、`cluster`、`synthesize`、`compose` 之一 |
| `input_types`、`output_types` | 是 | 格式是 `<namespace>/<name>@<版本>`。`core/` 開頭的 type 由平台定義。平台依這兩欄排執行順序 |
| `deterministic` | 是 | 同樣的輸入是否得到同樣的輸出 |
| `models` | 是 | 會用到的 model 與 OCR 引擎。內建 plugin 只能呼叫這裡列的。服務型只是宣告，平台不核對 |
| `unit_of_work` | 是 | `document`：一份文件呼叫一次。`project`：整個 project 呼叫一次 |
| `config_schema` | 否 | 設定的 JSON Schema |
| `optional` | 否 | `true` 時，project 可以在設定關掉它。它失敗時也不擋下游 |
| `formats` | 否 | 只收這些副檔名（小寫、不含點）的來源檔。沒寫時不過濾。`document` 單位：其他檔整份不處理。`project` 單位：只過濾 `core/source@1`，不影響其他 type |
| `before` | 否 | 同階段的兩個 plugin 互讀時，列出排在自己後面的 plugin |
| `internal_types` | 否 | 只給同階段讀的輸出 type |
| `prompt_variables` | 否 | 提示詞可以用的變數 |
| `check_notes` | 否 | Cluster 用。check 代碼的說明，每句最多 200 字，會出現在處理報告。不能含文件內容 |

每個階段讀得到什麼：

- 平台把上一個有 plugin 的階段的輸出交給你，只挑 `input_types` 列的 type。
- 讀到 Cluster 或 Synthesize 的輸出時，也讀得到 Densify 的單元。
- 所以 Compose 讀得到單元、主題與知識，讀不到 Extract 的元素。
- `input_types` 寫了 `core/source@1` 時，任何階段都讀得到上傳的檔，不論中間裝了哪些 plugin（D295）。要寫完整的名稱。用萬用字元時，只有前面的階段都沒有 plugin 才讀得到。
- 也讀得到同階段其他 plugin 的輸出，讀不到自己的輸出。

### 3.2 `defaults.yaml`：設定的預設值（選填）

```yaml
kinds: {EX: tool, LT: lot, ALM: alarm}   # 代號的第一段 → 種類
```

### 3.3 `__init__.py`：只寫一個 `run`

```python
from kmp.compose import documents, mentions, where
from kmp.plugin import Draft, Dropped, StageResult


def run(ctx, inputs, prev, cfg):
    support = lambda r: {"id": r["id"], "rev": r["version"]["rev"]}
    pages, _, _ = documents(inputs)
    out, used = [], set()
    for key, m in mentions(pages, cfg["kinds"], {}).items():
        by_page = {r["id"]: r for r, _ in m["lines"]}          # 同一頁提到多次只算一次
        used |= by_page.keys()
        refs = []
        for r in by_page.values():
            source, page = where(r)
            row_key = f"{m['code']}/{source}/p{page}"
            refs.append({"part": "mentions", "key": row_key})
            out.append(Draft("core/row@0", {"table": "mentions", "key": row_key,
                                            "values": {"code": m["code"], "kind": m["kind"], "source": source, "page": page}},
                             [support(r)]))
        out.append(Draft("core/graph.node@0", {"key": key, "kind": m["kind"], "props": {"code": m["code"]}, "refs": refs},
                         [support(r) for r in by_page.values()]))
    return StageResult(outputs=out, dropped=[Dropped(r["id"], "這一頁沒有代號") for r in pages if r["id"] not in used])
```

| 參數 | 內容 |
|---|---|
| `inputs` | 這次的輸入紀錄。常用的欄位是 `id`、`version.rev`、`payload`、`lineage.locators`（來源與頁） |
| `prev` | 這個處理單位上一次的輸出。第一次是空的 |
| `cfg` | 生效的設定：`defaults.yaml` 加上 project 改過的值 |
| `ctx` | 呼叫外部服務與讀寫檔案的介面，見 3.4 |

平台交給 plugin 的 `inputs` 與 `prev` 已經合併人的決定（D288）。紀錄的結構不變，所以 plugin 不用處理。人補上的紀錄也在 `inputs` 裡，它的 `producer.plugin` 是 `human`。

`StageResult` 的欄位：

| 欄位 | 內容 |
|---|---|
| `outputs` | `Draft(type, payload, support)` 的清單 |
| `dropped` | 沒有用到的輸入與理由 |
| `checks` | `Check(level, code, target, detail)`。`level` 是 `error`、`warning`、`info` |
| `proposals`、`metrics` | 修改建議與統計數字。現在沒有程式使用它們 |

要遵守的規則：

1. 每筆輸出都要有 `support`，而且只能指到這次的輸入。平台用它算出處。
2. 每筆輸入要被引用，或列在 `dropped` 並寫理由。
3. payload 最上層不能有頁碼或座標（`page`、`bbox`、`region`、`shape_id`、`locator`）。
4. 內容出自 model 時，數字與代號要能在依據裡找到。平台目前不檢查這一項，由你的 plugin 自己核對。可以用 `kmp.reading.unsupported(句子, 依據文字)`。
5. 兩次呼叫之間不保存狀態。不要自己開執行緒，用 `ctx.map`。
6. 只能 import `kmp`、標準函式庫與你自己的套件，不能 import `kmp_platform`。

`id`、位置、`acl`、指紋與版本都由平台填寫。紀錄的完整欄位見 [06-data-model.md](06-data-model.md)。

### 3.4 `ctx` 提供什麼

| 介面 | 用途 | 在服務裡的行為 |
|---|---|---|
| `ctx.blob.read(名稱)` | 讀來源檔或圖片 | 只讀得到這次請求帶來的檔 |
| `ctx.blob.put(資料, media_type)` | 存一個檔，回傳名稱，放進 payload 的 `asset` | 平台只保存被輸出引用的檔 |
| `ctx.model.call(model, messages, **選項)` | 呼叫 LLM | 送到 `KMP_SVC_MODEL_URL`。不快取、不重試 |
| `ctx.ocr.read`、`table`、`document` | 讀字、讀表格、讀單頁 PDF | 送到 `KMP_SVC_OCR_URL` |
| `ctx.map(函式, 項目)` | 平行處理，結果照原順序 | 上限是 `KMP_WORKERS` |
| `ctx.embed` | 文字轉向量 | **服務範本沒有提供**。用 `getattr(ctx, "embed", None)` 判斷 |
| `ctx.log`、`ctx.metric` | 記錄 | 不做事 |

經 `ctx` 呼叫 model 時，範本把用到的 model 記進回應。自己用別的方法呼叫 model 時，`origin: model` 的輸出會因為沒有 model 紀錄而被拒絕。這時要修改範本，讓回應的 `models` 有值。

會呼叫 model 的 plugin，可以參考 `plugins/extract_ocr/`、`plugins/densify_facts/`。

## 4. 啟動服務

```bash
uv run python -m kmp_service my_codes --port 8091
curl -s http://127.0.0.1:8091/manifest
```

第二行回傳 manifest、設定的預設值與建置識別碼（節錄）：

```json
{"manifest": {"name": "myteam.compose.codes", "version": "0.1.0", "stage": "compose"}, "defaults": {"kinds": {"EX": "tool"}}, "build": "2faefc2b6fef"}
```

平台在另一台主機時，加 `--host 0.0.0.0`。把 `packages/kmp-sdk`、`packages/kmp-service` 與你的目錄帶到那台主機，在那裡 `uv sync`。

| 環境變數 | 用途 | 預設 |
|---|---|---|
| `KMP_SVC_BUILD` | 建置識別碼，只能用英數、`-`、`.`。以映像部署時填映像的 digest | 目錄內容雜湊的前 12 碼 |
| `KMP_SVC_MODEL_URL`、`KMP_SVC_MODEL_KEY` | OpenAI 相容的 LLM 位址與金鑰。位址不含 `/v1` | 無 |
| `KMP_SVC_OCR_URL` | OCR 服務位址 | 無 |
| `KMP_WORKERS` | `ctx.map` 的平行數 | 4 |

目錄的雜湊看不到相依套件升級。只升級套件時，要自己換 `KMP_SVC_BUILD`，否則平台以為舊輸出仍有效。

## 5. 平台和服務怎麼溝通

範本已經處理協定。只有要用別的語言寫服務，或要查問題時，才需要這一節。

### 5.1 兩個端點

```text
GET  /manifest → 200 {manifest, defaults, build}
POST /run      ← {inputs, prev, cfg, blobs}
               → 200 {version, build, outputs, dropped, proposals, checks, metrics, models, blobs}
               → 500 {error, detail}                         plugin 丟出例外
               → 503 {"error": "ServiceUnavailable", detail}  服務用的 model 或 OCR 斷線
```

- 一次請求帶齊全部資料。服務不回頭呼叫平台，也拿不到平台的金鑰。
- 請求的 `blobs` 是 `{名稱: base64}`。它包含輸入中的來源原檔，以及 payload 的 `asset` 指到的檔。
- 回應的 `blobs` 名稱是 `assets/<內容的 sha256>`。

### 5.2 一次呼叫的例子

請求（合成資料，節錄）：

```json
{
  "inputs": [{
    "id": "v_0a1b2c3d/u-5e6f7a8b", "type": "core/unit.page@0",
    "payload": {"text": "10/09 14:32 EX-07 觸發 ALM-2031"},
    "lineage": {"locators": [{"source": "v_0a1b2c3d", "page": 3, "kind": "slide"}]},
    "acl": {"project": "my-project", "classification": "C"},
    "version": {"rev": 1}, "state": "active"
  }],
  "prev": [], "cfg": {"kinds": {"EX": "tool", "ALM": "alarm"}}, "blobs": {}
}
```

回應（節錄）：

```json
{
  "version": "0.1.0", "build": "2faefc2b6fef",
  "outputs": [{
    "type": "core/row@0",
    "payload": {"table": "mentions", "key": "EX-07/v_0a1b2c3d/p3",
                "values": {"code": "EX-07", "kind": "tool", "source": "v_0a1b2c3d", "page": 3}},
    "support": [{"id": "v_0a1b2c3d/u-5e6f7a8b", "rev": 1}]
  }],
  "dropped": [], "proposals": [], "checks": [], "metrics": {}, "models": [], "blobs": {}
}
```

`values` 裡的 `page` 是表格的欄，不在 payload 最上層，所以可以用。

## 6. 註冊並執行

下列指令要能連到平台的資料庫。誰來執行註冊還沒有規定。

### 6.1 啟動 Dagster

```bash
export DAGSTER_HOME=$HOME/.kmp-dagster && mkdir -p $DAGSTER_HOME && cp deploy/dagster/dagster.yaml $DAGSTER_HOME/
export KMP_PLUGINS=extract_pptx,extract_blocks,densify_basic   # 要裝的內建 plugin
export KMP_DAGSTER_PROJECTS=my-project                         # 只看這個 project
uv run dagster dev -m kmp_dagster.definitions -p 3000
```

- `KMP_PLUGINS` 沒有設定時裝全部內建 plugin，那時需要 LLM 閘道。
- `run.py` 不載入已註冊的服務。服務型 plugin 要用 Dagster 執行。

### 6.2 建立 project 並註冊

另開一個終端機，設定同樣的環境變數：

```bash
uv run python -c "
from kmp_platform import control, storage
control.init()
storage.create_project(control.create_data_project('my-project', catalog_listed=False))"
uv run python -m kmp_dagster register http://127.0.0.1:8091 --project my-project --timeout 600
```

成功時印出 `已註冊 myteam.compose.codes`，並重新載入 Dagster。Dagster 的 Assets 頁多出 `compose/myteam_compose_codes`。`--timeout` 是一次呼叫最多等幾秒，預設 600。

註冊時平台檢查下列各項。任何一項不過，什麼都不改變。

| 訊息 | 原因 |
|---|---|
| 沒有這個 data project | project 還沒建立 |
| 服務位址與平台自己的端點相同 | 位址指到平台的資料庫、閘道或 Dagster |
| 連不上服務、`GET /manifest` 回其他狀態碼 | 服務沒啟動，或回轉址。平台不跟隨轉址 |
| `GET /manifest` 不合規 | manifest 少欄位、`stage` 是 `acquire`，或 `unit_of_work` 不支援 |
| `name_taken` | 別的 project 已經註冊這個名稱 |
| 與內建 plugin 同名 | 換一個名稱 |
| `consent_required` | 別的 project 已啟用這個服務，不能直接換位址 |

另外，設定要符合 `config_schema`，同階段的 plugin 不能互相形成循環。

### 6.3 上傳並執行

```bash
uv run python -c "
from kmp_platform import control, pipeline
control.init()
for name in ['sample-01.pptx', 'sample-02.pptx']:
    pipeline.upload('my-project', 'samples/' + name, classification='C', owner='my-team')"
uv run dagster sensor start kmp_trigger -m kmp_dagster.definitions
uv run dagster sensor start kmp_health -m kmp_dagster.definitions
```

- `kmp_trigger` 每 30 秒找出要做的工作。一個 plugin 對一個處理單位是一次執行。
- 在 Dagster 的 Runs 頁看結果。分割的名稱是 `<project>/<處理單位>`。
- 執行順序是 Extract、Densify，最後才呼叫你的 Compose。

看你的 plugin 產生的紀錄與問題：

```bash
uv run python -m kmp_platform.show my-project --plugin myteam.compose.codes
```

## 7. 平台怎麼對待回應

### 7.1 呼叫失敗

| 情況 | 平台怎麼做 |
|---|---|
| 連不上、中途斷線、502、504、其他的 503 | 不存，維持待處理。服務標為 `down`，恢復後自動再送 |
| 超過註冊的 `timeout` | 不存，維持待處理。服務仍是 `up`。10 分鐘後再送，第 2 次之後等 60 分鐘 |
| 503，本文是 `{"error": "ServiceUnavailable"}` | 同上 |
| 500（plugin 丟出例外） | 記為失敗，代碼是例外的類別名稱 |
| 其他狀態碼，包含轉址 | 失敗 `unexpected_status` |
| 本文不是 JSON，或形狀不對。例如 `support` 的 `locator` 沒有 `page` | 失敗 `bad_response` |
| 回應超過 64 MB | 失敗 `response_too_large` |
| 版本或建置識別碼和註冊的不同 | 失敗 `build_mismatch`，並立刻做一次健康檢查 |
| 檔案名稱和內容的雜湊不符 | 失敗 `blob_name_mismatch` |

- 前三種叫斷線，同一份輸入最多自動執行 3 次。之後由人在 Dagster 重跑。有斷線的單位時不能發佈受影響的 artifact（D253、D255、D256）。
- 失敗的單位不會自動重跑。換 build、改設定或輸入改變後才重跑。
- 自己呼叫 model 而遇到斷線時，請讓 `/run` 回 503 與上面的本文。不要讓它變成 500。
- 平台停止等待時不會通知服務。再送時，服務可能同時算同一份輸入兩次。
- 範本呼叫 model 最多等 600 秒。`--timeout` 不大於 600 時，model 沒有回應會顯示成服務太慢。

### 7.2 回應成功，但有些輸出不合格

| 檢查 | 不合格時 |
|---|---|
| type 在 `output_types` 裡 | 那一筆不存，error `undeclared_output_type` |
| `support` 的 `within` 在上游的範圍內 | 移除那筆依據，warning `within_out_of_range` |
| `support` 只指到這次的輸入 | 移除那筆依據，warning `support_not_in_inputs` |
| `support` 不是空的 | 那一筆不存，error `empty_support` |
| 共用 type 的 payload 符合 schema | 那一筆不存，error `payload_schema` |
| `origin` 屬實 | 那一筆不存，error `origin_mismatch` |
| 每筆輸入都有交代 | 記 warning `input_unaccounted` |

`within` 用來縮小依據的範圍，例如表格的一列：`{"id": …, "rev": 1, "within": {"range": "A4:E4"}}`。

`origin` 的規則：`native` 的依據要直接指到來源檔。`ocr` 與 `model` 要有用到的 model 或引擎。

## 8. 修改與更新

平台把服務的版本記成 `<version>+<build>`，例如 `0.1.0+2faefc2b6fef`。

| 你做了什麼 | 平台怎麼做 |
|---|---|
| 改程式，重新啟動服務 | 下次健康檢查看到新的 build。這個 plugin 的全部單位重跑，下游也重跑 |
| 改 manifest 的 `version` | 同上 |
| 改 manifest 的其他欄位或 `defaults.yaml` | 狀態變成 `changed`，停止呼叫。你要重新註冊 |
| project 改這個 plugin 的設定 | 受影響的單位重跑 |

- 重新註冊用同一個指令。名稱與 project 相同時就是更新。
- 要立刻檢查時執行 `uv run python -m kmp_dagster check myteam.compose.codes`。
- 要移除時執行 `uv run python -m kmp_dagster remove myteam.compose.codes`。它的輸出不再有效，下游會重算。各 project 的設定也刪掉這個名稱。已發佈的版本不變。

**其他 project 要用你的服務。** 服務預設只在註冊它的 project 執行（D158，提案）。其他 project 要明確啟用：

```python
pipeline.set_profile("other-project", {"myteam.compose.codes": {"enabled": True}}, by="other-team")
```

- 呼叫前要先載入 plugin 與服務，否則會回報「未安裝的 plugin」。用 `kmp_dagster.load_platform([<內建 plugin 的目錄名稱>])`。
- `set_profile` 每次存整份設定，所以要連同原有的設定一起寫。
- 不用時，從設定刪掉這一項。manifest 沒有 `optional: true` 時，不能寫 `enabled: False`。
- 啟用後，那個 project 的內容會送到你的服務。平台不會通知你。

## 9. 寫 Compose 並發佈

Compose 決定 agent 看得到什麼。先想 agent 會怎麼問，再選型別。

### 9.1 四種型別

| 資料像什麼 | 型別 | 紀錄 | 鍵 | agent 怎麼查 |
|---|---|---|---|---|
| 一段段文字 | `retrieval` | `core/chunk@0` | `key` | `search` |
| 有固定欄位的列 | `rdb` | `core/row@0` | `key` | `select`，不能 join |
| 一份份完整的檔 | `files` | `core/file@0` | `path` | `list`、`read` |
| 東西之間的關係 | `graph` | `core/graph.node@0`、`core/graph.edge@0` | 點的 `key` | `match`、`traverse` |

每種紀錄的 payload 範例見 [04-artifacts-and-mcp.md](04-artifacts-and-mcp.md) 第 3.2 節。欄位規則見 [06-data-model.md](06-data-model.md)。

最常犯錯的規則：

- **表格**：表名與欄名用小寫英文開頭，只含小寫英數與底線，最長 48 字。中文表頭用 `kmp.compose.column_names` 轉換，原表頭放 `labels`。同一欄的值型別要一致。表名不能是 `items`，欄名不能是 `rid`。
- **檔案**：`text` 與 `asset` 只能有一個。同一個 part 裡 `path` 不重複。
- **關係圖**：每條邊的兩端都要有點。邊不能帶 `refs`。`key` 要穩定，agent 會拿它來查。
- **同一個 key 可以有多筆點。** 平台不合併它們的屬性。

`kmp.compose` 有共用的工具：`where`（來源與頁）、`documents`（依文件排序）、`entities` 與 `mentions`（找代號）、`tables`（頁裡的表格）、`column_names`。

### 9.2 宣告 part

part 清單在發佈時傳入，不寫在 manifest：

```python
PARTS = [
    {"name": "codes",    "type": "graph", "composer": "myteam.compose.codes"},
    {"name": "mentions", "type": "rdb",   "composer": "myteam.compose.codes"},
]
```

- 名稱用小寫英文開頭，只含小寫英數與底線，最長 24 字。不能用 `okf_` 或 `rag_` 開頭。
- 一份 artifact 可以混用不同的 Compose。
- 同一個 Compose 輸出**兩個同型別的 part** 時，用 `label` 分開。紀錄的 payload 寫 `"part": "<label>"`。沒有 `label` 的 part 只收不帶 `part` 的紀錄。建議 `label` 與 part 名稱用同一個字。
- 紀錄的 `part` 對不到任何宣告時，它不會發佈，也沒有錯誤訊息。

### 9.3 part 之間的連結

payload 最上層寫 `refs`，指到同一份 artifact 裡的另一筆：

```json
{"key": "tool:EX-07", "kind": "tool", "props": {"code": "EX-07"}, "refs": [{"part": "mentions", "key": "EX-07/v_0a1b2c3d/p3"}]}
```

agent 用 `follow` 從代號走到它出現的每一列。

| 常見錯誤 | 結果 | 怎麼避免 |
|---|---|---|
| 指到不存在的鍵 | 整次發佈被拒，並列出每一個壞的引用 | 只對這次真的輸出的紀錄寫 `refs` |
| 指到別份 artifact 的 part | 同上 | 只能指同一份 artifact |
| 指到內建 `core.compose.chunks` 的段落 | 做不到，它的段落沒有鍵 | 要被指到的段落由你自己輸出 |
| 指到另一個 Compose 的輸出 | 對方的輸出改變時，下次發佈可能被拒 | 引用的兩端盡量由同一個 Compose 產生 |

### 9.4 先在本機檢查

- 用假的 `ctx` 直接呼叫 `run`，檢查輸出。`tests/test_graphrag.py` 是不需要任何服務的例子。
- `samples/graphrag/check_parts.py` 檢查 part 宣告、payload 與引用，只用標準函式庫。用法見 [samples/graphrag/README.md](../../samples/graphrag/README.md)。
- 平台在提交時不檢查這五種紀錄的 payload。它在發佈時才檢查，所以錯誤會晚出現。

### 9.5 發佈並查詢

目前沒有給自製 artifact 用的指令，要用 Python 呼叫：

```bash
uv run python -c "
from kmp_platform import artifact, control
control.init()
PARTS = [{'name': 'codes', 'type': 'graph', 'composer': 'myteam.compose.codes'},
         {'name': 'mentions', 'type': 'rdb', 'composer': 'myteam.compose.codes'}]
artifact.publish_parts('my-project', 'my-project/codes', PARTS)
version = artifact.build('my-project/codes')
print(artifact.release('my-project/codes', version, by='my-team'))"
```

1. `publish_parts` 檢查並存下內容。artifact 名稱要用 `<project>/` 開頭。
2. `build` 寫進儲存，並加上 OKF 頁與檢索段落。失敗時只要再執行 `build`。
3. `release` 之後 agent 才讀得到。要退回時，release 舊的版本。

之後用 MCP 查，連線方法見 [04-artifacts-and-mcp.md](04-artifacts-and-mcp.md) 第 2 節：

```text
match(artifact="my-project/codes", part="codes", kind="tool")
select(artifact="my-project/codes", part="mentions", table="mentions", where=[["code", "=", "EX-07"]])
```

文件更新後，等 Dagster 跑完，再執行同樣的三步。它們不在 Dagster 裡。

### 9.6 更大的例子：GraphRAG

`plugins/compose_graphrag/__init__.py` 用同樣的寫法做出四個 part，再加上內建的段落：

| part | 型別 | 內容 | `refs` |
|---|---|---|---|
| `entities` | graph | 代號、設定的詞與文件的點。邊是同一行或表格的同一列出現（`co_occurs`）、出現在文件（`mentioned_in`） | 指到 `attributes` 與 `sources` |
| `attributes` | rdb | 頁裡的表格列。表頭相同的併成一張表 | 無 |
| `communities` | retrieval | 提到兩個以上代號的頁，拼成一段摘要 | 指到 `entities` |
| `sources` | files | 每份文件一個 Markdown 檔 | 無 |
| `passages` | retrieval | 內建 `core.compose.chunks` 產生，一頁一段 | 無 |

代號從兩處找：頁文字與表格的列（0.2.0 起，D276）。列數很多的表在頁文字只留前段，所以只看頁文字會漏掉後面的列。

下列上限避免輸出過大。它們是暫定值，還沒有量過對檢索品質的影響：

| 上限 | 值 | 超過時 |
|---|---|---|
| 一行或一列用來建邊的代號 | 50 個 | 取前面的，記 warning `graph_pairs_truncated` |
| 一個點指到的表格列 | 200 列 | 取前面的，記 warning `graph_row_refs_truncated` |
| 一段摘要的代號 | 30,000 位元組 | 取前面的，記 warning `graph_community_truncated` |
| 摘要引用的標題與每一行 | 1,000 字 | 結尾加「…」 |

大表會讓圖變大。3,000 列的合成清單，節點由 140 個變成 3,341 個，邊由 301 條變成 10,540 條。平台加工的檢索段落由 233 段變成 3,448 段，每一段都要算向量。做加工版本約 34 秒，不含算向量。包含算向量時，另一組 3,000 列的資料要約 222 秒（[`07-measurements.md`](07-measurements.md) 10.2 節）。

代號的種類由 `defaults.yaml` 的 `kinds` 與 `terms` 決定。預設值是照示範資料寫的，換一批文件時要改。`compose_okf` 與 `compose_aas` 從頁文字與表格的列找代號（D286）。自己的 plugin 要讀表格的列時，呼叫 `mentions(..., rows=True)`。

agent 的查法是：`search` 找到摘要，`follow` 到代號，`traverse` 找相關的代號，再 `follow` 到表格列。

一個代號合成一筆點，還是每份文件各一筆？兩種都可以。預定的撤回規則是：任何一份依據被撤回，整筆就看不到。撤回還沒有實作。如果資料常被撤回，每份文件各一筆比較好。

另外的組合見 `plugins/compose_okf/`、`plugins/compose_aas/`。只需要一般問答時不用寫 Compose，用 `{"name": "passages", "type": "retrieval", "composer": "core.compose.chunks"}` 就夠。

### 9.7 你已有自己的 pipeline：Compose 直接讀你的輸出檔

情況：你的程式已經產出一份 JSON，例如點與邊的關係圖。你只要寫一支 Compose，不用寫 Extract 與 Densify。平台裝了哪些內建 plugin 都不影響（D295）。

可以直接執行的範例在 [`samples/graph_json/`](../../samples/graph_json/)：

```bash
uv run python samples/graph_json/try_local.py                               # 不用平台，先看 plugin 交出什麼
uv run python -m kmp_service samples/graph_json/my_graph --port 8091         # 啟動服務。另開一個終端機做下一步
uv run python samples/graph_json/run.py samples/graph_json/graph.json        # 註冊、上傳、執行、發佈、開放
uv run python samples/graph_json/run.py clean                                # 刪掉示範的資料
```

`my_graph/manifest.yaml`：

```yaml
name: myteam.compose.graph
version: 0.1.0
stage: compose
input_types: ["core/source@1"]   # 直接讀上傳的檔。要寫完整的名稱，不能用萬用字元
output_types: ["core/graph.node@0", "core/graph.edge@0"]
deterministic: true
models: []
unit_of_work: project
formats: ["json"]                # 只收 JSON。同一個 project 的其他檔不會送到你的服務
```

`my_graph/__init__.py`：

```python
import json

from kmp.plugin import Draft, StageResult


def run(ctx, inputs, prev, cfg):
    out = []
    for src in inputs:                                   # 一筆是一份 JSON 檔
        graph = json.loads(ctx.blob.read(src["id"]))
        key = {n["id"]: f"{n['type']}:{n['name']}" for n in graph["nodes"]}

        def support(where):                              # locator 一定要有 page
            return [{"id": src["id"], "rev": src["version"]["rev"],
                     "locator": {"page": 1, "kind": "document", "label": where}}]

        for n in graph["nodes"]:
            out.append(Draft("core/graph.node@0",
                             {"key": key[n["id"]], "kind": n["type"], "props": {"name": n["name"], **n["properties"]}},
                             support(f"nodes/{n['id']}")))
        for i, e in enumerate(graph["edges"]):
            out.append(Draft("core/graph.edge@0",
                             {"from": key[e["source"]], "to": key[e["target"]], "kind": e["relation"], "props": {}},
                             support(f"edges/{i}")))
    return StageResult(outputs=out)
```

它讀的檔像這樣：

```json
{"nodes": [{"id": "n1", "type": "機台", "name": "EX-07", "properties": {"位置": "A 區"}},
           {"id": "n2", "type": "零件", "name": "O-ring", "properties": {"更換週期": "6 個月"}}],
 "edges": [{"source": "n1", "target": "n2", "relation": "使用"}]}
```

啟動、註冊、上傳與發佈照第 4、6 與 9.5 節。part 宣告是 `{"name": "graph", "type": "graph", "composer": "myteam.compose.graph"}`。

**檔案是 JSON 時，先關掉 AAS 的 plugin。** 內建的 `core.extract.aas` 認領全部的 `.json`，並拒收不是 AAS 的內容。沒有關掉時，第一版仍讀得到，但處理報告寫 `failed`，之後的新版不能取代舊版。關掉的方法：

```python
from kmp_dagster import load_platform
from kmp_platform import pipeline

load_platform(["extract_text", "extract_aas", "densify_basic"])   # 和 KMP_PLUGINS 相同的清單
pipeline.set_profile("my-project", {"core.extract.aas": {"enabled": False}}, by="my-team")
```

- `set_profile` 每次存整份設定，所以要連同原有的設定一起寫。
- 這個設定對整個 project 有效。關掉後，AAS 的 JSON 在這個 project 沒有輸出。兩種 JSON 都有時，分成兩個 project。
- 平台沒有裝 `extract_aas` 時，不用做這一步。
- 其他副檔名也一樣。有 Extract plugin 認領你的檔時，由它的結果決定新版能不能取代舊版。

**更新檔案。** 上傳新版時寫出它取代哪一份：

```python
pipeline.upload("my-project", "graph.json", classification="C", owner="my-team", supersedes="<舊版的來源 id>")
```

| 情況 | 平台怎麼做 |
|---|---|
| 新版正確 | 立刻停用舊版，重做你的 Compose。做完後可以發佈 |
| 新版的內容有錯，你的 plugin 失敗 | 舊版已停用。你的 plugin 上次的輸出留著，但平台拒絕發佈，並寫出失敗的 plugin 與代碼。已發佈的版本不變 |
| 移除這份檔 | 你的 plugin 重跑，清掉它的內容 |

新版有錯時，上傳修好的檔取代它，或用 `pipeline.restore("my-project", "<舊版的來源 id>")` 還原。

**限制**

- **先自己檢查檔案。** 沒有 Extract 先讀它，所以平台在換版之後才知道內容有錯。
- **請寫 `formats`。** 沒寫時，平台把任何檔都當成你的 plugin 讀得到，包含其他 plugin 不支援的格式。這種檔可以立刻取代舊版。
- **一個錯的檔會擋住全部的檔。** `project` 單位的 plugin 一次讀全部的檔。它失敗時，其他檔的更新也不會生效。plugin 可以改成略過那份檔，並回傳 error 級的 `Check`。這時處理報告寫 `partial`，但平台不擋發佈，那份檔的內容會從 artifact 消失。
- **新增的檔有錯時，發佈不會被擋。** 沒有舊版被取代，所以平台可能發佈上一次的輸出。發佈前看處理報告有沒有 `failed`。
- **出處只到你的檔。** 取用方看到的是這份 JSON 與你寫的 `label`，看不到你的 pipeline 讀過的原始文件。要讓取用方知道，把原始文件的名稱放進 `props`。
- **人不能在校驗網頁修改它。** 它沒有 Extract 的紀錄。審核政策是 `all` 時，這種 artifact 不能發佈（D291）。
- **分級取最高的一級。** 每筆輸出的分級是這次全部輸入中最高的一級。用 `formats` 排除不相關的檔。

## 10. 換掉內建 pipeline 的一段

輸出要符合 [02 第 13 節](02-general-pipeline.md) 的契約，下游才能照常執行。

例子：用頁標題分群，代替內建的主題分群。它不呼叫 model。

```yaml
name: myteam.cluster.by_title
version: 0.1.0
stage: cluster
input_types: ["core/unit.fact@0"]
output_types: ["core/relation@1"]
deterministic: true
models: []
unit_of_work: project
optional: true
```

```python
from kmp.plugin import Draft, StageResult


def run(ctx, inputs, prev, cfg):
    groups = {}
    for r in inputs:                      # 沒有標題的也要有主題，否則不會發佈
        groups.setdefault(r["payload"].get("topic") or "其他內容", []).append(r)
    return StageResult(outputs=[
        Draft("core/relation@1",
              {"origin": "program", "kind": "related", "members": [r["id"] for r in rs], "label": label, "note": "同一個頁標題"},
              [{"id": r["id"], "rev": r["version"]["rev"]} for r in rs])
        for label, rs in sorted(groups.items())])
```

接上的方法有兩種：

| | 裝進平台的行程 | 架成服務 |
|---|---|---|
| 1 | 在 `run.py` 的 `build()`，裝完 `PLUGINS` 之後加 `pipeline.install_plugin("<目錄>")` | 照第 4、6 節啟動並註冊 |
| 2 | 在 `PROFILE` 寫 `"core.cluster.topics": {"enabled": False}` | 用 `set_profile` 寫同樣的設定 |
| 3 | 執行 `run.py profile` 與 `run.py build` | 由 Dagster 執行 |

- `PROFILE` 要設定你的 plugin 時，`run.py` 的 `profile` 指令也要加同一行 `install_plugin`。
- 用 Dagster 跑內建 pipeline 時，把 `KMP_PLUGINS` 設成 `run.py` 的 `PLUGINS` 清單。
- 只有標為 `optional` 的內建 plugin 能用設定關掉。必要的 plugin 要從清單拿掉。
- 服務取代內建 plugin 是否要由平台團隊審核，還沒有決定。

## 11. 支援新的檔案格式

後面的階段只讀共用的元素，所以新格式只要寫一個 Extract plugin。

1. manifest 的 `input_types` 寫 `["core/source@1"]`，`formats` 寫副檔名。
2. 用 `ctx.blob.read(來源的 id)` 讀原檔。用 `kmp.safety` 檢查大小、檔頭與加密。要拒收時呼叫 `safety.reject(代碼, 說明)`。
3. 每一頁輸出一筆 `core/node.container@0`。
4. 內容輸出成 `core/node.text@0`、`table`、`picture` 等。欄位見 `kmp.types`。
5. 位置寫在 `support` 的 `locator`，例如 `{"page": 3, "kind": "slide", "region": [0.1, 0.2, 0.6, 0.5]}`。座標是 0 到 1。讀者看不懂頁碼時，加 `label`。
6. 用原文讀出的內容寫 `origin: native`。
7. 讀不到的內容留下 warning，不能無聲略過。
8. 只有這個格式才有的結構，用 `internal_types` 宣告。

圖片的 OCR、分類、描述與後面的階段不用改。

交出去之前：

- 用 `tests/conformance/extract.py` 的 `violations` 檢查輸出。
- 做一份陷阱樣本，包含隱藏、被蓋住、合併的 cell 等情況，並附答案檔。例子是 `samples/sample-03.pptx` 與 `tests/test_conformance.py`。
- 樣本只能用合成的資料。

內建 plugin 的完整檢查清單見 [05-operate-and-test.md](05-operate-and-test.md) 第 9.5 節。

## 12. 監控與責任

`kmp_health` 每 60 秒呼叫一次 `GET /manifest`，最多等 5 秒。

| 狀態 | 意思 |
|---|---|
| `up` | 正常 |
| `down` | 連不上，或不是 200。不再送新的執行 |
| `changed` | manifest 或預設設定和註冊時不同。要重新註冊 |

結果只寫在 sensor 的紀錄，沒有告警。

| 你負責 | 平台負責 |
|---|---|
| 服務的可用性、容量與自動重啟 | 呼叫、檢查回應、健康檢查 |
| model、OCR 的選用、金鑰與費用 | 範本與協定 |
| 服務收到的內容怎麼保存。建議日誌不寫內容 | 執行紀錄只記名稱、狀態與代碼 |
| 建置識別碼如實反映程式 | 依識別碼決定重跑 |
| 輸出正確，依據完整 | 檢查依據存在，不檢查內容對不對 |

一份檔每次都讓服務當掉時，先修好程式並換 build，平台會自動重跑。來不及修時，請 project 的負責人取代或移除那份檔。

## 13. 限制

- **沒有身分驗證，也沒有加密。** 能連到服務的人都能呼叫它，並使用你的 model 金鑰。`GET /manifest` 也會交出預設設定，可能包含提示詞。請用網路設定只讓平台連入。
- **註冊不檢查權限。** 能執行指令的人都能註冊。
- **內容送出後，平台管不到。** 移除來源不會刪除服務端留下的副本。別的 project 啟用後，內容會在你的服務裡混在一起。
- **請求沒有大小上限。** 請求帶著原檔，`project` 單位的 plugin 一次收到整個 project 的紀錄。它直接讀來源時，請求也帶著全部符合 `formats` 的原檔。實際大小沒有量過。
- **不支援非同步。** 處理很久時只能加大 `--timeout`。
- **同時只有 2 個執行。** 所有 project 共用。等待服務時也佔一個。
- **同一個單位可能同時執行兩次。** 執行中上游又有新輸出時會發生。提交沒有加鎖。
- **協定沒有版本欄位。** 平台不知道你用哪一版範本。
- **平台看不到服務內的 model 呼叫。** 沒有計量與快取。model 名稱由服務自己填。
- 處理單位 `group` 未實作。
- `refs`、`label`、`key` 的寫法已實作，但仍是提案，之後可能改。

## 14. 交出去之前的檢查

- [ ] 每筆輸出都有 `support`，沒有用到的輸入列在 `dropped`。
- [ ] payload 最上層沒有頁碼與座標。
- [ ] model 寫的數字與代號都在依據裡找得到。
- [ ] 同一欄的值型別一致。每條邊的兩端都有點。
- [ ] 每個 `refs` 指到的鍵都在這次的輸出裡。
- [ ] payload 的 `part` 和宣告的 `label` 完全相同。
- [ ] model 斷線時回 503，不是 500。
- [ ] 升級相依套件時會換建置識別碼。
- [ ] `--timeout` 大於最慢的一次呼叫。
- [ ] 日誌沒有文件內容與金鑰。

## 相關文件

- 範本：[packages/kmp-service/README.md](../../packages/kmp-service/README.md)
- 介面規格：[A1-contract-and-interfaces.md](../../spec/A1-contract-and-interfaces.md)
- 服務的設計：[host-plugin-services](../../openspec/changes/host-plugin-services/)、[run-on-dagster](../../openspec/changes/run-on-dagster/)
- 安全現況：[05-operate-and-test.md](05-operate-and-test.md) 第 10 節
