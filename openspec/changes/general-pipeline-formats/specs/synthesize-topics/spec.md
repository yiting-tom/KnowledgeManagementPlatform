## ADDED Requirements

### Requirement: 核對依據只有引用的事實
Synthesize 核對一句知識時，依據 SHALL 只有這句引用的事實的文字。主題名稱與出處字串 MUST NOT 是核對依據。

#### Scenario: 頁碼不是依據
- **WHEN** 一句知識寫「漏率為 7」，引用的事實在第 7 頁，事實文字沒有 7
- **THEN** 這句被回報為不受支持

### Requirement: 跨批的 conflict
Synthesize SHALL 依事實中的代號排序後再切批。它 SHALL 由程式找出候選配對：來源不同、含同一個代號、遮住數字後文字相近、數值不同。每個候選配對 SHALL 送 LLM 判斷是否衝突。每個主題的配對數超過 `conflict_pairs_max` 時 SHALL 留 `conflict_pairs_truncated`。

#### Scenario: 分在兩批的衝突
- **WHEN** 機台 EX-1 的良率在一份簡報寫 95%，在另一批的報表寫 93%
- **THEN** 知識標出這個衝突並列出兩個出處

### Requirement: 相同的事實合併
不同來源中正規化後完全相同的事實 SHALL 併成一個代號，出處 SHALL 列出全部來源。知識的 `derived` SHALL 是引用事實的 `derived` 的聯集。出處字串 SHALL 在 locator 有 `label` 時寫 `label`（txt、md 的「第 N 行起」），沒有時寫「第 N 頁」，同名的來源 SHALL 加 sha256 前 8 碼。

#### Scenario: pptx 與匯出的 PDF
- **WHEN** 同一句事實出現在一份 pptx 與它匯出的 PDF
- **THEN** 知識只用一個代號，出處列出兩份文件，沒有被當成衝突
