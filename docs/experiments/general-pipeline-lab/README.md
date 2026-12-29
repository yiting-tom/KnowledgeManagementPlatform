# general-pipeline-lab

這個目錄放 [`general-pipeline-research.md`](https://github.com/yiting-tom/KnowledgeManagementPlatform/blob/b7acd51/docs/experiments/general-pipeline-research.md)（舊版） 的實驗腳本。資料全部由腳本合成。腳本不呼叫 model。

## 執行方式

- 在 repo 根目錄先執行 `uv sync`。下面的指令用 repo 的 `.venv`。
- 先進入腳本所在的子目錄再執行。有的腳本用 `sys.path.insert(0, '.')` import 同目錄的腳本。
- `<repo>` 是 repo 根目錄的路徑。`<out>` 是一個暫存目錄。會寫檔的腳本把檔寫在 `<out>` 或目前的目錄。
- 「另需」欄的套件不在 repo 的相依套件裡。沒有安裝時，該腳本不能執行或略過那一部分。

## a：Excel 與 number format

| 腳本 | 用途 | 執行 | 另需 |
|---|---|---|---|
| `e1_make_formats.py` | 產生 41 個（值、number format）的 `fmt1900.xlsx` 與 `fmt1904.xlsx` | `uv run python -I e1_make_formats.py <out>` | |
| `e2_compare_formatters.py` | 比較 ssf、q2numfmt、最小函式與 LibreOffice 的參照 | `uv run --isolated --no-project --with openpyxl --with ssf --with q2numfmt python e2_compare_formatters.py <out>/fmt1900.xlsx lo/fmt1900.csv` | ssf、q2numfmt、babel 2.12 |
| `e3_layout_rule.py` | 清單判斷規則與 `csv.Sniffer.has_header` 套在 12 張合成表 | `uv run python -I e3_layout_rule.py` | |
| `e4_pptx_show.py` | pptx plugin 舊的 `_show` 對 E1 的格式，和參照比較 | `uv run python -I e4_pptx_show.py <out>/fmt1900.xlsx lo/fmt1900.csv` | 先執行 e1 |
| `e5_size.py` | openpyxl 一般模式讀大 sheet 的時間與記憶體 | `uv run python -I e5_size.py 20000`（參數是列數，檔寫在目前的目錄） | |

`lo/fmt1900.csv` 與 `lo/fmt1904.csv` 是 LibreOffice 依顯示存的參照。`tests/test_numfmt.py` 用它們的 38 個計分案例。

## b：文字、編碼與 md

| 腳本 | 用途 | 執行 | 另需 |
|---|---|---|---|
| `enc_exp.py` | 213 個合成例的編碼判斷 | `uv run python -I enc_exp.py` | chardet、charset-normalizer（有安裝才比較） |
| `pivot.py` | `enc_exp.py` 的結果依語言與編碼彙整 | `uv run python -I pivot.py` | 同上 |
| `final_cascade.py` | 建議的完整編碼串接 | `uv run python -I final_cascade.py` | |
| `cp950_fp.py` | cp950 誤收其他編碼的比例 | `uv run python -I cp950_fp.py` | |
| `misc_enc.py` | cp1252、Big5 對 UTF-8、UTF-16 的 NUL 樣式 | `uv run python -I misc_enc.py` | |
| `md_exp.py` | 逐行最小解析對 markdown-it-py，29 個情況 | `uv run python -I md_exp.py` | |
| `md_math.py` | 數學式、跳脫字元、刪除線在 markdown-it-py 的結果 | `uv run python -I md_math.py` | |
| `local_checks.py` | `splitlines`、換行、Pillow 像素上限、markdown-it-py 的 token | `uv run python -I local_checks.py` | |
| `page_exp.py` | 三種合成 md 的切頁結果 | `uv run python -I page_exp.py` | |
| `tok_exp.py` | 字數與 token 的比例 | `uv run python -I tok_exp.py <tokenizer.json 的路徑>...` | tokenizers、本機的 tokenizer 檔 |

## c：影像、XML 與加密

| 腳本 | 用途 | 執行 | 另需 |
|---|---|---|---|
| `pillow_lab.py` | EXIF、方向、多頁 TIFF、動畫、CMYK、16-bit、透明、像素上限 | `uv run python -I pillow_lab.py <out>` | numpy |
| `pillow_lab2.py` | 48-bit PNG、I 模式 TIFF、PNG 的 eXIf、ICC | `uv run python -I pillow_lab2.py <out>` | |
| `xml_lab.py` | XML 攻擊樣本對 ElementTree 與 lxml | `uv run python -I xml_lab.py` | lxml（有安裝才比較） |
| `xml_guard.py` | 只用標準函式庫的 pyexpat 防護 | `uv run python -I xml_guard.py .`（參數是 `xml_lab.py` 所在的目錄） | |
| `enc_lab.py` | 合成的加密 PDF 與加密旗標的 zip | `uv run python -I enc_lab.py <out>` | |

`xml_guard.py` 會 import `xml_lab.py`，所以輸出的前面有 `xml_lab.py` 的結果。

## d：數字核對、去重與分群

| 腳本 | 用途 | 執行 | 另需 |
|---|---|---|---|
| `numcheck.py` | `kmp.reading.unsupported` 對照研究的改良版，31 個案例 | `uv run python -I numcheck.py <repo>/packages/kmp-sdk/src` | |
| `numcheck_rate.py` | 合成事實上的誤放率，與 Synthesize 核對依據的問題 | `uv run python -I numcheck_rate.py <repo>/packages/kmp-sdk/src` | |
| `neardup.py` | 同一內容不同格式、不同版本的相似度 | `uv run python -I neardup.py` | |
| `batches.py` | Cluster 切批時各來源佔的比例 | `uv run python -I batches.py <repo>` | |

`numcheck.py` 與 `numcheck_rate.py` 的「現行」欄是執行當時 repo 裡的 `kmp.reading.unsupported`。tasks 0.1 之後它就是新的規則，所以「現行」與「改良版」的數字可能相同。研究紀錄裡的「現行」數字是 0.1 之前的程式。
