# 校驗網頁與 API

| | |
|---|---|
| 狀態 | 已實作（2026-12-30，D292） |
| 讀者 | 校驗平台的開發者、平台開發者 |
| 程式 | `packages/kmp-platform/src/kmp_platform/review_web.py`（API）、`preview.py`（原檔轉成畫面）、`web/`（網頁） |
| 欄位 | 決定的欄位以 [`validation-handoff.md`](validation-handoff.md) 為準 |

平台附一個可以直接用的校驗網頁。網頁只用這份文件的 API，所以校驗團隊可以換成自己的畫面。

完整的欄位說明由伺服器提供：`GET /api/openapi.json`（OpenAPI 3）。

## 1. 啟動

```bash
uv run python samples/pipeline/run.py review
```

伺服器印出網址，例如 `http://127.0.0.1:8788/`。它服務 `KMP_PROJECT` 指定的一個 project。先執行過 `build` 才有內容。

| 選項 | 用途 |
|---|---|
| `--port 8788` | 換埠 |
| `--host 0.0.0.0` | 讓其他電腦連線。一定要有權杖 |
| `--name 主機名稱` | 其他電腦用主機名稱連線時，寫出那個名稱 |

讓其他電腦連線時，伺服器自動產生權杖，並印在網址的 `#token=` 後面。也可以用環境變數 `KMP_REVIEW_TOKEN` 指定，至少 16 個字元。權杖等於密碼。連線沒有加密，所以只在可信的內部網路使用，或放在 HTTPS 的 proxy 後面。

「套用修改」會重跑 pipeline，所以伺服器要有和 `build` 相同的 model 與 OCR 環境變數。

## 2. 網頁的操作

1. 「檔案與進度」列出每一頁。進度分三種：人看過、只有程式檢查、還沒看。
2. 打開一頁。左邊是原檔，右邊是讀到的內容，下面接著由它寫出的句子。
3. 先看讀到的字，再看句子。錯的就改正或刪掉。漏讀的就補上。
4. 其他的都對時，按 Enter。平台只通過畫面上已經顯示過的內容。
5. 每一頁看完後，按「套用修改」。平台重做受影響的部分，並標出新出現的內容。
6. 看新出現的內容與「跨頁的主題」。
7. 發佈，再開放給 agent。
8. 在「比較前後」用同一個查詢比較兩個版本。

| 鍵 | 作用 |
|---|---|
| Enter | 這一頁其他的都對，看下一頁 |
| ← → | 上一頁、下一頁 |
| ↑ ↓ | 選上一筆、下一筆 |
| E、X、A | 改正、刪掉、補上漏讀的內容 |
| Esc | 關閉編輯 |

改了讀到的字以後，由它寫出的句子標成「套用後會重寫」。這些句子現在不用看。

## 3. API

| 方法與路徑 | 用途 |
|---|---|
| `GET /api/project` | 檔案、每頁的進度、最近的工作 |
| `GET /api/pages/{source}/{page}` | 一頁的紀錄 |
| `GET /api/pages/{source}/{page}/original` | 一頁的原檔畫面 |
| `GET /api/pages/{source}/{page}/image` | 一頁的影像（PNG） |
| `GET /api/files/{source}` | 下載原檔 |
| `GET /api/assets/{sha}` | 紀錄裡的圖片 |
| `GET /api/records/{id}?from=200` | 大表格的下一段 |
| `GET /api/topics` | 跨頁的主題與重點 |
| `GET /api/unconfirmed` | 要由人確認的舊決定 |
| `POST /api/reviews` | 送出決定與補上的內容 |
| `GET /api/gate` | 發佈前還差什麼，以及全部的版本 |
| `POST /api/jobs`、`GET /api/job` | 開始背景工作、查進度 |
| `POST /api/releases` | 把一個版本開放給 agent |
| `POST /api/compare`、`GET /api/diff` | 比較兩個版本 |
| `POST /api/timing`、`GET /api/timing` | 每頁花的時間 |
| `POST /api/session` | 用權杖換 cookie，給瀏覽器用 |

錯誤一律是 `{"error": {"message": "…"}}`。

### 3.1 可以執行的例子

先建示範資料並啟動伺服器，見 [`samples/review_demo/README.md`](../../samples/review_demo/README.md)。然後在另一個終端機執行：

```python
import json, urllib.request

def api(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request("http://127.0.0.1:8788/api" + path, data, {"Content-Type": "application/json"})
    # 有權杖時，標頭再加 "Authorization": "Bearer <權杖>"
    return json.load(urllib.request.urlopen(req))

file = next(f for f in api("/project")["files"] if f["filename"] == "交接事項.md")
page = api(f"/pages/{file['source']}/{file['pages'][0]['page']}")
fact = next(r for r in page["records"] if r["kind"] == "fact" and "備用機" in r["payload"]["text"])
result = api("/reviews", {"schema_version": "1", "review_id": "example-001", "decisions": [{
    "target_id": fact["id"], "fingerprint": fact["fingerprint"], "action": "correct",
    "value": fact["payload"] | {"text": "冷卻水泵 PX-11 的備用機尚未完成測試，先不要切換。"},
    "reason": "和原檔不同", "reviewer": "reviewer-01",
    "seen_at": fact["decision"] and fact["decision"]["at"]}]})
print(result["accepted"], result["errors"])   # 1 []
print(api("/gate")["waiting"])                 # 還要重做幾份工作
```

### 3.2 送出決定

`POST /api/reviews` 的欄位和交接格式第 4 節相同。另有一個選填欄位：

| 欄位 | 內容 |
|---|---|
| `decisions[].seen_at` | 讀取時這一筆的 `decision.at`。沒有決定時是 `null` |

`fingerprint` 只能發現原始內容改變。別人剛改正同一筆時，`fingerprint` 不變。這時送 `approve` 會收回別人的改正。帶上 `seen_at`，平台就會拒絕，並請你重新讀取。

回覆：

| 欄位 | 內容 |
|---|---|
| `accepted` | 收下幾筆 |
| `decisions`、`additions` | 收下的決定，以及補上的內容的 id |
| `errors` | 沒有收下的每一筆：`target_id` 或 `index`、`code`、`message` |
| `warnings` | 其他紀錄可能抄了原本的字：`message` 與 `target_ids` |
| `repeated` | 這個 `review_id` 之前處理過，這是上次的結果 |

| `code` | 意思 |
|---|---|
| `changed` | 讀取之後內容或決定改變了。請重新讀取 |
| `cell` | 表格的一格不合格。另有 `row` 與 `col`，從 0 起算 |
| `refused` | 其他原因，見 `message` |

同一個 `review_id` 重送時只處理一次。伺服器在途中停止時，重送會補完。同一個 `review_id` 帶不同的內容時回 409。

### 3.3 背景工作

`POST /api/jobs` 的 `kind` 是 `apply`（重跑受影響的部分）或 `publish`（發佈並加工）。它立刻回傳。用 `GET /api/job` 查進度。

| `state` | 意思 |
|---|---|
| `running` | 進行中。`steps` 是做完的步驟，`left` 是還沒做的份數 |
| `done` | 完成 |
| `failed` | 沒有做完，或有部分失敗。原因在 `message` 與 `detail` |
| `interrupted` | 伺服器在途中停止。再開始一次就會接著做 |

一個 project 同時只有一個工作。鎖在資料庫，所以兩個伺服器也不會同時執行。`run.py build` 不使用這個鎖，請不要和網頁的工作同時執行。

發佈的檢查在平台執行，不在網頁。所以直接呼叫 API 也不能略過審核政策、待確認的決定與還沒套用的決定。

### 3.4 紀錄的狀態

| 欄位 | 意思 |
|---|---|
| `status` | `human`：人看過。`program`：程式直接讀出，沒有用到 model。`todo`：用到 model 或 OCR，還沒有人看 |
| `needed` | 審核政策是 `all` 時，發佈前要看 |
| `new` | 上次套用之後新出現 |
| `stale` | 它的依據已經修改，套用後會重寫。現在不用看 |
| `current` | 人改正後的內容。沒有改正時沒有這個欄位 |

## 4. 左邊的畫面

| 格式 | 畫面 |
|---|---|
| pptx、ppt | LibreOffice 轉成 PDF，再轉成影像。隱藏的投影片也顯示 |
| pdf | 直接轉成影像 |
| png、jpg、jpeg、webp、tif、tiff、svg | 讀取時正規化的影像 |
| xlsx、xlsm、xls、csv | 格子，附列號與欄名。隱藏的 sheet、列、欄會標出 |
| txt、md | 原文，附行號 |
| json（AAS） | 沒有畫面，因為 AAS 沒有頁。請下載原檔對照 |

- 平台把結果存在本機目錄，不寫入紀錄。第一次打開時要等轉換。
- 轉不出來時，畫面說明原因並提供下載。例如沒有安裝 LibreOffice。
- 平台把原檔的字和讀到的字比對，標出右邊找不到的地方。掃描頁與圖片沒有文字層，所以比不出來。畫面會請人自己看。
- 平台轉換檔案時用獨立的行程，並有大小與時間的上限。

## 5. 安全

- 預設只聽 `127.0.0.1`。其他位址一定要有權杖。
- 伺服器檢查 `Host`、`Origin` 與 `Sec-Fetch-Site`，擋下其他網頁送來的請求。
- 網頁把文件的內容當成文字顯示。CSP 不允許行內程式與外部資源。SVG 一律先轉成 PNG。
- 原檔只能下載，不在瀏覽器裡打開。
- 伺服器不寫存取紀錄，所以權杖與檔名不會留在紀錄檔。
- 平台**不驗證** `reviewer` 與 `by` 是誰。有權杖的人都能做全部的操作，包含開放版本。
- 機密等級只顯示，不用來控管。

## 6. 本機的檔案

都在 `out/review/`，不進 repo：

| 檔案 | 內容 |
|---|---|
| `pages/` | 原檔轉成的畫面。它含文件的內容，請和原檔一樣保管 |
| `<project 的 key>/jobs.json` | 背景工作的狀態 |
| `<project 的 key>/submissions/` | 每個 `review_id` 的結果 |
| `<project 的 key>/timing.jsonl` | 每頁開啟、離開與通過的時間 |

`run.py clean` 不刪除這個目錄。

## 7. 限制

- 伺服器把整個 project 的紀錄留在記憶體。每次有新的決定時重讀一次。實測：24,622 筆要 2.7 秒，280,552 筆要 24.6 秒。內容達到數十萬筆時要改寫。
- 試算表的畫面最多 5,000 列、256 欄。更大的表請下載原檔對照。
- 平台只知道一次執行有沒有用 model。所以同一次執行寫出的內容全部算「還沒看」，包含程式由表格寫出的句子。
- Markdown 裡的 HTML 區塊不會讀進紀錄。畫面把它標成右邊找不到。
- 重點的標題在發佈時寫出審核狀態：「未經審核」或「已經人工審核」。只改標示的兩個版本，比較時算相同。發佈之後才看過的內容，要再發佈一次才會改標示。
