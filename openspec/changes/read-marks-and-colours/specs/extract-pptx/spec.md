## MODIFIED Requirements

### Requirement: 頁面影像
`core.extract.render` SHALL 為需要看畫面的每一頁產出一張影像，存為 asset，並以 node 記錄頁碼、影像的參照與每個字的位置（`text_boxes`）。一頁都不需要時 SHALL 不啟動 LibreOffice，並記錄 info `render_skipped`。設定 `when_needed` 為 `false` 時 SHALL 為每一頁產出影像。pptx 因為沒有 LibreOffice、轉檔失敗或逾時而沒有影像時，SHALL 記錄 warning `render_unavailable`，MUST NOT 使文件失敗。

#### Scenario: 每頁一張
- **WHEN** 設定 `when_needed` 為 `false`，處理 10 頁的樣本簡報
- **THEN** 產出 10 筆頁面影像 node

#### Scenario: 沒有圖形的簡報
- **WHEN** 簡報只有標題與內文
- **THEN** 沒有頁面影像，沒有啟動 LibreOffice，檢查結果有一筆 `render_skipped`

#### Scenario: 沒有 LibreOffice
- **WHEN** 在沒有 LibreOffice 的機器上處理有圖形的 pptx
- **THEN** 檢查結果有一筆 warning `render_unavailable`，文字與表格照常產出

### Requirement: 版面區塊由程式劃分
`core.extract.blocks` SHALL 不呼叫 model，依原生結構把元素劃為 `core/node.structure`：連接線相連的圖形（`flow`）、表格與其格內圖片（`cell`）、群組圖形（`group`）、範圍包住其他元素的圖形（`contain`）、圖說與它說明的元素（`caption_of`）。每筆的 `support` SHALL 指向成員元素，`origin` 為 `program`；`flow` SHALL 記錄成員之間的方向。箭頭的一端沒有接在圖形上時，SHALL 接到位置最近而且在門檻內的元素。每頁重複的文字 MUST NOT 當成圖說。

#### Scenario: 流程區塊
- **WHEN** 四個方框依序以箭頭相連
- **THEN** 產出一筆 `kind` 為 `flow` 的 `core/node.structure`，成員為這四個元素，含三條有方向的邊

#### Scenario: 箭頭沒有接上
- **WHEN** 兩個方框之間的箭頭只是畫在旁邊，沒有接在圖形上
- **THEN** 仍產出 `flow`，方向由起點的方框指向終點的方框

## ADDED Requirements

### Requirement: 標記由位置判斷，判斷不出來才問 model
`core.extract.marks` SHALL 為每個圈、框、底線、色塊、箭頭與勾選產出一筆 `kind` 為 `mark` 的 `core/node.structure`，成員為標記與它的對象。程式能由字的位置判斷時 SHALL 不呼叫 model，`origin` 為 `program`。其餘的 SHALL 每頁合成一次呼叫。model 指出的片段 MUST 是原文連續的一段，否則重問一次，仍不符則不產出並記錄 warning `mark_unresolved`。跨頁重複的圖形、標題底線、分隔線與底板 MUST NOT 當成標記。

#### Scenario: 圈住一段數字
- **WHEN** 一個橢圓圈住「膜厚 45.2 nm 超過上限」中的「45.2 nm」，而且有字的位置
- **THEN** 產出一筆 `mark` 為 `circle`、`target_text` 為「45.2 nm」的紀錄，沒有呼叫 model

#### Scenario: 只有裝飾的簡報
- **WHEN** 簡報只有頁首標誌、分隔線、時間軸與同色的項目符號
- **THEN** 沒有任何 `mark` 紀錄，也沒有呼叫 model

### Requirement: 燈號只寫看得到的顏色
文字旁邊或儲存格裡的小圖形，以及底色和同組不同的文字方塊，`core.extract.marks` SHALL 記錄它的顏色（`color`）與形狀（`shape`）。這一步 SHALL 不呼叫 model，也不需要頁面影像。頁上有圖例時 SHALL 以 `like` 記錄圖例中同色的圖形旁邊的文字。紀錄 MUST NOT 解釋顏色的意思。

#### Scenario: 沒有圖例的燈號
- **WHEN** 三個項目左邊各有一個三角形，顏色是綠、紅、綠
- **THEN** 三筆紀錄分別寫出「旁邊的三角形是綠色」「紅色」「綠色」，沒有寫出意思

#### Scenario: 表格與圖例
- **WHEN** 表格的狀態欄只有紅色圓點，頁上的圖例在紅色圓點旁寫「停機」
- **THEN** 紀錄指向那一格，`color` 為紅，`like` 為「停機」

#### Scenario: 同色的項目符號
- **WHEN** 四個項目左邊的圓點都是藍色
- **THEN** 沒有產出紀錄

### Requirement: 轉檔複製準備好的 profile
`kmp.office` SHALL 為每次轉檔使用自己的程序與暫時 profile，用完刪除。暫時 profile SHALL 從準備好的範本複製，並在複製後重寫加固設定。範本 MUST NOT 轉過使用者的檔。範本 SHALL 放在使用者自己的快取目錄，權限是 0700。目錄不屬於自己、或別人可以寫入時 MUST NOT 使用。LibreOffice 的路徑、版本或加固設定改變時 SHALL 建立另一份範本。範本不能建立、讀取或複製時，SHALL 用全新的 profile 轉檔。用複本轉檔失敗時 SHALL 用全新的 profile 再試一次，逾時 MUST NOT 重試。

#### Scenario: 範本的設定被改弱
- **WHEN** 範本的設定檔允許 macro，而且簡報連到本機的圖片
- **THEN** 轉檔時沒有執行 macro，也沒有讀那張圖片

#### Scenario: 範本損壞
- **WHEN** 用複本轉檔失敗，用全新的 profile 成功
- **THEN** 轉檔成功，那份範本被丟掉

#### Scenario: 檔案損壞
- **WHEN** 用複本與用全新的 profile 都失敗
- **THEN** 拒收 `conversion_failed`，範本留著

#### Scenario: 快取目錄不能用
- **WHEN** 快取目錄別人可以寫入
- **THEN** 不讀也不寫那個目錄，轉檔照常完成
