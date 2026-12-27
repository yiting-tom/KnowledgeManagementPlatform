# kmp-service：plugin 服務範本

把一個 plugin 目錄啟動成 HTTP 服務，讓平台的 Dagster 呼叫。設計見 `openspec/changes/host-plugin-services/`。完整的上手步驟見 [`docs/interfaces/pipeline-provider-quickstart.md`](../../docs/interfaces/pipeline-provider-quickstart.md)。

## pipeline 提供者要寫的東西

複製 [`example/`](example/)，改這三個檔：

| 檔案 | 內容 |
|---|---|
| `manifest.yaml` | 名稱、版本、階段、讀寫哪些 type、處理單位（A1 5.1）。名稱全平台唯一，不能與內建 plugin 相同 |
| `__init__.py` | `run(ctx, inputs, prev, cfg) -> StageResult`：收到輸入的紀錄，回傳輸出的紀錄與依據（`support`） |
| `defaults.yaml` | 選填：設定的預設值，須符合 manifest 的 `config_schema` |

HTTP、協定、建置識別碼、blob 的收送都由範本處理，不用寫。

## 啟動

```text
uv run python -m kmp_service packages/kmp-service/example --host 0.0.0.0 --port 8080
```

範本只相依 `kmp-sdk` 與 `pyyaml`，HTTP 用標準函式庫。服務在另一台主機時，把 repo 的 `packages/kmp-sdk`、`packages/kmp-service` 與 plugin 目錄帶過去，在那裡 `uv sync` 後用同一個指令啟動。

| 環境變數 | 用途 |
|---|---|
| `KMP_SVC_BUILD` | 建置識別碼（英數、`-`、`.`），例如映像的 digest。沒有設定時取目錄內所有檔案內容雜湊的前 12 碼 |
| `KMP_SVC_MODEL_URL`、`KMP_SVC_MODEL_KEY` | `ctx.model.call` 送往的 OpenAI 相容端點與金鑰。不用 model 時不必設 |
| `KMP_SVC_OCR_URL` | `ctx.ocr.*` 送往的 OCR 服務。不用 OCR 時不必設 |
| `KMP_WORKERS` | `ctx.map` 同時處理的項目數，預設 4 |

## 協定

```text
GET  /manifest → 200 {manifest, defaults, build}
POST /run      ← {inputs, prev, cfg, blobs}
               → 200 {version, build, outputs, dropped, proposals, checks, metrics, models, blobs}
               → 500 {error, detail}（plugin 丟出例外，含壞輸入）
               → 503 {error: "ServiceUnavailable", detail}（ctx.model 或 ctx.ocr 呼叫的服務斷線）
```

`ctx.blob.read` 只讀得到請求帶來的 blob。`ctx.blob.put` 存的檔案以 `assets/<sha256>` 命名，隨回應交回。平台只存被輸出引用的檔案。

`ctx.model` 與 `ctx.ocr` 遇到逾時、連不上、429、5xx 時，範本回 503。平台保留這個單位，之後再送，不記為失敗（D255）。範本自己不重試。其他 4xx 與 plugin 自己的例外回 500，單位記為失敗。

## 註冊

```text
uv run python -m kmp_dagster register http://<主機>:8080 --project <data project>
```

## 目前的限制

- 服務沒有身分驗證，也沒有加密。能連到服務的人就能叫它處理內容。
- 一次請求帶齊所有 blob，請求大小與來源檔成正比。
- 沒有非同步呼叫。處理時間超過註冊的逾時（預設 600 秒）時，平台不提交，之後再送，同一輸入最多自動執行 3 次。這段時間不能發佈（D255、D256）。請加快服務，或用較大的 `--timeout` 重新註冊。
