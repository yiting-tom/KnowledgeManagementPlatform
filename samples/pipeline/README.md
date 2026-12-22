# 預設 pipeline

這個目錄是一條可以直接使用的 pipeline。它把 PPTX、PDF 整理成依主題分頁的 OKF 成品。有需求的人再改設定、換掉一段，或只取用成品。

```
PPTX／PDF → Extract → Densify（頁單元、原子事實）→ core.cluster.topics → core.synthesize.topics
         → core.compose.knowledge → core.compose.okf_any → <project>/okf-knowledge
                                  → core.compose.rag_any → <project>/rag-knowledge
                                  → core.compose.chunks   → <project>/naive-rag
```

契約、設定與限制的完整說明見 [`docs/interfaces/default-pipeline.md`](../../docs/interfaces/default-pipeline.md)。決策見根目錄 `design-notes.html` 的 D197–D204。

## 檔案

| 檔案 | 內容 |
|---|---|
| `run.py` | `build`、`profile`、`query`、`clean`。要裝的 plugin 在 `PLUGINS`，設定在 `PROFILE` |
| `measure.py` | 量測一次 build 的數字，寫到 `out/pipeline-<標籤>.json`。`--standin` 以確定性的替身代替 model，只檢查整條路徑 |
| `score.py` | 分群的評分：BCubed precision、recall、F1，與「舊單元留在原群」的比例。只用標準函式庫 |

## 跑一次

需要 `deploy/compose.yaml` 的三個服務與模型閘道。PDF 另需 OCR 服務（`KMP_OCR_URL`）。閘道的位址與金鑰只放在環境變數。

```bash
docker compose -f deploy/compose.yaml up -d
set -a; . ~/.config/kmp/gateway.env; set +a        # KMP_GATEWAY_URL、KMP_GATEWAY_KEY
uv run python samples/pipeline/run.py build samples/sample-01.pptx samples/sample-02.pptx
uv run python samples/pipeline/run.py query
uv run python samples/pipeline/run.py build samples/sample-03.pptx   # 加一份文件：舊的群沿用，只問新的單元
uv run python samples/pipeline/run.py clean
```

- Project 名稱預設 `pipeline-demo`。用環境變數 `KMP_PROJECT` 換。
- 換成自己的文件時，只要換掉 `build` 後面的路徑。
- 實跑紀錄（2026-12-18，真實模型）：sample-01、sample-02 約 6 分鐘，9 群、131 筆知識。加入 sample-03 約 3 分鐘，18 群。見 [`docs/experiments/default-pipeline.md`](../../docs/experiments/default-pipeline.md) E5、E6。
- `build` 發佈三份成品：`<project>/okf-knowledge`（主題頁）、`<project>/rag-knowledge`（知識部件切成的檢索段落，加上原樣附上的三個知識部件）與 `<project>/naive-rag`（一個單元一段的檢索索引）。`rag-knowledge` 的說明見 [`docs/interfaces/generic-rag-compose.md`](../../docs/interfaces/generic-rag-compose.md)。

主題頁的路徑是 `topics/topic/<主題名稱>.md`。一頁有三部分：

1. 欄位表：`title`、`description`、`members`（成員數）、`review: none`。
2. 「段落」一節裡的知識：標題寫「摘要」「重點」「衝突」，並標明「模型綜合，未經審核」。
3. 同一節裡的依據：群裡的每筆原子事實，標題是出處。每段都帶來源註腳。

## 三種調整層次

### (a) 只改設定

改 `run.py` 的 `PROFILE`，再執行 `run.py profile` 與 `run.py build`（不帶檔案）。設定只寫要覆蓋的鍵。`set_profile` 每次存整份設定，所以 `core.compose.okf_any` 與 `core.compose.rag_any` 的 `conversions` 要留著。

```python
PROFILE = {
    "core.compose.okf_any": {"conversions": [{"label": "knowledge", "sources": KNOWLEDGE}]},
    "core.compose.rag_any": {"conversions": [{"label": "knowledge", "sources": KNOWLEDGE}]},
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
    """同一個頁標題（原子事實的 topic）的事實是一群。不呼叫 model。"""
    groups = {}
    for r in inputs:
        if r["payload"].get("topic"):
            groups.setdefault(r["payload"]["topic"], []).append(r)
    return StageResult(outputs=[
        Draft("core/relation@1", {"origin": "program", "kind": "related", "members": [r["id"] for r in rs], "label": label,
                                  "note": "同一個頁標題"}, [{"id": r["id"], "rev": r["version"]["rev"]} for r in rs])
        for label, rs in sorted(groups.items()) if len(rs) > 1])
```

接上的方法：

1. 在 `run.py` 的 `build` 裡、裝完 `PLUGINS` 之後加一行 `pipeline.install_plugin("my_cluster")`。
2. `PROFILE` 加 `"core.cluster.topics": {"enabled": False}`。
3. 執行 `run.py profile`，再執行 `run.py build`。

Synthesize 與知識 Compose 照常讀它的輸出。要架成服務、不放進平台行程時，用 `packages/kmp-service` 的範本寫同樣的 `run`，註冊到平台（[`docs/interfaces/pipeline-provider-quickstart.md`](../../docs/interfaces/pipeline-provider-quickstart.md)）。服務型 plugin 只在註冊它的 project 預設啟用（D158）。

換一段時必須遵守三份契約。細節見 [`docs/interfaces/default-pipeline.md`](../../docs/interfaces/default-pipeline.md) 第 3 節。

| 契約 | 內容 |
|---|---|
| 群組的形狀 | `core/relation@1`：`kind: related`，`members` 是兩個以上單元的 id，`label` 在 project 內唯一，`note` 一句說明，`origin` 必填。`support` 就是成員 |
| 知識的形狀 | `core/knowledge.insight@0`：`kind` 是 `summary`、`point`、`conflict` 之一，`statement` 一句，`topic` 是群的 `label`，`note` 選填，`origin` 必填。`support` 是引用的單元 |
| 知識 Compose 的部件 | `core.compose.knowledge` 產生三個部件：`topics`（graph，點的 `key` 是 `label`、`kind` 是 `topic`）、`insights`（retrieval，`part: insights`）、`evidence`（retrieval，`part: evidence`）。OKF 轉換的 label 是 `knowledge` |

### (c) 只取用成品

成品發佈後，取用方經 MCP 讀，不必碰 pipeline。`run.py query` 示範一輪：

| 工具 | 用途 |
|---|---|
| `list`（`part: bundle`、`prefix: topics/topic`） | 列出全部主題頁 |
| `read`（`part: bundle`、`path`） | 讀一張主題頁的全文 |
| `search`（`part: search`、`text`） | 以文字找主題頁 |
| `traverse`（`part: links`、`start`） | 從一頁沿連結走到相關的頁 |

接 MCP 客戶端的方式見 [`docs/interfaces/graphrag-end-to-end.md`](../../docs/interfaces/graphrag-end-to-end.md)。

## 上下文長度

每次呼叫 model 送出的內容與上限：

| Plugin | 一次呼叫送出的內容 | 上限 |
|---|---|---|
| `core.cluster.topics` 擬主題 | 提示詞、現有的主題清單、一批單元 | 一批單元 `batch_chars`（預設 12,000 字） |
| `core.cluster.topics` 合併 | 提示詞、現有的主題清單、一批主題提議 | 一批提議 `batch_chars` |
| `core.cluster.topics` 歸類 | 提示詞、**全部**主題清單、一批單元 | 一批單元 `batch_chars` |
| `core.synthesize.topics` 每批 | 提示詞、主題、一批事實 | 一批事實 `batch_chars` |
| `core.synthesize.topics` summary（多批時） | 提示詞、主題、各批通過核對的句子 | 句子合計 `batch_chars` |

- 兩個 plugin 都在送出前算整個提示的字數。超過 `prompt_chars`（預設 40,000 字）時不送出，記 warning `prompt_too_long`。
- 依據：預設 model 的上下文約 200k token。中文一字約一個 token（推估，沒有量過）。40,000 字加上回覆的 `max_tokens` 仍遠低於上限。`batch_chars` 沿用原型 KE 的 12,000 字。
- 單一單元超過 `batch_chars` 時，送出的文字截到 `batch_chars`，記 warning `unit_clipped`。它的 support 不變。
- 大的群：Synthesize 把事實依固定順序（加入的時間、來源、頁、id）依序裝成批。每批各自產生 point 與 conflict，各自核對，引用只能指向該批。summary 由各批的句子產生，support 是那些句子引用的事實的聯集。
- 加入新文件時，新的事實排在最後。前面裝滿的批提示不變，命中快取。每個有新成員的群重問最後一批與新增的批，再重問一次 summary。
- 已知的限制：
  - 兩筆矛盾的事實落在不同批時，conflict 可能偵測不到。
  - 各批的句子合計超過 `batch_chars` 時不產生 summary，記 warning `summary_skipped`。
  - 主題多到歸類的提示超過 `prompt_chars` 時，那一批不送出，那些單元這次不歸群。依預設值推估約 600 個主題會到上限。
  - 合併主題只做一輪。落在不同批的同義提議不會合併。
  - 字數不是 token 數。實際的 token 數要看閘道回報（`measure.py` 會記錄）。
- 實測（2026-12-18，sample-01 到 sample-03）：最長的提示 11,262 字，最多的 prompt token 6,796。每群都只有一批，沒有一次被上限擋下。見 [`docs/experiments/default-pipeline.md`](../../docs/experiments/default-pipeline.md) E5、E6。
