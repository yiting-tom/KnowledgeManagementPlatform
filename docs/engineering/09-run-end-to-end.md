# 從 clone 到 agent 查詢：給 agent 的步驟

這份文件給 agent 照著做。人也可以照著做。做完之後，原始檔案會變成 agent 經 MCP 查得到的知識，而且內容經過校驗。

每一步都寫了指令、成功時看到什麼、失敗時怎麼辦。**上一步沒有成功，就不要做下一步。**

## 0. 規則

1. 金鑰只放環境變數，或 repo 以外的檔案。不要寫進 repo，也不要印出來。
2. 不要替人核准真實的內容。你可以列出內容、整理人的決定、提交人已經做的決定。只有第 4 節的示範檔可以由你全部核准。
3. 不要執行 `docker compose … down -v`。它會刪除全部資料。
4. `run.py clean` 會刪除整個 project 與它的 artifact。只對你自己建的測試 project 使用。
5. 缺少服務的位址或金鑰時，停下來問使用者。不要猜。

## 1. 檢查需要的東西

```bash
python3 --version && uv --version && docker info --format '{{.ServerVersion}}'
```

| 需要 | 什麼時候需要 |
|---|---|
| Python 3.11 以上、`uv`、Docker | 一定要 |
| model 閘道（OpenAI 相容的 `/v1/chat/completions`） | 一定要。沒有設定時，`build` 在上傳前就停下 |
| OCR 服務 | 檔案是 pdf、圖片、ppt，或有圖片的 pptx、md |
| embedding 服務 | 用意思搜尋時。沒有時只能用關鍵字搜尋 |
| LibreOffice 24.8.4 以上 | 檔案是 ppt 或 xls |

向使用者要這四個值：`KMP_GATEWAY_URL`、`KMP_GATEWAY_KEY`、`KMP_OCR_URL`、`KMP_EMBED_URL`。後兩個可以沒有。

閘道要提供 plugin 使用的 model。用下面的指令列出名稱，請使用者確認閘道都有：

```bash
grep -h "^model:" plugins/*/defaults.yaml | sort -u
```

這個指令要在第 2 節 clone 之後，在 repo 的根目錄執行。

## 2. 安裝與啟動

```bash
git clone https://github.com/yiting-tom/KnowledgeManagementPlatform.git
cd KnowledgeManagementPlatform
uv sync
docker compose -f deploy/compose.yaml up -d
```

等三個儲存都可以使用。這個指令成功時印出「儲存可以使用」：

```bash
uv run python -c "
from kmp_platform import config, control
control.init(); config.s3().list_buckets(); config.milvus().list_collections(); print('儲存可以使用')"
```

失敗時，等 30 秒再試。Milvus 第一次啟動可能要一分鐘以上。仍然失敗時，看 `docs/operations/runbook-dev-storage.md`。

設定環境變數。每開一個新的 shell 都要重做：

```bash
export KMP_GATEWAY_URL=<閘道的位址，不含 /v1>
export KMP_GATEWAY_KEY=<金鑰>
export KMP_OCR_URL=<OCR 服務的位址，沒有就不設定>
export KMP_EMBED_URL=<embedding 服務的位址，沒有就不設定>
```

## 3. 流程

```text
原始檔案 → build → 校驗 → build → release → agent 經 MCP 查詢
```

| 步驟 | 做什麼 | agent 讀得到嗎 |
|---|---|---|
| `build` | 執行 pipeline，產生紀錄，publish 並加工 | 還不行 |
| 校驗 | 人在網頁上通過、退回、改正或補上內容 | 還不行 |
| 再 `build` | 只重做受影響的部分，publish 並加工校驗後的內容 | 還不行 |
| `release` | 選擇給 agent 讀的版本 | 可以 |

## 4. 先用示範檔走一次

示範檔是合成的，不需要 OCR。先走通這一次，再用真的檔案。

### 4.1 執行 pipeline

```bash
export KMP_PROJECT=first-run
uv run python samples/pipeline/run.py build samples/all-formats/md-metrology-guide.md samples/all-formats/csv-tester-results.csv
```

成功時：處理報告寫 `complete 2`，`failed` 是空的清單，結束碼是 0。

### 4.2 要求全部看過才能 publish

```bash
uv run python samples/pipeline/run.py review-policy all
```

成功時：印出「審核政策：all」，以及每個檔還有幾筆沒有人看過。

### 4.3 改正一個值

示範檔的校正週期是 14 天。這裡把它改成 15，用來確認改正會傳到 agent。

```bash
uv run python - <<'PY'
import copy, os
from kmp_platform import control, review, storage
project = os.environ["KMP_PROJECT"]
key = control.data_project(project)["key"]
table = next(r for r in storage.records(key, "extract") if r["type"] == "core/node.table@0" and "校正週期" in r["payload"]["text"])
value = copy.deepcopy(table["payload"])
cell = next(c for c in value["cells"] if c["text"] == "14")
cell["text"] = "15"  # 只改格子的文字，平台會重算其他重複的內容
review.submit(project, table["id"], "correct", fingerprint=table["version"]["fingerprint"], value=value, reason="示範改正", reviewer="demo")
print("已提交改正")
PY
```

### 4.4 重做受影響的部分

```bash
uv run python samples/pipeline/run.py build
```

**這一步會停下來，結束碼是 1，這是正常的。** 訊息寫「沒有發佈」，並列出還沒有人看過的內容。pipeline 已經用改正後的值重做完成。

先改正，再看其他內容。原因是 model 會由改正後的內容寫出新的事實。

### 4.5 看過其他內容並核准

```bash
uv run python - <<'PY'
import os
from kmp_platform import control, review, storage
project = os.environ["KMP_PROJECT"]
key = control.data_project(project)["key"]
todo = review.unreviewed(project)
records = storage.latest(key, [r["target_id"] for r in todo])
for r in todo:
    p = records[r["target_id"]]["payload"]
    print(r["filename"], r["pages"], r["type"], "|", (p.get("text") or p.get("statement") or p.get("label") or "")[:80].replace("\n", " / "))
# 只有示範檔可以這樣全部核准。真的檔案要由人看過
done = review.submit_many(project, [r | {"action": "approve"} for r in todo], reason="示範", reviewer="demo")
print("核准", len(done["accepted"]), "筆，不合格", len(done["errors"]), "筆")
PY
```

成功時：不合格是 0 筆。

### 4.6 publish 與 release

```bash
uv run python samples/pipeline/run.py build
uv run python samples/pipeline/run.py release $KMP_PROJECT/knowledge
```

成功時：第一個指令的結束碼是 0。第二個指令印出「已 release」與版本。

第一個指令仍列出沒有看過的內容時，回到 4.5 節。

### 4.7 經 MCP 查詢

這個程式和 agent 用同一個 MCP server。它確認 agent 讀到改正後的值：

```bash
uv run python - <<'PY'
import asyncio, os, re, sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
artifact = os.environ["KMP_PROJECT"] + "/knowledge"
async def main():
    server = StdioServerParameters(command=sys.executable, args=["-m", "kmp_platform.mcp_server"], env=dict(os.environ))
    async with stdio_client(server) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        res = await s.call_tool("search", {"artifact": artifact, "text": "校正週期", "top_k": 5})
        text = "\n".join(c.text for c in res.content)
        print(text[:1500])
        assert re.search(r"15\D{0,8}天", text) and not re.search(r"14\D{0,8}天", text), "沒有查到改正後的值，或舊的值還在"
        print("agent 讀得到改正後的值")
asyncio.run(main())
PY
```

成功時：最後一行是「agent 讀得到改正後的值」。

### 4.8 清除示範

```bash
uv run python samples/pipeline/run.py clean
```

## 5. 用使用者的檔案

校驗用網頁做，見 5.1 節。沒有瀏覽器時用 Python 函式，見 5.2 節。

### 5.1 用網頁校驗

1. 換一個 project 名稱：`export KMP_PROJECT=<名稱>`。
2. 執行 `build <檔案…>`。支援的格式見 [02-general-pipeline.md](02-general-pipeline.md)。
3. 看處理報告。狀態不是 `complete` 的檔，把原因告訴使用者。
4. 執行 `release $KMP_PROJECT/knowledge`，留下校驗前的版本。之後才能比較前後。這個版本還沒有人看過，但 agent 已經讀得到。使用者不接受時，跳過這一步。
5. 執行 `review-policy all`。使用者不要求全部看過時，跳過這一步。
6. 開網頁，並把印出的網址交給人：

```bash
uv run python samples/pipeline/run.py review
```

7. 人在網頁上逐頁校驗、套用修改、發佈、開放給 agent，並比較前後。**這些動作由人做，你不要代替。**
8. 用第 6 節接上 agent。

網頁預設只有這台電腦打得開。給其他電腦用的方法與風險見 [`review-api.md`](../interfaces/review-api.md) 第 5 節。

網頁的工作進行中時，不要執行 `run.py build`。

### 5.2 用 Python 函式校驗

1. 換一個 project 名稱：`export KMP_PROJECT=<名稱>`。
2. 執行 `build <檔案…>`。支援的格式見 [02-general-pipeline.md](02-general-pipeline.md)。
3. 看處理報告。狀態不是 `complete` 的檔，把原因告訴使用者。
4. 執行 `review-policy all`。使用者不要求全部看過時，跳過這一步。
5. 用 4.5 節前半段的程式列出內容，**刪掉核准的那兩行**。把內容交給人看，並附檔名與頁。
6. 依人的決定提交。提交的方式見下表。先處理讀錯的內容，執行 `build`，再看 model 寫的內容。
7. 重複 `build` 與校驗，直到 `build` 的結束碼是 0。
8. 執行 `release`，再用第 6 節接上 agent。

| 人的決定 | 怎麼提交 |
|---|---|
| 內容正確 | `review.submit(..., "approve", ...)`，或 `review.submit_many` |
| 內容有錯 | `review.submit(..., "correct", value=完整的內容, ...)` |
| 不要這筆 | `review.submit(..., "reject", ...)` |
| 漏讀了一段 | `review.add(project, 來源id, type, payload, {"page": 頁碼}, ...)` |

每次都要帶 `reason` 與 `reviewer`。`reviewer` 寫實際做決定的人。完整規則見 [05-operate-and-test.md](05-operate-and-test.md) 4.4 節。

檔案有新版時，執行 `build --replace <新檔>`。沒有改變的內容會沿用之前的決定。訊息提到「待確認」時，用 `review.unconfirmed(project)` 列出來，請人確認。

## 6. 接上 agent

```bash
claude mcp add kmp-knowledge -- uv run --directory <repo 的絕對路徑> python -m kmp_platform.mcp_server
```

啟動 MCP server 的環境也要有 `KMP_EMBED_URL`，否則只能用關鍵字搜尋。怎麼查詢見 [04-artifacts-and-mcp.md](04-artifacts-and-mcp.md) 第 2 節。

## 7. 常見的失敗

| 看到什麼 | 原因 | 怎麼做 |
|---|---|---|
| 「模型閘道沒有設定」 | 沒有 `KMP_GATEWAY_URL` 或 `KMP_GATEWAY_KEY` | 向使用者要，設定後重跑 |
| 「OCR 服務沒有設定」 | 有需要 OCR 的檔 | 設定 `KMP_OCR_URL`，或先不放這些檔 |
| 服務中斷，沒有發佈 | 閘道、OCR 或 embedding 連不上 | 恢復後執行 `build`，不必帶檔案。已完成的部分不重做 |
| 「審核政策是 all」 | 還有內容沒有人看過 | 依第 5 節請人看 |
| 「人的決定還沒有用在這份成品」 | 提交後還沒有重跑 | 執行 `build` |
| 「fingerprint 和現行的原始紀錄不同」 | 內容在你讀取之後改變了 | 重新讀取，再提交 |
| MCP 查不到 artifact | 還沒有 release | 執行 `release` |

## 8. 現在的限制

- 校驗網頁不驗證校驗人的身分，只記錄他填的名字。連線沒有加密。
- 綜合知識的文字仍會寫「未經審核」，即使人已經看過。以查詢結果的 `review` 欄為準。
- MCP server 只能從同一台機器啟動，而且沒有檢查取用權限。不要用它提供機密內容給沒有權限的人。
- 這份文件的第 4 節在新的 clone 上執行過。當時用固定回覆的替身代替 model，沒有用 OCR 與 embedding。三個儲存容器當時已經在執行，所以沒有測到第一次啟動。
