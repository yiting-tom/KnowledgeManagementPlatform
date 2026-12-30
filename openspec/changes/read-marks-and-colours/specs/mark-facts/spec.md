## ADDED Requirements

### Requirement: 程式判斷的標記由程式寫成事實
`core.densify.facts` SHALL 把 `kind` 為 `mark`、`origin` 為 `program` 的 `core/node.structure` 寫成 `origin` 為 `program` 的事實，一個標記一筆。標記在沒有文字的儲存格時，依下一個 Requirement 寫。這些標記 MUST NOT 放進給 model 的提示。事實 SHALL 帶頁的主題，並寫出被標記的對象與看得到的東西，MUST NOT 解釋標記的意思。`support` SHALL 同時指到被標記的元素與標記。`origin` 為 `model` 的標記 SHALL 照舊放進提示。

#### Scenario: 沒有圖例的燈號
- **WHEN** 標題是「社區修繕進度」的頁上，「電梯保養」旁邊有綠色三角形
- **THEN** 有一筆事實「社區修繕進度：「電梯保養」旁邊的三角形是綠色」，不論 model 回覆什麼

#### Scenario: 只有強調意思的圈
- **WHEN** 一個圈圈住「平日開放到晚上九點」中的「晚上九點」
- **THEN** 事實寫出用圈標出「晚上九點」與它所在的原文，沒有寫作者為什麼圈它

#### Scenario: 勾選
- **WHEN** 「是否空腹：□是 □否」勾了「否」
- **THEN** 事實寫出題目、已勾選的「否」與未勾選的「是」，而且這段文字不送給 model

#### Scenario: 沒有標記的頁
- **WHEN** 一頁沒有程式判斷的標記
- **THEN** 給 model 的提示與輸出和沒有這個功能時逐位元組相同

### Requirement: 沒有文字的儲存格有標記
程式判斷的標記只標到一個資料列的儲存格、而且那一格沒有文字時，`core.densify.facts` SHALL 在表格那一列的事實裡寫出看得到的標記，MUST NOT 把那一格寫成「無」，也 MUST NOT 為這個標記另外寫一筆事實。有圖例時 SHALL 寫出它和哪段文字旁邊的圖形同色。那一筆的 `support` SHALL 同時指到表格的那一列與標記。標到整列、有勾選結果，或表格沒有逐列拆時，SHALL 照舊另外寫一筆。

#### Scenario: 狀態欄只有顏色
- **WHEN** 「投影機」那一列的「目前情形」沒有文字，只有紅色方塊
- **THEN** 那一列的事實寫「目前情形：紅色方塊」，沒有另一筆寫方塊是紅色

#### Scenario: 儲存格有文字
- **WHEN** 箭頭指向寫著「90」的儲存格
- **THEN** 那一列的事實照舊寫「90」，箭頭另外寫成一筆事實

#### Scenario: 沒有標記的表格
- **WHEN** 表格的儲存格是空的，而且沒有標記
- **THEN** 那一格寫「無」，整筆事實和沒有這個功能時逐位元組相同

### Requirement: 標記很多的頁
一頁的標記超過 20 句時，`core.densify.facts` SHALL 把其餘的每 10 句合成一筆事實，並記錄 info `fact_marks_joined`。每一個標記的內容 MUST 都在某一筆事實裡。

#### Scenario: 45 個燈號
- **WHEN** 一頁有 45 個不同的燈號
- **THEN** 產出 23 筆標記的事實，45 個對象與顏色都找得到，檢查結果有一筆 `fact_marks_joined`
