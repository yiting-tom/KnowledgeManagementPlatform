## 0. 先修的錯誤

- [x] 0.1 重現 `sample-03` 的 `XPathEvalError`，找出原因；屬於 `plugins/extract_pptx` 時修正並加測試（原因：`a:highlight` 沒有 oxml 類別，`_hex` 對它用帶 `a:` 前綴的 xpath。另一個 session 已在工作樹修好，這裡只加回歸測試）

## 1. 現況調查

- [x] 1.1 `samples/gen_sample04.py`：母片的標誌與機密標示、版面配置的裝飾圖形、頁尾／日期／頁碼版位（有填與沒填）、兩種版面配置、蓋住母片內容的頁、隱藏背景圖形的頁、背景圖；輸出 `sample-04.pptx` 與 `sample-04.expected.json`
- [x] 1.2 只跑 Extract，記錄改動前的輸出（寫進 design.md 的 Context）；`sample-01`～`04` 的改動前輸出另存一份做對照

## 2. 實作

- [x] 2.1 `kmp.types`：`TEMPLATES` 與 `_COMMON` 的 `template`
- [x] 2.2 `core.extract.pptx`：範本內容帶 `template`（母片、版面配置、背景的來源層、投影片上的頁尾／日期／頁碼版位）
- [x] 2.3 範本圖片不塗各頁的遮蓋，不記 `partly_occluded`
- [x] 2.4 同一份簡報中 type 與 payload 相同的範本 node 合併為一筆，support 依頁序列出各頁的 locator；版本升 0.5.0

## 3. 驗證

- [x] 3.1 單元測試 `tests/test_template_content.py`：標示的值、合併後的頁、被蓋住與隱藏背景圖形的頁不列、頁碼不合併、投影片自己的內容不帶標示、schema 通過
- [x] 3.2 `tests/conformance/template_content.py`：以實際系統只跑 Extract，對 `sample-04` 逐筆比對 `expected.json`；`sample-01`～`03` 與改動前逐筆比對（把合併的 support 展開回每頁、去掉 `template` 後應完全相同）
- [x] 3.3 `uv run pytest -q tests/test_template_content.py tests/test_plugins.py tests/test_platform.py tests/test_sdk.py`；`openspec validate mark-template-content --strict`
