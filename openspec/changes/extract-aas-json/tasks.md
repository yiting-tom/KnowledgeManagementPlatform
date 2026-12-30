## 1. 決定

- [x] 1.1 向官方 schema 確認 V3.0、V3.1、V3.2 與 V2 的欄位
- [x] 1.2 以真的下游比較四種切法，把結果寫進 `design-notes.html` 的 D289

## 2. 實作

- [x] 2.1 `samples/gen_aas.py` 與 `samples/aas/`
- [x] 2.2 `tests/test_extract_aas.py`，先失敗再通過
- [x] 2.3 `plugins/extract_aas/`
- [x] 2.4 `samples/pipeline/run.py` 裝這個 plugin

## 3. 量測與文件

- [x] 3.1 以 1、20、100 MB 的合成檔量時間與記憶體，定出上限
- [x] 3.2 更新 `docs/`、`README.md`、`samples/` 的說明

## 4. 還沒做

- [ ] 4.1 用真實模型跑一次，看主題與重點的品質
- [ ] 4.2 用真實工具匯出的 AAS 檔測試
