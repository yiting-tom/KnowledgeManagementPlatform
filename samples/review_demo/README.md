# 校驗的示範與試做資料

5 份合成的檔案，用來走一次完整的校驗流程，也用來量校驗要花多久。內容全為虛構。

**這份資料刻意放入 7 個錯。** model 與 OCR 都是假的，每次都出一樣的錯。所以這份資料能測網頁與流程，不能測真的 model 有多準。

| 檔案 | 內容 |
|---|---|
| `demo.py` | 建資料、開網頁、核對結果 |
| `evaluate.py` | 比較 agent 查校驗前與校驗後的版本 |
| `files/` | 5 份檔：pptx 3 頁、掃描的 pdf 2 頁、png、xlsx、md |

## 走一次

需要 `deploy/compose.yaml` 的三個服務與 LibreOffice。不需要 model 與 OCR 服務。

```bash
uv run python samples/review_demo/demo.py build     # 處理檔案，開放校驗前的版本
uv run python samples/review_demo/demo.py review    # 開網頁。按 Ctrl-C 結束
uv run python samples/review_demo/demo.py check     # 校驗後的版本開放之後，核對結果
uv run python samples/review_demo/demo.py clean     # 刪除示範的 project
```

`build` 會刪掉同名的 project 再重建。project 的名稱是 `review-demo`，可以用 `KMP_PROJECT` 換。

`build` 在開放校驗前的版本之後，把審核政策設成 `all`。所以校驗後的版本要全部看過才能發佈。

`check` 核對：

- 每個錯的值消失，對的值出現。
- 沒改的句子不變。
- 每個人在每一頁花的秒數。

## 給 2 到 3 個人試做

1. 每個人試做前執行一次 `build`，資料會回到開始的樣子。先把上一個人的 `check` 結果存起來。
2. 告訴試做的人：「請對照原檔，找出錯的地方並改正，全部看完後發佈，並開放給 agent。」不要說有幾個錯。
3. 時間到或做完時，執行 `check`。有 X 的是漏看的錯。
4. 沒有做完就停止時，`check` 比對的是同一個版本，所以每個錯都是 X。這時在網頁看停在哪一頁。

答案用 `demo.py answers` 印出。試做的人先不要看。

## 比較 agent 的回答

校驗後的版本開放之後執行：

```bash
uv run python samples/review_demo/evaluate.py --standin                # 用固定規則代替 model，檢查程式能跑
uv run python samples/review_demo/evaluate.py --model 名稱 --repeat 3   # 真的 model。需要 KMP_GATEWAY_URL 與 KMP_GATEWAY_KEY
```

10 題：7 題各考一個放入的錯，3 題是對照題。程式啟動真的 MCP server，讓 agent 分別查兩個版本。它記錄答對數、出處是否正確，以及呼叫次數。

預估呼叫 model 的次數：每題每個版本 2 到 4 次，上限 8 次。`--repeat 1` 是 40 到 80 次，最多 160 次。`--repeat 3` 是 120 到 240 次，最多 480 次。這是設計者的估計，還沒有用真的 model 跑過。用 `--plan` 只印出估計。

結果寫到 `out/review-evaluate-<標籤>.json`，不含 model 的名稱。
