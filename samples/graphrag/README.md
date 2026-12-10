# GraphRAG 成品的 Compose 範例

配合教學 [`docs/interfaces/compose-guide-graphrag.md`](../../docs/interfaces/compose-guide-graphrag.md)。資料全為虛構（機台 T-01、零件 P-9、型號 DEMO-X 都是示範代號）。

## 這是什麼

一份 GraphRAG 成品由四個部件組成：關係圖 `entities`、表格 `attributes`、兩個檢索索引 `passages` 與 `communities`。本目錄示範資料負責人的 Compose 要交出什麼紀錄，以及交出去之前怎麼自己先檢查。

| 檔案 | 內容 |
|---|---|
| `upstream.json` | Compose 收到的上游紀錄：三份虛構文件抽出的 13 筆原子事實（其中 3 筆是表格逐列拆出的） |
| `compose_graphrag.py` | `run(inputs, cfg)`：產生 `entities`、`attributes`、`communities` 的紀錄；`chunks(inputs)` 代表內建的 `core.compose.chunks`（產生 `passages`） |
| `check_parts.py` | 本機檢查器：照提案的宣告檢查與發佈時檢查做的最小版本 |
| `other_cases.py` | 另外兩個組合：一般問答（一個檢索索引）、SOP 文件庫（檔案目錄＋檢索索引） |
| `demo.py` | 串起來跑一遍，印出各部件樣本、發佈後的樣子、一次取用的四步；用 `assert` 確認正常資料通過、弄壞 `refs` 時被擋 |
| `test_graphrag_sample.py` | 檢查器的自我檢驗 |

## 怎麼跑

只用 Python 標準函式庫（3.11 以上），不需要安裝任何套件：

```
python3 samples/graphrag/demo.py
python3 samples/graphrag/test_graphrag_sample.py
```

也可以 `uv run pytest samples/graphrag/`（專案的 `testpaths` 只含 `tests/`，所以要指定路徑）。

## 與平台的關係

**平台端還沒有實作部件。** 成品是部件的組合、部件之間可以互相引用且發佈時檢查，這些方向已確認（D178）；但宣告的形狀、`part`／`refs`／`key` 三個保留鍵、每個部件一個位置的命名、`follow` 查法都是提案（`openspec/changes/define-artifact-formats`、`access-four-formats`），待確認。現行平台只會發佈一個檢索索引（`<project>/chunks`）。

所以本範例只做兩件事：示範 Compose 的輸出，以及在本機做提案中的檢查。`demo.py` 裡「存成什麼樣」與「取用」兩段是照提案在記憶體裡模擬的，不是平台的輸出。

Compose 的 `run` 寫成不依賴平台套件的純函式；接到平台時的寫法在 `compose_graphrag.py` 檔尾。
