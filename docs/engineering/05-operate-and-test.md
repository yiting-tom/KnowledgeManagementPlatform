# 操作與測試

- **這份回答**：怎麼從零跑起來、服務中斷後怎麼補跑、測試怎麼跑、平台現在沒有做哪些安全把關。
- **給誰讀**：要執行、維護或測試平台的工程師。
- **先讀哪一份**：[01-overview.md](01-overview.md)。

所有指令都在 repo 的根目錄執行。`<…>` 是要換成實際值的位置。內部主機的位址、帳號與金鑰不寫進 repo。

## 1. 安裝

| 需要 | 用途 | 沒有時的結果 |
|---|---|---|
| Python 3.11 以上與 uv | 執行全部程式 | 不能執行 |
| Docker | 三個開發用的儲存 | 不能執行 pipeline |
| LLM 閘道 | 事實、分群、綜合、圖片描述 | `run.py build` 上傳前就停下 |
| OCR 服務 | pdf、影像檔、ppt、含圖片的 pptx 與 md | 有這些檔時，`run.py build` 上傳前就停下 |
| embedding 服務 | 向量檢索 | 加工版本只有關鍵字檢索 |
| LibreOffice 24.8.4 以上 | 轉檔與轉圖 | 見下表 |

```bash
uv sync
```

LibreOffice 的執行檔是 `soffice`。平台執行它時停用 macro 與外部連結（`kmp.office`）。Linux 主機另外要裝中文字型，否則轉出的圖可能缺字。

| 沒有 LibreOffice 時 | 結果 |
|---|---|
| ppt、xls | 拒收，代碼 `converter_missing` |
| xlsx 裡的 EMF、WMF 圖片 | 略過圖片，留 warning `unsupported_image` |
| svg | 先用 `resvg_py` 轉圖。兩者都不能用時留 warning `svg_render_failed` |
| pptx 的頁面影像 | 不轉圖，留 warning `render_unavailable`。讀不到圈、框、底線與勾選，其他內容照常處理 |

第一次轉檔會多花約 2 秒，因為平台要準備一份 LibreOffice 的 profile。之後每次轉檔複製它，比較快（D290）。

- 它放在 `$XDG_CACHE_HOME/kmp-office`，預設是 `~/.cache/kmp-office`，大小約 230 KB。只有自己可以讀寫。
- 它只轉過平台自己的小檔，沒有使用者的內容。可以隨時刪除，下次會重做。
- LibreOffice 換版時，平台自動做一份新的。舊的不會自動刪除。
- 目錄不能寫、不屬於自己，或別人可以寫入時，平台不用它。轉檔照常完成，只是比較慢。

環境變數 `KMP_NO_TOOLS=1` 會模擬沒有外部工具的機器。

後來才裝 LibreOffice 時，平台不會自動重做處理過的檔。用第 7 節「同樣的輸入不會自動重跑」的方法，重跑 `core.extract.render`，再執行 `build`。

## 2. 啟動儲存與設定

### 2.1 儲存

```bash
docker compose -f deploy/compose.yaml up -d
```

| 儲存 | 本機位址 |
|---|---|
| PostgreSQL | `127.0.0.1:55432` |
| MinIO | `127.0.0.1:59000` |
| Milvus | `127.0.0.1:19530` |

三個儲存只綁本機。帳密是開發用的固定值，不能用在其他環境。

容器沒有設定自動重啟。Docker 重啟後要執行：

```bash
docker compose -f deploy/compose.yaml start
```

`docker compose -f deploy/compose.yaml down -v` 會**刪除全部資料**。

### 2.2 環境變數

把金鑰放在 repo 以外的檔案，例如 `~/.config/kmp/gateway.env`。執行前載入：

```bash
set -a; . ~/.config/kmp/gateway.env; set +a
```

| 變數 | 用途 | 預設 |
|---|---|---|
| `KMP_GATEWAY_URL` | LLM 閘道的位址，不含 `/v1` | 無 |
| `KMP_GATEWAY_KEY` | LLM 閘道的金鑰 | 無 |
| `KMP_OCR_URL` | OCR 服務的位址 | 無 |
| `KMP_EMBED_URL` | embedding 服務的位址。沒有設定就不建向量 | 無 |
| `KMP_EMBED_MODEL` | embedding model 的名稱 | `bge-m3` |
| `KMP_PROJECT` | `run.py` 使用的 project | `pipeline-demo` |
| `KMP_REVIEW_TOKEN` | 校驗網頁的權杖。沒有設定而且要給其他電腦使用時，自動產生 | 無 |
| `KMP_WORKERS` | 同時執行的處理單位數 | 4 |
| `KMP_PG_DSN` | PostgreSQL 連線 | 對應 `deploy/compose.yaml` |
| `KMP_S3_ENDPOINT`、`KMP_S3_ACCESS_KEY`、`KMP_S3_SECRET_KEY` | MinIO 連線 | 同上 |
| `KMP_MILVUS_URI` | Milvus 連線 | 同上 |

Dagster 的變數見第 5 節。服務範本的變數見 [03-write-a-pipeline.md](03-write-a-pipeline.md)。

OCR 與 embedding 服務在內部主機上時，可以用跳板主機開通道：

```bash
ssh -L 8765:<OCR_HOST>:8765 -L 8766:<OCR_HOST>:8766 <JUMP_HOST>
```

之後把 `KMP_OCR_URL` 設成 `http://127.0.0.1:8765`，把 `KMP_EMBED_URL` 設成 `http://127.0.0.1:8766`。

## 3. 第一次執行

### 3.1 不呼叫 model 的檢查

下列指令用固定的回覆代替 LLM。它檢查儲存與流程能不能跑通，不能用來看知識的品質。`sample-01.pptx` 含圖片，所以仍需要 OCR 服務。

```bash
KMP_PROJECT=pipeline-smoke uv run python samples/pipeline/measure.py --standin smoke samples/sample-01.pptx
KMP_PROJECT=pipeline-smoke uv run python samples/pipeline/run.py clean
```

另有兩個示範不呼叫 LLM。說明見 [`samples/graphrag/README.md`](../../samples/graphrag/README.md)。

- `samples/graphrag/e2e.py`：內建 plugin 的路徑。
- `samples/graphrag/e2e_service.py`：服務型 plugin 加 Dagster 的路徑。

### 3.2 完整流程

```bash
uv run python samples/pipeline/run.py build samples/sample-01.pptx samples/sample-02.pptx
uv run python samples/pipeline/run.py release pipeline-demo/knowledge <版本>
uv run python samples/pipeline/run.py query
```

1. `build` 執行 pipeline、publish 與加工。它會印出處理報告，以及 `release` 的指令與版本。
2. 看處理報告。每個檔的狀態要是 `complete`，或你接受它的問題。
3. `release` 讓取用方讀得到這個版本。
4. `query` 用 MCP 讀一次。

### 3.3 接上 agent

```bash
claude mcp add kmp-knowledge -- uv run --directory <repo 路徑> python -m kmp_platform.mcp_server
```

其他 MCP 用戶端填同一個指令：`command` 是 `uv`，`args` 是 `run` 之後的全部參數，含 `run`。

MCP server 只走 stdio。**啟動 MCP server 的環境要設定 `KMP_EMBED_URL`。** 沒有設定時，`search` 一律用關鍵字，回覆的 `mode_reason` 會寫出原因。錯誤訊息的開頭是 `bad_request:`、`not_found:` 或 `unavailable:`。

## 4. 日常操作

下表省略 `uv run python samples/pipeline/run.py`。

| 要做的事 | 指令 | 之後 |
|---|---|---|
| 加入新檔案 | `build <檔案…>` | release |
| 取代同名的舊檔 | `build --replace <檔案…>` | release |
| 新版改了檔名 | `build --replace=<來源id> <檔案>` | release |
| 同名的兩份都保留 | `build --keep-both <檔案…>` | release |
| 列出來源與狀態 | `sources` | |
| 接受有 error 的新版 | `accept <來源id>` | `build`，再 release |
| 還原舊版 | `restore <來源id>` | `build`，再 release |
| 移除來源 | `remove <來源id>` | `build`，再 release |
| 改 plugin 設定 | 先改 `run.py` 的 `PROFILE`，再執行 `profile` | `build`，再 release |
| 只重做加工 | `rebuild` | release |
| 開校驗網頁 | `review` | 見 4.4 節 |
| 看或改審核政策 | `review-policy [all\|none]` | 見 4.5 節 |
| 選版本，或退回舊版 | `release <artifact> [版本]` | |
| 刪除整個 project | `clean` | 不能復原 |

`build` 不帶檔案時，只處理還沒完成的工作，再 publish 與加工。

### 4.1 取代與移除的規則

- 新版處理成功後，舊版才停用。成功是指文件層的 plugin 都完成、沒有 error，而且有輸出。
- 直接由 Compose 讀的檔沒有文件層的 plugin，所以立刻取代舊版（D295）。之後 Compose 失敗時，平台拒絕發佈。用 `restore` 還原舊版，或上傳修好的檔。
- 新版有 error 時，舊版維持有效。處理報告會寫 `supersede_waiting`。
- `accept` 可以放行 error 與非必要 plugin 的失敗。它不能放行必要 plugin 的失敗。
- 來源有等待中的新版時，先移除新版，再移除舊版。
- `remove` 只停用，不刪除（D254）。已 release 的版本不變。取用方要到你 release 新版本才看不到內容。

### 4.2 換 embedding model

1. 換掉 embedding 服務的 model，並設定 `KMP_EMBED_MODEL`。
2. 執行 `rebuild`。
3. 執行 `release`。

embedding 服務一次只提供一個 model。換了之後，舊的加工版本只能用關鍵字檢索。

### 4.3 看狀態

處理報告在 `build` 結束時印出，也存在 artifact 的 `report` part。

| 狀態 | 意思 | 你要做的事 |
|---|---|---|
| `complete` | 全部完成 | 無 |
| `partial` | 有輸出，但有部分問題 | 看問題清單，決定接不接受 |
| `failed` | 必要的 plugin 失敗，有 plugin 失敗而且沒有讀出任何內容，或直接讀這個檔的 plugin 失敗 | 見第 7 節 |
| `pending` | 還有工作沒完成 | 見第 6 節 |
| `unclaimed` | 沒有 plugin 處理這個檔 | 檢查 plugin 清單與副檔名 |

`build` 沒有上傳的檔另有兩種狀態。`rejected_format` 表示不支援副檔名。`skipped_duplicate` 表示內容相同的檔已存在。

看各階段的產物：

```bash
uv run python -m kmp_platform.show <project> -s <階段> -p <頁> --plugin <名稱> --html <檔案>
```

選項都可以省略。`--full` 印出完整內容。這個工具看得到所有 project 的內容，只給管理者用。

### 4.4 修改 pipeline 讀到的內容

例如 OCR 把 35 讀成 53。人改正原始的讀取紀錄，平台再重做後面的內容（D288）。

**用網頁（D292）：**

```bash
uv run python samples/pipeline/run.py review   # 只有這台電腦連得到。按 Ctrl-C 結束
```

網頁一頁一頁顯示原檔與讀到的內容。人在網頁上改正、套用、發佈、release 與比較兩個版本。給其他電腦使用的方法、API 與安全規則，見 [`review-api.md`](../interfaces/review-api.md)。可以試做的示範資料在 [`samples/review_demo/`](../../samples/review_demo/README.md)。

網頁的工作進行中時，不要同時執行 `build`。

**用 Python 函式：**

```python
from kmp_platform import review

review.submit(project, 紀錄id, "correct", fingerprint=紀錄["version"]["fingerprint"],
              value=完整的新payload, reason="和原檔不同", reviewer="名字")
review.add(project, 來源id, "core/node.text@0", {"origin": "native", "role": "body", "text": "漏讀的一句"},
           {"page": 3}, reason="漏讀", reviewer="名字")
review.decisions(project)     # 全部的決定與狀態
review.unconfirmed(project)   # 待確認的決定
```

| 要做的事 | 提交什麼 |
|---|---|
| 內容正確 | `approve` |
| 改正內容 | `correct`，`value` 是完整的 payload |
| 不要這筆內容 | `reject` |
| 收回之前的決定 | `approve` |
| 撤掉補上的內容 | 對補上的紀錄提交 `reject` |

規則：

- 只能改 Extract 的紀錄、事實、群與知識。整頁單元與 Compose 的輸出要從它們依據的紀錄改。提交錯誤時，訊息會列出要改哪些。
- 表格只要改 `cells[].text`。平台重算 `value` 與整張表的 `text`。算不出來時拒絕，並說明要補什麼。
- 提交後再執行一次 pipeline，然後 publish。還沒重跑成功時，平台拒絕 publish，並列出 plugin 與檔案。

檔案換新版時，平台把決定沿用到內容相同的紀錄。找不到或分不出是哪一筆時，平台拒絕 publish。處理步驟：

1. 用 `review.unconfirmed` 看待確認的項目。`candidates` 是內容相同的新紀錄。
2. 決定仍然需要時，對新的紀錄再提交一次。
3. 對舊的 `target_id` 提交 `approve`，表示不再沿用。舊的目標是補上的內容時，提交 `reject`。
4. 再執行一次 pipeline，然後 publish。

已知的限制：

- 其他紀錄可能抄了同一段文字，例如連接線兩端的文字。平台不改它們，只在提交時警告。
- 改了一格之後，平台不重算其他公式格。
- 處理報告與 `kmp_platform.show` 顯示原始紀錄，不顯示人的修改。
- 退回之後再收回時，群的成員順序與名稱可能和原來不同，因為分群會參考上一次的結果。

### 4.5 要求每筆內容都有人看過

審核政策決定沒有人看過的內容能不能 publish（D291）。每個 project 一個設定。

| 值 | 效果 |
|---|---|
| `none`（預設） | 沒有人看過的內容也能 publish，標成 `auto-passed` |
| `all` | 只要有一個項目沒有人看過，平台就拒絕整次 publish。已 publish 的版本不變 |

設定與查詢：

```bash
uv run python samples/pipeline/run.py review-policy all   # 設定。不帶值時只顯示
```

指令會印出現在的政策、誰改的，以及每個檔還有幾筆沒看。Python 的寫法：

```python
review.set_policy(project, "all", by="名字")
todo = review.unreviewed(project)   # 每筆有 target_id、fingerprint、type、stage、source、filename、pages
review.submit_many(project, [r | {"action": "approve"} for r in 看過的], reason="和原檔相同", reviewer="名字")
review.policy_history(project)      # 誰在何時改了政策
```

`submit_many` 逐筆檢查 `fingerprint`。合格的寫入，不合格的列在 `errors`。

規則：

- 切換政策不會重跑 pipeline，也不影響已 publish 的版本。
- 檔案換新版時，沿用的決定算看過。新的內容要再看一次。
- 處理報告由平台產生，沒有可以看的上游紀錄，所以不檢查。
- 改 plugin 設定或退回舊的設定版本時，政策不變。
- model 寫的內容要有人看過它本身。只看過原文時，由它寫出的圖片描述、事實、群與知識仍是 `auto-passed`。
- 沒有經過 model 的紀錄，例如整頁的段落，上游都看過就算看過。
- 對一筆紀錄提交決定之後，不必再看它的上游。
- `unreviewed` 在每一條路上只列最靠近成品的一筆。列出的全部核准之後，就能 publish。
- 有修改或退回時，model 可能在重跑後寫出新的內容。請再執行一次 `unreviewed`。
- 加入新文件會改變群的成員。這時群與由它產生的知識要再看一次。
- 平台只知道一次執行有沒有用 model，包含 OCR、表格辨識與 embedding。用過時，那次執行的每筆輸出都要看。
- HTTP 服務自己呼叫 model 而沒有回報時，平台不知道，會照沒有 model 處理。
- model 直接寫出不能提交決定的紀錄時，例如 Compose 的輸出，`all` 時不能 publish。訊息會列出 plugin 與改法。內建的 plugin 都沒有這種情況。

建議的順序：先改正 Extract 的紀錄並重跑，再看 model 寫的內容。順序相反時，改正後重寫的內容要再看一次。人要多看多少，見 [07-measurements.md](07-measurements.md) 第 10.8 節。

其他規則：

- 直接讀來源檔、不經過 Extract 的 Compose，沒有可以確認的紀錄。`all` 時它的輸出不能 publish。

還沒有做：依階段設定政策、抽樣（`sample`）、`flagged`。

## 5. 用 Dagster 執行

Dagster 會自動觸發 pipeline。publish、加工與 release 仍要另外執行。

```bash
export DAGSTER_HOME=$HOME/.kmp-dagster
mkdir -p $DAGSTER_HOME && cp deploy/dagster/dagster.yaml $DAGSTER_HOME/
export KMP_PLUGINS=<plugins/ 下的目錄名稱，以逗號分隔>
export KMP_DAGSTER_PROJECTS=<project，以逗號分隔>
uv run dagster dev -m kmp_dagster.definitions -p 3000
# 在另一個終端機執行。它要有相同的環境變數
uv run dagster sensor start kmp_trigger -m kmp_dagster.definitions
uv run dagster sensor start kmp_health -m kmp_dagster.definitions
```

- 沒有設定 `KMP_PLUGINS` 時，Dagster 裝全部內建 plugin。要和 `run.py` 相同，就列出 `run.py` 的 `PLUGINS`。
- 沒有設定 `KMP_DAGSTER_PROJECTS` 時，sensor 看全部 project。

| 項目 | 行為 |
|---|---|
| asset | 每個 plugin 一個。分割是 `<project>/<處理單位>` |
| `kmp_trigger` | 每 30 秒找出還沒完成的工作並執行 |
| `kmp_health` | 每 60 秒檢查已註冊的服務 |
| 同時執行 | 最多 2 個 run。等待服務回應的 run 也佔名額 |

管理服務型 plugin：

```bash
uv run python -m kmp_dagster register <服務位址> --project <project> --timeout 600
uv run python -m kmp_dagster check <plugin 名稱>
uv run python -m kmp_dagster remove <plugin 名稱>
```

`register` 與 `remove` 會重新載入 Dagster。Dagster 不在預設位址時，設定 `KMP_DAGSTER_URL` 與 `KMP_DAGSTER_LOCATION`。Dagster 沒有執行時，註冊仍會完成，但指令以非 0 結束。

不要讓 `run.py build` 與 Dagster 同時處理同一個 project。平台沒有鎖住同一個處理單位，工作可能重複執行。

## 6. 服務中斷時怎麼補跑

### 6.1 平台會自動做什麼

```mermaid
flowchart TB
  A["服務沒有回應"] --> B["重試，最多等約 5 分鐘"]
  B -->|恢復| C["繼續處理"]
  B -->|沒恢復| D["工作記為 unavailable<br/>其他文件繼續"]
  D --> E["不 publish<br/>結束碼 1"]
  E --> F["你恢復服務"]
  F --> G["執行 build，不帶檔案"]
```

LLM、OCR 與 embedding 的規則在 `gateway.py`（D247）：

1. 每次呼叫最多等 600 秒。
2. 連不上、逾時、HTTP 429 或 5xx 時，隔 2 秒與 10 秒各重試一次。
3. 處理資料的呼叫再隔 20、40、60、120 秒重試。
4. 同一個服務從第一次失敗起，最多等 300 秒。
5. agent 的查詢不做第 3 步，所以很快就得到錯誤。
6. 其他 4xx 不重試，直接失敗。

中斷的工作不算失敗。它一直保持待處理（D253）。已完成的工作都已存檔。

有工作因中斷而沒完成時，平台不執行整個 project 的階段，也不 publish。`build` 會印出服務名稱、工作數量與受影響的檔案。

### 6.2 你要做的事

1. 看 `build` 印出的服務名稱。
2. 恢復那個服務。OCR 與 embedding 見第 8 節。
3. 執行 `uv run python samples/pipeline/run.py build`，不帶檔案。平台只補跑沒完成的工作。
4. 確認處理報告，再 release。

| 症狀 | 原因 | 處理 |
|---|---|---|
| `build` 上傳前就停下，說服務沒有設定 | 缺環境變數 | 載入第 2.2 節的設定檔 |
| 印出沒完成的工作，結束碼 1 | 服務中斷超過 300 秒 | 恢復服務，再執行 `build` |
| 印出「做加工版本時失敗」 | 內容已 publish。embedding 服務或儲存在加工時失敗 | 排除原因，再執行 `rebuild` |
| 服務型 plugin 是 `down` | 連不上，或回 502、503、504 | 請提供者恢復服務 |
| 服務型 plugin 一直待處理，但在線 | 回應超過註冊的 `timeout`（D255） | 加快服務，或用較大的 `--timeout` 重新註冊 |
| 服務型 plugin 是 `changed` | 服務的 manifest 和註冊時不同 | 重新註冊 |
| 服務回 503 與 `ServiceUnavailable` | 服務自己用的 model 或 OCR 中斷 | 請提供者恢復它的上游 |
| 同一個檔每次都讓服務中斷 | 可能是檔案內容觸發服務的錯誤 | 見第 6.4 節 |

### 6.3 使用 Dagster 時

- 同一個輸入最多自動執行 3 次，含第一次。中斷後的間隔是 600 秒與 3600 秒（D256）。
- 還沒滿 3 次時，服務型 plugin 一恢復在線，`kmp_trigger` 就補跑，不等間隔。
- 滿 3 次後，在 Dagster 介面手動執行那個分割。
- 補跑完成後，仍要自己 publish、加工與 release。

### 6.4 一個檔案擋住整個 project 時

依情況選一種：

1. 上傳修正過的檔案，用 `--replace` 取代。
2. 它已經取代舊版時，用 `restore` 還原舊版。
3. 出問題的 plugin 不是必要的：在 `PROFILE` 把它的 `enabled` 設為 `False`，執行 `profile`，再執行 `build`。
4. 用 `remove` 移除這份來源，再執行 `build`。
5. 出問題的是服務型 plugin：請提供者修正，或移除它的註冊。

必要的 plugin 不能停用，例如 `core.extract.ocr`。等待中的新版若中斷，不會擋住舊版的發佈。

## 7. 工作失敗時

失敗和中斷不同。失敗表示 plugin 執行了，但結果不合格或丟出錯誤。

1. 用處理報告或 `kmp_platform.show` 找出 plugin 與檢查代碼。
2. 依代碼修正檔案、設定或 plugin。代碼的意思見 [06-data-model.md](06-data-model.md)。
3. 執行 `build`。輸入、設定或 plugin 版本改變後，平台才會重跑。

同樣的輸入不會自動重跑失敗的工作。確定要重跑時，用下列一種方法：

- 在 Dagster 介面手動執行那個分割。
- 在 Python 裡呼叫 `pipeline.run_unit(<project>, <plugin>, <處理單位>, refresh=True)`。呼叫前要先裝好 plugin。

## 8. 基礎服務的維護

本節關於內部主機的敘述來自部署腳本與舊的維護紀錄。這次沒有在機器上核對。

### 8.1 OCR 服務

程式是 `deploy/ocr/server.py`，啟動腳本是 `deploy/ocr/start.sh`。它只用 CPU，預設埠是 8765。

| 端點 | 用途 | 引擎名稱 |
|---|---|---|
| `POST /ocr` | 讀圖片裡的文字 | `rapidocr-3.10.0` |
| `POST /table` | 讀圖片裡的表格 | `docling-tableformer-2.155.0-trim1` |
| `POST /document` | 讀 PDF。plugin 每次只送一頁 | `docling-2.155.0` |
| `GET /` | 健康檢查，回傳三個引擎名稱 | |

請求標頭 `X-Engine` 和服務的引擎名稱不同時，服務回 400。這可避免平台把舊引擎的結果當成新引擎的結果。

收到 400 時，gateway 用 `GET /` 核對引擎名稱（D263）：

- 不符：plugin 失敗，錯誤寫明兩邊的名稱。`extract_ocr` 與 `extract_pdf` 使文件成為 `failed`。`extract_table_image` 使文件成為 `partial`。修好引擎後，要由人重跑。
- 相符，或核對不到：當成單張圖或單頁的問題，只略過它。
- 服務型 plugin 的 `ctx.ocr` 不經過 gateway，所以不核對。

這項核對已用真的 OCR 服務確認：三個端點的引擎不符都使 plugin 失敗。

`/table` 與 `/document` 一次只處理一件工作。大份的 PDF 可能要等幾十秒。只是慢的時候不要重啟。

**檢查：**

```bash
curl http://<OCR_HOST>:8765/
pgrep -af kmp-ocr/server.py        # 在主機上執行
ss -ltnp | grep 8765               # 在主機上執行
tail ~/kmp-ocr/server.log          # 在主機上執行
```

| 症狀 | 處理 |
|---|---|
| 從筆電連不上，主機上正常 | 檢查 VPN 與通道。先執行 `ssh <JUMP_HOST> 'echo ok'` |
| 行程不存在 | 先複製 `server.log`，再執行 `~/kmp-ocr/start.sh`。重啟會覆寫紀錄 |
| 行程因 segfault 結束 | 保留 `server.log` 與核心紀錄，再重啟並回報。PDF 函式庫不能同時執行，服務已加鎖 |
| 主機重開機後沒有服務 | 執行 `~/kmp-ocr/start.sh`。它不會自動啟動 |
| 回 400，說引擎不符 | 服務與 plugin 的版本不同。讓兩邊一致，再重跑失敗的文件 |

恢復後依第 6.2 節補跑。

**更新：**

1. 取得主機負責人的同意。
2. 存下舊服務對固定樣本的回應。
3. 把新版放在另一個目錄，用 `KMP_OCR_PORT=<試驗埠>` 啟動並比較結果。
4. 在主機上備份舊的 `server.py`。
5. 推送並重啟：

   ```bash
   COPYFILE_DISABLE=1 tar cf - -C deploy/ocr start.sh server.py | ssh <JUMP_HOST> "ssh <USER>@<OCR_HOST> 'mkdir -p ~/kmp-ocr && cd ~/kmp-ocr && tar xf - && ./start.sh'"
   ```

6. 比對 repo 與主機上檔案的 `shasum`。確認行程的啟動時間晚於檔案的修改時間。
7. 執行 `GET /` 與第 9.4 節的核對腳本。

輸出會改變時，要同時改引擎名稱。名稱在 `server.py`，也在 `extract_ocr`、`extract_table_image`、`extract_pdf` 的 `manifest.yaml` 與 `defaults.yaml`。名稱改變後，舊快取自然不再使用。

退回舊版時，還原備份並執行 `start.sh`。plugin 的引擎名稱也要一起還原。

主機沒有對外網路。套件從主機上的 wheel 目錄安裝，docling 的 model 放在 `~/ke-docling/models`。

### 8.2 embedding 服務

程式是 `deploy/embed/server.py`，預設埠是 8766。部署方法和 OCR 相同，目錄改為 `deploy/embed` 與 `~/kmp-embed`。

- 健康檢查：`curl http://<OCR_HOST>:8766/`。正常時回傳 `{"model": "bge-m3", "dim": 1024}`。
- 平台每次最多送 32 段或 16,000 字（D246）。
- 每段超過 2,048 token 的部分不會進入向量。
- model 檔約 2.2 GB。`deploy/embed/fetch.sh` 經跳板主機下載並推送。用法寫在 `deploy/embed/start.sh` 的開頭。
- `fetch.sh` 需要 `KMP_JUMP_HOST`、`KMP_REMOTE_USER`、`KMP_OCR_HOST`。

### 8.3 開發機的儲存

**Milvus 啟動時 panic。** 紀錄有 `etcdserver: leader changed`，結束碼是 134。

1. 先備份 volume。
2. 確認 `deploy/milvus/` 的兩個設定檔在容器的 `/milvus/configs/` 裡。用 compose 重建容器會自動掛載。
3. 啟動容器。第一次可能再 panic 一次。
4. 再啟動一次，然後檢查健康狀態。

```bash
docker stop kmp-milvus-1
docker run --rm -v kmp_milvus:/data:ro -v "$PWD":/backup alpine tar czf /backup/milvus-volume.tgz -C /data .
docker start kmp-milvus-1
docker exec kmp-milvus-1 curl -s localhost:9091/healthz
# 還原：先執行 docker stop kmp-milvus-1。下一行會先清空 volume，所以要確認備份檔可用
docker run --rm -v kmp_milvus:/data -v "$PWD":/backup alpine sh -c 'rm -rf /data/* && tar xzf /backup/milvus-volume.tgz -C /data'
```

執行前用 `docker ps -a` 與 `docker volume ls` 確認名稱。還原後啟動容器。

**MinIO 回 `RequestTimeTooSkewed`。** 筆電睡眠後，容器的時鐘可能落後。

1. 比較 `date -u` 與 `docker exec kmp-minio-1 date -u`。
2. 時間不同時，重新啟動 Docker（例如 OrbStack）。
3. 啟動容器，再執行原來的指令。
4. 長時間執行時，不要讓筆電睡眠。

## 9. 測試

### 9.1 三層測試

| 層 | 位置 | 回答什麼 | 需要什麼 |
|---|---|---|---|
| 單元與整合 | `tests/test_*.py` | 程式的規則對不對 | 部分要三個儲存或 LibreOffice |
| 核對腳本 | `tests/conformance/` | 真實服務讀樣本讀得準不準 | 儲存、OCR，多數也要 LLM |
| 驗收 | `tests/acceptance/` | 平台有沒有做到承諾 | 一個 driver |

品質要一個階段一個階段核對，不用端到端問答的分數代替。測試資料只能是合成的。

### 9.2 日常指令

```bash
uv run pytest --ignore=tests/acceptance            # 改程式後執行
uv run pytest tests/test_plugins.py -k <關鍵字>    # 只跑一部分
```

- 這些測試不呼叫真的 LLM、OCR 或 embedding 服務。
- 儲存沒有啟動時，需要儲存的測試會跳過。所以看結果時要看跳過的數量。
- 需要儲存的測試會在開發用的儲存裡建立自己的 project。
- 有 3 項預期失敗：`tests/test_numcheck.py` 兩項，`tests/test_encoding.py` 一項。它們記錄已知的限制。

| 你改的地方 | 先跑 |
|---|---|
| Extract plugin | `test_extract_*.py`、`test_plugins.py`、`test_page_on_demand.py`、`test_figure_numbers.py` |
| 檔案安全檢查與轉檔 | `test_safety.py`、`test_encoding.py`、`test_office.py` |
| Densify、Cluster、Synthesize | `test_knowledge.py`、`test_plugins.py`、`test_numcheck.py`、`test_series.py` |
| 試算表與數值格式 | `test_extract_sheet.py`、`test_compose_sheets.py`、`test_numfmt.py` |
| AAS 的 JSON | `test_extract_aas.py`、`test_compose_sheets.py` |
| 執行、改版、移除 | `test_platform.py`、`test_parallel.py`、`test_supersede.py`、`test_compose_source.py`、`test_remove.py`、`test_run_pipeline.py` |
| 中斷與重試 | `test_gateway.py`、`test_outage.py` |
| publish、加工、release、MCP | `test_release.py`、`test_formats.py`、`test_rag.py` |
| OKF、檢索段落、字典 | `test_okf_any*.py`、`test_rag_any*.py`、`test_okf_aas.py`、`test_dictionary.py` |
| 服務型 plugin 與 Dagster | `test_services.py`、`test_graphrag.py` |
| SDK 與 import | `test_sdk.py`、`test_dependency_rules.py` |
| OCR 服務的表格裁切、樣本與評分程式 | `test_table_region.py`、`test_gen_formats.py`、`test_gen_all_formats.py`、`test_extract_score.py`、`test_conformance.py` |

### 9.3 驗收測試

驗收測試經 driver 操作平台。driver 由 `KMP_DRIVER` 指定。沒有設定時，九項驗收測試會失敗。

```bash
KMP_HIT_RATE=0.2 KMP_DRIVER=tests.acceptance.fake:make uv run pytest    # 用假系統檢查測試本身
KMP_DRIVER=kmp_platform.driver:make uv run pytest -m m1 -s              # 真平台，會呼叫 LLM 與 OCR
```

| 標記 | 測試編號 | 真平台的現況 |
|---|---|---|
| `m1` | 1 | 可以執行 |
| `m2` | 2、3、7、8 | driver 的方法未實作，丟出 `NotImplementedError` |
| `m3` | 4、5、6、9 | 同上 |

`KMP_HIT_RATE` 是第 1 項的及格命中率，預設 0.8。要看結果的變動，用 `python -m tests.acceptance.repeat 3 <標籤>` 重複執行 3 次。它也需要 `KMP_DRIVER`。

### 9.4 核對腳本

```bash
uv run python -m tests.conformance.extract_score before
uv run python -m tests.conformance.extract_score after --against before
uv run python -m tests.conformance.extract_score after --rescore --against before    # 不重跑，只重算
```

| 腳本 | 核對什麼 |
|---|---|
| `extract_score` | Extract 逐項對答案。改 Extract 前後都要跑 |
| `pdf` | 有文字層與掃描的 PDF |
| `table_images`、`table_shots` | 貼圖表格與含表格的截圖 |
| `figure_numbers` | 圖片描述裡的數字有沒有依據 |
| `highlights` | 螢光筆與標記 |
| `page_on_demand`、`template_content` | 整頁影像與投影片範本的規則 |
| `run_sample03`、`extract_timing` | 陷阱樣本，以及各 plugin 的時間 |

結果寫到 `out/`。git 不追蹤這個目錄，所以基準只在產生它的機器上。

判讀時注意兩點：

- `extract_score` 與 `figure_numbers` 完成時一律回傳 0。要看印出的數字。
- `table_images` 與 `table_shots` 沒有全對就回傳 1。目前接受的數字見 [07-measurements.md](07-measurements.md)。

### 9.5 新增或修改 plugin 的檢查清單

1. 在 `tests/test_plugins.py` 用假的 `ctx` 測 `run()`。
2. 新的共用型別要在 `tests/test_sdk.py` 加合格與不合格的例子。
3. 確認 `defaults.yaml` 通過 `config_schema`。
4. plugin 讀寫同一型別時，用 `before` 宣告順序。
5. 新格式要加陷阱樣本與答案檔，並用 `tests/conformance/extract.py` 的 `violations` 檢查。
6. 用產生程式製作樣本。不要放入真實文件。
7. 比較修改前後的核對腳本結果。
8. 輸出會改變時，更新 plugin 版本或引擎名稱。
9. 跑 `tests/test_dependency_rules.py`。
10. 把取捨寫進 `design-notes.html`。

樣本的清單與產生方法見 [`samples/README.md`](../../samples/README.md)。已知的缺口有兩個：沒有真實照片的樣本，平台也不支援 docx。

## 10. 安全與權限的現況

現在的版本只適合在開發機上使用合成資料。

### 10.1 現在沒有的把關

| 地方 | 沒有做的事 | 後果 |
|---|---|---|
| MCP server | 不檢查身分與 grant，也不記錄查詢 | 能啟動它的人讀得到每份已 release 的 artifact |
| 人工校驗 | 預設不強制。審核政策設成 `all` 才會擋（D291）。`reviewer` 是呼叫者填的文字，平台不驗證身分 | 預設時，沒有人看過的內容也能 publish 與 release |
| 校驗網頁 | 全部的人共用一個權杖。連線沒有加密（D292） | 有權杖的人可以讀整個 project，也可以 publish 與 release |
| publish、release、設定、移除、註冊 | 不檢查呼叫者。`by` 由呼叫者自己填 | 能連到平台的人都能改任何 project |
| grant | 沒有申請、簽核、到期與撤銷。`control.grant` 直接寫入 | grant 只在舊路徑 `access.py` 有作用 |
| 撤回 | 沒有這個功能 | 不能讓已 release 的內容立刻消失 |
| 資料庫 | 全平台共用一個 PostgreSQL 帳號 | 程式錯誤可能讀到別的 project |
| 儲存連線 | MinIO 連線沒有加密 | 只能用在本機 |
| LLM 閘道 | 全平台共用一把金鑰 | 閘道分不出是哪個 project。平台自己的 `control.gateway_log` 有記錄 |
| 內建 plugin | 和平台在同一個行程，沒有隔離（D176） | 安全靠程式審查 |
| 服務型 plugin | 雙方都沒有身分驗證，也沒有 TLS | 內容以明文傳送。任何能連到服務的人都能呼叫它 |
| OCR、embedding 服務 | 綁在 `0.0.0.0`，沒有身分驗證與 TLS | 同一個網路的人都能使用 |
| 機密等級 | 平台不用它控管（D177） | 不能靠等級擋住內容 |

### 10.2 使用規則

1. 不要把 MCP server 改成 HTTP 對外提供。
2. 不要把儲存的埠開放到本機以外。校驗網頁要給其他電腦使用時，只在可信的內部網路，或放在 HTTPS 的 proxy 後面。
3. 不要上傳真實或機密的文件。
4. 為 project 啟用一個服務，等於把它需要的內容交給那個服務。整個 project 範圍的 Compose 會收到整個 project 的內容。
5. 不要把金鑰、內部位址或帳號寫進 repo。
6. 移除來源不等於刪除。需要刪除時，見第 10.5 節。

### 10.3 已經有的保護

| 地方 | 保護 |
|---|---|
| 開檔之前 | `kmp.safety` 檢查大小、檔頭、加密與壓縮炸彈 |
| LibreOffice | 停用 macro 與外部連結。每次用獨立的程序與暫存設定，並有時限。準備好的 profile 只轉過平台自己的小檔，複製後重新寫入保護的設定 |
| model 的使用 | 內建 plugin 只能呼叫 manifest 宣告的 model |
| 金鑰 | 只有 `gateway.py` 持有。服務收不到平台的金鑰 |
| 服務的註冊 | 擋住重複的名稱與平台自己的位址。換位址時，其他已啟用的 project 要先同意 |
| 服務的呼叫 | 不跟隨轉址。回應最多 64 MB |
| 服務的輸出 | 檢查版本、建置識別碼、宣告的型別、位置範圍、依據與檔案雜湊 |
| 服務的啟用 | 預設只對註冊它的 project 有效 |
| 發佈 | 檢查型別與引用。有工作因中斷沒完成就拒絕 |
| 校驗網頁 | 預設只聽本機。檢查 Host、Origin 與權杖。文件的內容只當成文字顯示，CSP 擋住行內程式（D292） |

### 10.4 仍然存在的風險

編號是程式註解與 `design-notes.html` 使用的威脅編號。

| 編號 | 風險 | 現況 |
|---|---|---|
| T1、T2、T3 | 有人冒充服務或平台，或看到、竄改傳輸內容 | 沒有防護 |
| T4、T6 | 服務使用未核准的 model，或填錯 model 名稱 | 需求方已接受。平台只記下服務填的值 |
| T5、T19 | 服務保存內容，或混放不同 project 的內容 | 平台看不到。靠雙方約定 |
| T7 | 服務換了程式卻不更新建置識別碼 | 平台無法發現 |
| T8 | 輸出的內容不實，或含有給 agent 的惡意指令 | 只檢查格式。人工校驗不強制 |
| T9、T10、T11、T12 | 未宣告的型別、錯誤的範圍、過大的回應、夾帶檔案 | 已有檢查 |
| T13 | 服務取一個像平台 plugin 的名稱 | 擋住同名。沒有保留 `core.` 開頭 |
| T14 | 把服務註冊到別人的 project | 不檢查身分 |
| T15 | 註冊的位址指向其他內部服務 | 只擋平台自己的位址 |
| T16 | 註冊在別人啟用後改變 | 換位址要同意。只換程式時不通知 |
| T17、T24 | 送給服務的內容超過預期 | 只能決定啟用或不啟用 |
| T18 | 慢的服務佔住 Dagster 的名額 | 只有時限 |
| T20、T21、T25 | 已撤回的內容仍查得到、留在磁碟或被引用 | 撤回未實作 |
| T22 | 查詢用的資料庫帳號權限太大 | 沒有防護 |
| T23 | Compose 沒有寫完整的依據 | 平台只檢查依據存在 |
| T26 | 引用指到取用方沒有 grant 的內容 | MCP 不檢查 grant |

文件裡的文字也會進入 LLM 的提示。惡意文件可能影響 LLM 的輸出。數字核對只能擋住沒有依據的數字與代號。

### 10.5 資料會留在哪裡

執行 `remove` 之後，下列資料仍然存在：

- 來源副本、圖片、紀錄與呼叫快取。
- 已 publish 的快照與已加工的版本。
- 已經送到 LLM 閘道或服務的內容。平台不能收回。

`run.py clean` 會刪除整個 project 與它的 `knowledge` artifact。它是給示範與測試用的。平台沒有只刪除一份來源的功能。

## 11. 沒有查證的事

- 內部主機現在的服務版本、檔案與啟動狀態。
- OCR 與 embedding 服務是否留下請求內容。程式沒有寫入紀錄檔，但沒有檢查主機。
- LLM 閘道保存哪些內容、保存多久。
- 撰寫這份文件時沒有重新執行測試，也沒有執行第 3 節的指令。
