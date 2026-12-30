# 預設 pipeline

這個目錄是一條可以直接使用的 pipeline。它把 PPT、PPTX、PDF、XLS、XLSX、XLSM、CSV、TXT、MD 與影像檔（含 SVG）整理成依主題分頁的 OKF 成品。有需求的人再改設定、換掉一段，或只取用成品。

```
PPT(X)／PDF／XLS(X)／CSV／TXT／MD／影像 → Extract → Densify（頁單元、原子事實）→ core.cluster.topics → core.synthesize.topics
         → core.compose.knowledge             → topics、insights、evidence ┐
         → core.compose.sheets（資料清單）    → sheets、sheet_cards        ┴→ <project>/knowledge
<project>/knowledge → 平台加工 → 另加 okf_bundle、okf_links、okf_catalog（OKF 頁）與 rag_chunks（檢索段落）
```

契約、設定與限制的完整說明見 [`docs/engineering/02-general-pipeline.md`](../../docs/engineering/02-general-pipeline.md)。決策見根目錄 `design-notes.html` 的 D197–D204。16 種格式、Cluster 與 Synthesize 的改動見 D220–D232。程式彙整見 D248。AAS 的 JSON 見 D289、D249。

## 檔案

| 檔案 | 內容 |
|---|---|
| `run.py` | `build`、`sources`、`accept`、`restore`、`remove`、`rebuild`、`release`、`profile`、`review`（校驗網頁）、`review-policy`、`query`、`clean`。要裝的 plugin 在 `PLUGINS`，設定在 `PROFILE` |
| `measure.py` | 量測一次 build 的數字，寫到 `out/pipeline-<標籤>.json`。`--standin` 以確定性的替身代替 model，只檢查整條路徑 |
| `compare_search.py` | 檢索比較：OKF 的 `search`、之前的 `chunks`、平台的 `rag_chunks` 的命中名次。不呼叫 model |
| `score.py` | 分群的評分：BCubed precision、recall、F1，「舊單元留在原群」的比例，單一來源主題的比例，各來源佔擬主題批次的比例，兩次執行的 ARI。只用標準函式庫 |
| `grade.py` | 對照 `samples/formats/` 每一組的 `expected.json` 評分。只讀資料，不呼叫 model |
| `bench.py` | 同一組重複執行 N 次（`runs`），或只重跑 Cluster、Synthesize 量參數（`sweep`）。避開快取。結果寫到 `out/bench/`。它會刪掉整個 project，所以 `KMP_PROJECT` 要以 `formats-` 開頭 |
| `stage9.py` | 單項量測：文字頁大小、第二層核對、同義的主題名稱、跨批的 conflict、長擷圖切片、數字核對放過的錯誤。結果見 [`general-pipeline-stage9.md`（舊版）](https://github.com/yiting-tom/KnowledgeManagementPlatform/blob/b7acd51/docs/experiments/general-pipeline-stage9.md) |

## 跑一次

需要 `deploy/compose.yaml` 的三個服務與模型閘道。pdf、影像檔（含 svg）、ppt、含圖片的 pptx 與 md 另需 OCR 服務（`KMP_OCR_URL`）。閘道的位址與金鑰只放在環境變數。

```bash
docker compose -f deploy/compose.yaml up -d
set -a; . ~/.config/kmp/gateway.env; set +a        # KMP_GATEWAY_URL、KMP_GATEWAY_KEY
uv run python samples/pipeline/run.py build samples/sample-01.pptx samples/sample-02.pptx
uv run python samples/pipeline/run.py release pipeline-demo/knowledge   # 選擇取用方讀的版本，預設是最新發佈的
uv run python samples/pipeline/run.py query
uv run python samples/pipeline/run.py build samples/sample-03.pptx   # 加一份文件：舊的群沿用，只問新的單元
uv run python samples/pipeline/run.py clean
```

- Project 名稱預設 `pipeline-demo`。用環境變數 `KMP_PROJECT` 換。
- 換成自己的文件時，只要換掉 `build` 後面的路徑。
- 實跑紀錄（2026-12-18，真實模型）：sample-01、sample-02 約 6 分鐘，9 群、131 筆知識。加入 sample-03 約 3 分鐘，18 群。見 [`default-pipeline.md`（舊版）](https://github.com/yiting-tom/KnowledgeManagementPlatform/blob/b7acd51/docs/experiments/default-pipeline.md) E5、E6。
- `build` 只上傳已裝的 Extract plugin 宣告的 17 種副檔名：ppt、pptx、pdf、xls、xlsx、xlsm、csv、txt、md、json（只限 AAS）、png、jpg、jpeg、webp、tif、tiff、svg。
- 外部工具：ppt、xls、xlsx 內的 EMF 與 WMF 圖片要 LibreOffice（`soffice`）。svg 用 Python 套件 `resvg_py` 轉圖，沒有時用 LibreOffice。沒有工具時：

  | 檔 | 結果 |
  |---|---|
  | ppt、xls | 拒收 `converter_missing`，處理報告列出這個檔 |
  | xlsx 內的 EMF、WMF 圖片 | 略過這張圖，warning `unsupported_image` |
  | svg | 只有文字，warning `svg_render_failed` |
  | pptx | 不轉圖，warning `render_unavailable`。讀不到圈、框、底線與勾選，其他內容照常處理 |

  在有工具的機器上用 `KMP_NO_TOOLS=1` 重現沒有工具的情況。細節見 [`docs/engineering/02-general-pipeline.md`](../../docs/engineering/02-general-pipeline.md)。
- `build` 發佈每份成品（內容版本），再從它做出加工版本。OKF 頁、檢索段落與向量在加工時做。沒有轉換的資料與原因在結束時印出。加工失敗時，例如 embedding 服務不在線，內容版本還在。排除原因後執行 `run.py rebuild`，它只重做加工，不重新發佈。換 embedding model 後也執行它（D235）。
- LLM、OCR、embedding 服務短暫中斷時，`build` 與 `rebuild` 自動等待，並在 stderr 印出「暫時無法使用，幾秒後再試」。約 5 分鐘內恢復時不用動手。超過時 `build` 不發佈，以結束碼 1 結束（D247、D253）。它印出哪個服務、幾個單位、哪些檔案。已完成的單位已提交。服務恢復後再執行一次 `build`（不必帶檔案），就會補跑。不論斷線幾次，單位都不會記為失敗。
- 同一份檔案每次都讓服務當掉時，它會一直擋住發佈。請選一個：
  - 用修好的檔取代它：`build --replace 檔案`。
  - 還原它的舊版：`restore 來源id`，再執行 `build`。
  - 斷線的是選用的 plugin 時，在 `PROFILE` 關閉它，執行 `profile`，再執行 `build`。
  - 沒有修好的版本時，移除它：`remove 來源id`，再執行 `build`。說明見「移除一份來源」。
  - 必要的 plugin（例如 `core.extract.ocr`）不能關閉。
- `build` 不做 release。`build` 結束時印出每份成品的 release 命令，版本是 `<內容版本>-b<N>`，例如 `2026-12-25.1-b1`。資料提供者執行 `run.py release <成品名> [版本]` 之後，取用方才讀得到那個版本。再跑一次 `build` 時，取用方仍讀已 release 的版本。要退回舊版時，release 舊的版本（D236）。
- `build` 發佈一份成品 `<project>/knowledge`。它有知識部件 `topics`、`insights`、`evidence`，資料清單的 `sheets`（rdb）與表卡 `sheet_cards`，處理報告 `report`，以及平台加工時產生的 `okf_bundle`、`okf_links`、`okf_catalog`、`rag_chunks`（D237）。只有 `rag_chunks` 有向量。
- 2026-12-25 之前的版本發佈三份成品：`okf-knowledge`、`rag-knowledge`、`naive-rag`。它們不再更新，也不會自動刪除。讀它們的程式要改讀 `knowledge`。`clean` 會一起刪掉它們。

主題頁的路徑是 `topics/topic/<主題名稱>.md`。一頁有三部分：

1. 欄位表：`title`、`description`（這個主題的摘要，沒有摘要時不寫）、`members`（成員數）、`review: none`。
2. 「段落」一節裡的知識：標題寫「摘要」「重點」「衝突」，並標明「模型綜合，未經審核」。程式寫的彙整標明「程式彙整，未經審核」。人看過的標明「已經人工審核」。
3. 同一節裡的依據：群裡的每筆原子事實，標題是出處。每段都帶來源註腳。

## 文件改版

上傳的檔和已上傳的檔同名、內容不同時，`build` 要你選一個。沒有選時，`build` 說明兩個選項後停下，整批都不上傳。

```bash
uv run python samples/pipeline/run.py build --replace 新版/報告.pptx     # 取代同名的舊版
uv run python samples/pipeline/run.py build --keep-both 新版/報告.pptx   # 兩份都有效
uv run python samples/pipeline/run.py sources                            # 查來源 id、狀態與取代的關係
uv run python samples/pipeline/run.py build --replace=v_1a2b3c4d5e6f 報告-1月.pdf   # 改了檔名或格式：指定取代哪一份
uv run python samples/pipeline/run.py accept v_1a2b3c4d5e6f              # 新版有 error：看過處理報告後接受它，立刻切換
uv run python samples/pipeline/run.py restore v_1a2b3c4d5e6f             # 還原被取代或移除的來源
uv run python samples/pipeline/run.py remove v_1a2b3c4d5e6f              # 移除一份來源：停用，不刪除
uv run python samples/pipeline/run.py build                              # accept 之後發佈新的內容。restore 之後處理一次，成功才切換
```

- 新版處理成功後，舊版才停用。成功的意思是：這個檔的 Extract 與 Densify 的每個 plugin 都成功，沒有 error 級的 check，而且有輸出。選用的 plugin 也算。warning 與 info 不擋。
- 新版失敗或還沒處理完時，舊版維持有效。處理報告在新版那一列寫 `supersede_waiting`，列出擋住的 plugin、check 的代碼與數量，以及可以用的命令。`build` 結束時也會列出還沒生效的新版。
- 有 error 或選用的 plugin 失敗時，先看處理報告。可以接受缺少的內容時，執行 `accept`。不想要這個新版時，執行 `remove`，舊版維持有效，不用重做。
- 必要的 plugin 失敗、還沒處理完或沒有輸出時，`accept` 會拒絕並說明原因。
- 切換之後，已 publish 與 release 的版本不變。`build` 會發佈新的版本。你執行 `release` 之後，取用方才讀到新內容。
- 切換之後 Cluster 或 Compose 失敗，而它的舊輸出仍指到舊版時，`build` 不發佈，並印出原因。Synthesize 失敗時照常發佈，但不含引用舊版的知識（D260）。
- 舊版保留在平台上，可以還原。還原也套用同樣的規則，包含 error 的規則。
- 一份舊版只能被一個新版取代。還沒處理完就要再改版時，取代最後上傳的那一版。`--replace` 會自動選它。
- 新版不會自動撤回已 release 的內容。

決策見 `design-notes.html` 的 D250–D252。測試見 `tests/test_supersede.py`。

## 移除一份來源

不要一份檔案時，執行 `remove 來源id`，再執行 `build`。來源 id 用 `sources` 查。

**移除只停用，不刪除。** 檔案的副本、處理結果、已發佈與 release 的版本都還在平台上。`build` 發佈的新版本沒有它的內容。你 `release` 新的版本之後，取用方預設讀的內容才會改變。鎖定舊版本的取用方仍讀得到它。

- 移除等待取代舊版的新版時，舊版維持有效。
- 有新版在等待時，不能移除舊版。整份文件都不要時，先移除新版，再移除舊版。
- 移除有效的版本時，更早的舊版不會自己回來。
- 已被取代、已移除或不存在的來源，`remove` 拒絕並說明原因。
- 移除最後一份來源後，`build` 發佈空的內容。
- 移除後再上傳同名或同內容的檔，`build` 當成新文件處理，不用選。
- 反悔時執行 `restore 來源id`，再執行 `build`。沒有舊版在等時，還原的檔立刻生效，不等處理成功。已經有另一份同名的檔時，`restore` 拒絕。先移除那一份。
- 處理報告不列已移除的來源。`sources` 列出它，狀態是「已移除」。
- 它的斷線紀錄不再擋住發佈。

決策見 `design-notes.html` 的 D254。測試見 `tests/test_remove.py`。

## 圖片的成本

預設的 `PLUGINS` 裝了讀圖片的四個 plugin：`core.extract.ocr`、`core.extract.figure_type`、`core.extract.figure`、`core.extract.table_image`。影像檔（png、jpg、jpeg、webp、tif、tiff）的知識只來自它們。它們也讀 pptx、pdf、md 內的圖片，所以這些格式多出下列呼叫。

每張圖片的呼叫：

| Plugin | 呼叫 | 次數 | 不送出的圖片 |
|---|---|---|---|
| `core.extract.ocr` | OCR 服務 | 每張不同的圖片 1 次。gateway 以影像的 sha256 快取，同一張圖只算一次 | 短邊小於 16 px（`min_side`）。整頁影像 `page_image`（`page_images: False`） |
| `core.extract.figure_type` | 視覺 model | 每張圖片 1 次 | 佔頁面小於 0.3%（`min_area`，單獨上傳的影像不看）。短邊小於 16 px |
| `core.extract.figure` | 視覺 model | 每張分類過的圖片 1 次。描述漏掉 OCR 的字、多寫了數值，或圖表的數值沒有寫出名稱時，合併成 1 次重問，留下較好的一次。model 回答看不到圖片時最多再問 2 次 | 同上。類型是 `logo`（裝飾圖、圖示）的不描述 |
| `core.extract.table_image` | OCR 服務的表格辨識（不是 model） | 類型是 `table` 的圖片 1 次 | 其他類型 |

pdf 的每一頁另有一張 `page_image`，預設的 pipeline 不送它去 OCR（D267）。`run.py` 的 `PROFILE` 把 `core.extract.ocr` 的 `page_images` 設成 `False`。

- 理由：整頁影像的 OCR 只有整頁解讀 `core.extract.page` 讀，它不在預設清單。Densify 不讀它。
- 掃描的 pdf 不受影響：文字由 `core.extract.pdf` 經 OCR 服務的 `/document` 讀出。
- 代價：檢視頁（`show.py`）不再列出 pdf 的整頁 OCR。整頁影像的 warning `ocr_low_confidence` 也不再出現。處理報告比對相近的檔時，不再計入整頁 OCR 的文字。
- 加裝 `core.extract.page` 時，把 `page_images` 改回 `True`。plugin 的預設值是 `true`。
- 既有的 project 沿用建立時的設定。要套用時執行 `run.py profile`，再執行 `run.py build`。

repo 樣本多出的呼叫（以 `core.extract.pptx` 與樣本的 `expected.json` 計算。視覺 model 的描述次數取決於分類的結果，表中是不含重問的上限）：

| 樣本 | 頁數 | 圖片 | OCR | 分類（VLM） | 描述（VLM） |
|---|---|---|---|---|---|
| `sample-01.pptx` | 9 | 2 | 2 | 2 | 最多 2 |
| `sample-02.pptx` | 10 | 19 | 19 | 19 | 最多 19 |
| `sample-02-v2.pptx` | 10 | 19 | 19 | 19 | 最多 19 |
| `sample-03.pptx` | 12 | 13 | 12（2 張相同） | 12（1 張小於 `min_area`） | 最多 12 |
| `sample-04.pptx` | 6 | 4 | 4 | 3（1 張小於 `min_area`） | 最多 3 |
| `sample-pdf-01.pdf` | 5 | 1 | 1 | 1 | 最多 1 |

`sample-02-v2` 與 `sample-02` 的圖片相同時，gateway 的快取命中，不再呼叫。

圖表（類型 `chart`）的數值配給誰：

- 描述有時只列數值，沒有寫出類別的名稱。OCR 的文字依高度排列，和類別的順序不同。Densify 依 OCR 配對時會配錯。
- `core.extract.figure` 檢查描述的表格。數值沒有名稱時重問一次。有名稱的描述優先留下。
- 重問後仍沒有名稱時，記 warning `figure_values_unpaired`，payload 的 `unpaired` 列出這些數值。
- `core.densify.facts` 不把這些數值送給 model，也不送同一張圖的 OCR 讀到的數字。程式把這些數值寫成一筆事實，並註明沒有對應的項目，排列的順序也沒有意義。
- 其他類型的圖不檢查。例如投影片截圖裡的圖表，類型是 `slide_screenshot`。
- 測試見 `tests/test_chart_pairs.py`。

關掉的方法：

- 圖片分類、圖片描述、貼圖表格是選用的 plugin。在 `PROFILE` 把它們設成 `enabled: False`，再執行 `run.py profile`。例：`"core.extract.figure": {"enabled": False}`。只關圖片描述時，圖片只留 OCR 的文字。只關圖片分類時，每張圖都用 `other` 的提示詞描述。
- OCR 不是選用的 plugin，profile 不能關它（設定時回報「不是選用部件」）。理由：OCR 失敗時描述沒有依據，品質會無聲下降。要完全不讀圖片時，從 `PLUGINS` 拿掉 `extract_ocr`、`extract_figure_type`、`extract_figure`、`extract_table_image`，也從 `PROFILE` 拿掉 `core.extract.ocr`（沒有安裝的 plugin 不能有設定）。這時影像檔沒有知識。
- 只想少送小圖時，調高三個 plugin 的 `min_side`，或調高圖片分類與描述的 `min_area`。

沒有設定服務時，`run.py build` 在上傳前停下，印出缺哪一個環境變數、影響哪些檔，結束碼是 1：

- `KMP_OCR_URL`：pdf、影像檔（含 svg）、ppt、含圖片（`ppt/media/`）的 pptx、含 `data:` 圖片的 md 需要它。
- `KMP_GATEWAY_URL`、`KMP_GATEWAY_KEY`：裝了呼叫 model 的 plugin 時，每一種格式都需要它們。

## 簡報上的標記與顏色

預設的 `PLUGINS` 裝了 `core.extract.render` 與 `core.extract.marks`（D290）。它們讀 pptx 與 ppt 上的圈、框、箭頭、勾選與燈號。其他格式不受影響。

多花的成本，用合成的簡報與真的 model 量過，各 3 次的平均。只算 Extract 與 Densify：

| 簡報 | LLM 呼叫 | 秒數 | 其中 LibreOffice |
|---|---|---|---|
| 15 頁，有 52 項標記 | 22 變成 22.3 | 7.3 變成 13.4 | 5.2 |
| 10 頁，有 33 項標記 | 16 變成 16 | 6.7 變成 12.1 | 4.8 |
| 8 頁，只有裝飾 | 10 變成 10 | 2.5 變成 7.2 | 4.4 |

加上一份 PDF，五份合計的時間是 1.44 倍，超過事先訂的 1.3 倍。需求方 2026-12-30 仍決定預設打開。

這些秒數在加速轉圖之前量。之後 LibreOffice 每份約 3 到 3.5 秒。每台電腦第一次轉檔會多約 2 秒。

- 只有文字、表格與圖表的簡報不啟動 LibreOffice。
- 沒有 LibreOffice 時，`build` 照常完成。燈號與底色仍讀得到。
- 程式判斷的標記，每一個都寫進事實，例如「文件用圈標出『晚上九點』」。標記在空的儲存格時，寫在表格那一列，例如「目前情形：紅色方塊」。程式不解釋意思。

關掉的方法：在 `PROFILE` 加下列設定，再執行 `run.py profile` 與 `run.py build`。

```python
"core.extract.render": {"enabled": False},
"core.extract.marks": {"enabled": False},
```

只關 `core.extract.render` 時，不用 LibreOffice，仍有燈號與底色。

**已經有內容的 project 換成新版時**，下一次 `build` 會重做這些：

- 每份 pptx 與 ppt：Extract 的每個相關 plugin 與 Densify 重做。
- 其他格式：重做 `core.extract.blocks` 與 `core.densify.facts`，並新做 `core.extract.marks`。提示沒有改變，所以命中閘道的快取，事實也相同。
- 分群、綜合與成品：事實改變時重做，所以主題與重點可能改變。
- 提示與影像沒有改變的呼叫命中閘道的快取，不再呼叫。
- 已經 publish 與 release 的版本不變。

後來才裝 LibreOffice 時，處理過的檔不會自動重做。方法見 [`docs/engineering/05-operate-and-test.md`](../../docs/engineering/05-operate-and-test.md) 第 7 節。

## 三種調整層次

### (a) 只改設定

改 `run.py` 的 `PROFILE`，再執行 `run.py profile` 與 `run.py build`（不帶檔案）。設定只寫要覆蓋的鍵。`set_profile` 每次存整份設定。

```python
PROFILE = {
    "core.cluster.topics": {
        "unit": "page",                     # 以頁分群，不用原子事實
        "assign": {"prompt": "……自己的歸類提示詞，可用 {topics}、{units}……"},
    },
    "core.synthesize.topics": {"enabled": False},   # 關掉綜合：主題頁只列依據
}
```

- 每個 plugin 的設定項目與預設值在 `plugins/<目錄>/defaults.yaml`。設定先經 `config_schema` 檢查。
- 輸出的格式、知識的種類與程式核對寫在程式裡，設定改不了。
- 改了設定的 plugin 會重跑。gateway 的快取讓相同的提示不再送出。

### (b) 換掉一段

自己寫同一個階段的 plugin，輸出同樣的形狀，再用設定關掉內建的那一個。下面的例子以頁標題分群，不呼叫 model。

`my_cluster/manifest.yaml`：

```yaml
name: team.cluster.by_title
version: 0.1.0
stage: cluster
input_types: ["core/unit.fact@0"]
output_types: ["core/relation@1"]
deterministic: true
models: []
unit_of_work: project
optional: true
```

`my_cluster/__init__.py`：

```python
from kmp.plugin import Draft, StageResult


def run(ctx, inputs, prev, cfg):
    """同一個頁標題（原子事實的 topic）的事實是一群。沒有頁標題的放進「其他內容」：不在任何群裡的事實不會發佈。不呼叫 model。"""
    groups = {}
    for r in inputs:
        groups.setdefault(r["payload"].get("topic") or "其他內容", []).append(r)
    return StageResult(outputs=[
        Draft("core/relation@1", {"origin": "program", "kind": "related", "members": [r["id"] for r in rs], "label": label,
                                  "note": "同一個頁標題"}, [{"id": r["id"], "rev": r["version"]["rev"]} for r in rs])
        for label, rs in sorted(groups.items())])
```

接上的方法：

1. 在 `run.py` 的 `build` 裡、裝完 `PLUGINS` 之後加一行 `pipeline.install_plugin("my_cluster")`。
2. `PROFILE` 加 `"core.cluster.topics": {"enabled": False}`。
3. 執行 `run.py profile`，再執行 `run.py build`。

Synthesize 與知識 Compose 照常讀它的輸出。要架成服務、不放進平台行程時，用 `packages/kmp-service` 的範本寫同樣的 `run`，註冊到平台（[`docs/engineering/03-write-a-pipeline.md`](../../docs/engineering/03-write-a-pipeline.md)）。服務型 plugin 只在註冊它的 project 預設啟用（D158）。

換一段時必須遵守三份契約。細節見 [`docs/engineering/02-general-pipeline.md`](../../docs/engineering/02-general-pipeline.md)。

| 契約 | 內容 |
|---|---|
| 群組的形狀 | `core/relation@1`：`kind: related`，`members` 是一個以上單元的 id，`label` 在 project 內唯一，`note` 一句說明（不發佈，D260），`origin` 必填。`support` 就是成員。每個單元都要在某個群裡，否則不會發佈（D258） |
| 知識的形狀 | `core/knowledge.insight@0`：`kind` 是 `summary`、`point`、`conflict` 之一，`statement` 一句，`topic` 是群的 `label`，`note` 選填，`origin` 必填。`support` 是引用的單元 |
| 知識 Compose 的部件 | `core.compose.knowledge` 產生三個部件：`topics`（graph，點的 `key` 是 `label`、`kind` 是 `topic`）、`insights`（retrieval，`part: insights`）、`evidence`（retrieval，`part: evidence`） |

### (c) 只取用成品

成品 release 後，取用方經 MCP 讀，不必碰 pipeline。`run.py query` 示範一輪：

| 工具 | 用途 |
|---|---|
| `list`（`part: okf_bundle`、`prefix: topics/topic`） | 列出全部主題頁 |
| `read`（`part: okf_bundle`、`path`） | 讀一張主題頁的全文 |
| `search`（`text`，不給 `part`） | 以文字找檢索段落（`rag_chunks`）。有向量時用向量，否則用關鍵字。回覆的 `mode` 是實際用的模式（D264） |
| `traverse`（`part: okf_links`、`start`） | 從一頁沿連結走到相關的頁 |
| `follow`（段落的 `refs`） | 從命中的段落回到第一階段的項目 |
| `select`（`part: sheets`、`table`） | 查資料清單的列。`run.py query` 沒有示範這一步 |

接 MCP 客戶端的方式見 [`docs/engineering/04-artifacts-and-mcp.md`](../../docs/engineering/04-artifacts-and-mcp.md)。

## 上下文長度

每次呼叫 model 送出的內容與上限：

| Plugin | 一次呼叫送出的內容 | 上限 |
|---|---|---|
| `core.cluster.topics` 擬主題 | 提示詞、現有的主題清單、一批取樣的單元 | 一批單元 `batch_chars`（預設 12,000 字）。主題清單放不進 `prompt_chars` 時，有 `ctx.embed` 就只列最相近、放得下的主題 |
| `core.cluster.topics` 合併 | 提示詞、一批相似的主題配對 | 一批配對 `batch_chars` |
| `core.cluster.topics` 歸類 | 提示詞、主題清單、一批單元 | 一批單元 `batch_chars`。主題清單放不進 `prompt_chars` 時，有 `ctx.embed` 就只列候選主題，沒有時送整份清單 |
| `core.synthesize.topics` 每批 | 提示詞、主題、一批事實 | 一批事實 `batch_chars` |
| `core.synthesize.topics` 跨批配對（多批時） | 提示詞、主題、兩筆事實 | 每對一次，每群最多 `conflict_pairs_max` 次 |
| `core.synthesize.topics` summary（多批時） | 提示詞、主題、各批通過核對的句子 | 句子合計 `batch_chars` |

- 兩個 plugin 都在送出前算整個提示的字數。超過 `prompt_chars`（預設 40,000 字）時不送出，記 warning `prompt_too_long`。
- 依據：預設 model 的上下文約 200k token。中文一字約一個 token（推估，沒有量過）。40,000 字加上回覆的 `max_tokens` 仍遠低於上限。`batch_chars` 沿用原型 KE 的 12,000 字。
- 單一單元超過 `batch_chars` 時，送出的文字截到 `batch_chars`，記 warning `unit_clipped`。它的 support 不變。
- 大的群：Synthesize 把事實依固定順序（加入的時間、來源、頁、id）依序裝成批。一群要分成多批時，先依事實裡的第一個代號排序。每批各自產生 point 與 conflict，各自核對，引用只能指向該批。程式另找落在不同批的候選配對，逐對問 model。summary 由各批的句子產生，support 是那些句子引用的事實的聯集。
- 同一種紀錄或表格列達到 `series_min`（預設 5）筆時，程式寫成一筆 point，不送 LLM。0 是不彙整。規則與限制見 [`docs/engineering/02-general-pipeline.md`](../../docs/engineering/02-general-pipeline.md)的「程式彙整」。
- 加入新文件時，只有一批的群把新的事實排在最後。多批的群把有代號的新事實插在同一個代號的位置，插入點之後的批重問。前面的批提示不變，命中快取。細節見 [`docs/engineering/02-general-pipeline.md`](../../docs/engineering/02-general-pipeline.md)。
- 已知的限制：
  - 跨批的 conflict 只找含同一個代號、遮住數字後文字相近的配對。沒有代號的矛盾仍可能偵測不到。
  - 各批的句子合計超過 `batch_chars` 時不產生 summary，記 warning `summary_skipped`。
  - 沒有 `ctx.embed`、而且主題多到歸類的提示超過 `prompt_chars` 時，那一批不送出，那些單元這次放進「其他內容」，處理報告在它們的檔寫出筆數。依預設值推估約 600 個主題會到上限。
  - 合併最多做 `merge_rounds` 輪，到上限時記 warning `merge_rounds_reached`。
  - 字數不是 token 數。實際的 token 數要看閘道回報（`measure.py` 會記錄）。
- 實測（2026-12-18，sample-01 到 sample-03）：最長的提示 11,262 字，最多的 prompt token 6,796。每群都只有一批，沒有一次被上限擋下。見 [`default-pipeline.md`（舊版）](https://github.com/yiting-tom/KnowledgeManagementPlatform/blob/b7acd51/docs/experiments/default-pipeline.md) E5、E6。
