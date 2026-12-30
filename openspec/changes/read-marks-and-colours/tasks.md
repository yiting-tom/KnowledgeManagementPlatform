## 1. 考題

- [x] 1.1 改 plugin 之前先 commit 第二份考題 `marks2`、`decor2` 與答案

## 2. 程式

- [x] 2.1 `core.extract.render`：只轉需要的頁，記下字的位置，沒有 LibreOffice 時跳過
- [x] 2.2 `core.extract.marks`：排除裝飾、由位置判斷、一頁問一次
- [x] 2.3 `core.extract.marks`：寫出燈號與底色的顏色
- [x] 2.4 `core.extract.blocks`：接上箭頭，找出圖說
- [x] 2.5 `run.py` 的 `PLUGINS` 加上兩個 plugin
- [x] 2.6 `core.densify.facts`：程式判斷的標記由程式寫成事實
- [x] 2.7 `core.densify.facts`：標記在沒有文字的儲存格時，寫進表格那一列
- [x] 2.8 `kmp.office`：複製準備好的 profile

## 3. 驗證與文件

- [x] 3.1 `tests/test_visual_marks.py`
- [x] 3.2 量舊的 project 換成新版時重做什麼
- [x] 3.3 更新 design-notes、docs/engineering 與 README
- [x] 3.4 用真的 model 量燈號由程式寫出的版本與第二份考題
- [x] 3.5 比對沒有標記的頁，提示與輸出逐位元組相同
- [x] 3.6 用真的 model 量標記由程式寫成事實的版本：只有時間（1.45 倍）沒有通過條件
- [x] 3.7 需求方決定預設要不要打開：2026-12-30 決定打開
- [x] 3.8 用真的 model 確認儲存格的標記寫進表格那一列之後，綜合不再寫出「目前情形為無」
- [x] 3.9 量加速轉圖之後的秒數，並確認 macro 與外部連結的測試在複製的 profile 上通過
- [ ] 3.10 加速轉圖之後，用真的 model 量五份資料的時間
