from lib import *

LX = 40


def xs(n, start=140, step=230):
    return [start + i * step for i in range(n)]


def seq1():
    p = Page("序列 1 一次查詢")
    y = title(p, LX, 20, 1700, "序列圖 1：一次查詢（access.query）",
              "灰色是現行程式的順序；綠色是已確認未實作的撤回過濾（D163）與取用紀錄（D174、D175）；紫色是提案 access-four-formats 的把關順序（第 1–10 步，D168–D172）與成品改為部件組合後的指定部件（D178 草案 2.5：request 加 part、envelope 加部件名）。依據：access.py、control.py、artifact.resolve、gateway.embed；A1 7.1–7.3。")
    s = Seq(p, y + 10, [("取用方（Agent 系統、其他團隊的應用）", False), ("Access layer", False), ("控制資料庫（Control plane）", False),
                        ("Model gateway（embedding）", False), ("Serving store（Milvus；提案另有 PostgreSQL、MinIO）", False),
                        ("衍生資料（撤回狀態）", C), ("取用紀錄（access_log schema）", C)], xs(7, 160, 240), headw=200)
    s.msg(0, 1, "query(principal, access_project, artifacts, {text, top_k}, on_behalf_of)")
    s.self_(1, "提案（D178 草案 2.5）：request 加 part 指定部件；search 省略時查該成品全部檢索索引部件；其他操作在成品有多個同型別部件時必填", prop=True, width=420)
    s.msg(1, 2, "is_member(principal)；有 on_behalf_of 時它也須是成員")
    s.msg(1, 2, "grants(access_project)")
    s.frame(0, 5, "loop", "每個 artifact 參照（artifacts 為空時：全部有 grant 的）", pad=110)
    s.msg(1, 2, "artifact.resolve(ref)：name 跟隨 current，name@version 鎖定")
    s.frame(1, 2, "alt", "不存在、非成員或沒有 grant", pad=80)
    s.msg(1, 2, "data_project(...).catalog_listed")
    s.self_(1, "status = no_grant（已上 catalog）或 not_found；清空結果，跳出 loop", width=270)
    s.else_("有 grant")
    s.self_(1, "提案 (2)：已清除的版本回 purged", prop=True, width=270)
    s.self_(1, "提案 (3)：驗證 part 在該成品中、op 屬於該部件的型別、參數；不符回 bad_request（在 grant 檢查之後；grant 涵蓋全部部件）", prop=True, width=260)
    s.end()
    s.frame(1, 4, "opt", "request 有 text 且版本有 embed_model", pad=80)
    s.msg(1, 3, "embed(access_project, embed_model, [text])")
    s.msg(3, 1, "查詢向量", ret=True)
    s.end()
    s.msg(1, 5, "(4)：讀已撤回的 id（D163）", prop=C)
    s.msg(1, 4, "hybrid_search（BM25＋向量，以 RRF 合併）；沒有向量索引時只用 BM25")
    s.msg(1, 4, "提案 (4)(5)：同一個容器查詢中排除已撤回、flagged、不符 review 參數者，再套呼叫者的條件", prop=True)
    s.msg(4, 1, "hits（meta.envelope）", ret=True)
    s.end()
    s.self_(1, "合併、依分數排序、取 top_k；補上 artifact 名稱與版本（提案另補部件名 artifact.part）", width=330)
    s.self_(1, "提案 (6)–(9)：分組與聚合、分頁（提案原有的 classification 取最高者與 handling rules 檢查點依 D177 取消，解讀待確認）", prop=True, width=380)
    s.frame(1, 6, "alt", "現行", pad=80)
    s.msg(1, 2, "audit(principal, access_project, on_behalf_of, \"query\", status, item_ids)；寫入失敗時丟出例外，不回傳")
    s.else_("(10)：取用紀錄（D174、D175 已確認）")
    s.msg(1, 6, "直接寫一筆：請求、解析到的版本、status、item_id、筆數、位元組數、耗時；不寫 audit，不含回傳內容", prop=C)
    s.msg(6, 1, "寫不進去：該次呼叫失敗，不回傳項目", prop=C, ret=True)
    s.end()
    s.msg(1, 0, "{status: ok | no_grant | not_found, items: [envelope]}；提案另有 purged、bad_request、too_large、timeout", ret=True)
    s.note(1, 2, "現行沒有做：排除 flagged 與 tombstoned（A1 7.1）、review 參數、參數驗證。非成員且 artifacts 為空時回 ok 與空結果。", pad=110)
    bottom = s.finish()
    legend(p, LX, bottom + 20, 640, ["實心箭頭：呼叫；開口箭頭：回傳（現行的回傳為灰色虛線；未實作的呼叫與回傳依狀態為綠色或紫色虛線）", "括號內的數字：access-four-formats「把關的順序」的步驟"])
    return p


def seq2():
    p = Page("序列 2 執行一個處理單位")
    y = title(p, LX, 20, 1900, "序列圖 2：執行一個處理單位（pipeline.run_unit）",
              "依據：pipeline.py（plan、run_unit、_execute、_commit）、gateway.py、storage.py；A1 3、5.2–5.4。略過的判斷在 plan()，run_unit 本身一定執行。")
    s = Seq(p, y + 10, [("呼叫端（driver.run_pipeline；已確認未實作：Dagster）", False), ("Pipeline 服務（run_unit／_execute）", False),
                        ("內建 plugin（run）", False), ("Model gateway", False), ("Model 服務／OCR 服務", False),
                        ("衍生資料（PostgreSQL：records、runs、call_cache、input_sets）", False), ("來源副本（MinIO）", False), ("控制資料庫", False)],
            xs(8, 160, 225), headw=200)
    s.msg(0, 1, "plan(project)")
    s.msg(1, 5, "runs(stage)、各階段現行 records")
    s.self_(1, "每個（plugin, 單位）：輸入指紋與上次相同 → ok／failed（略過）；不同 → pending", width=330)
    s.msg(1, 0, "pending 的項目", ret=True)
    s.msg(0, 1, "run_unit(project, plugin, unit, refresh?)")
    s.msg(1, 7, "profile.current(project) → 覆蓋值；算出生效的 cfg")
    s.msg(1, 5, "records：上游階段與同階段其他 plugin 的現行輸出 → inputs（只取 active、input_types；有 formats 時看副檔名）")
    s.self_(1, "input_fp = sha(plugin, version, cfg 雜湊, 每筆輸入 id@rev:fingerprint)", width=330)
    s.msg(1, 5, "records(本 plugin, 本單位) → prev")
    s.msg(1, 2, "run(ctx, inputs, prev, cfg)")
    s.frame(1, 6, "loop", "plugin 經 ctx 呼叫（ctx.map 可同時多項，上限 KMP_WORKERS）", pad=100)
    s.msg(2, 1, "ctx.blob.read(id)：只限本次輸入或 assets/")
    s.msg(1, 6, "get_blob", gap=6)
    s.msg(2, 1, "ctx.model.call／ctx.ocr.read、table、document")
    s.msg(1, 3, "gateway.call／ocr／table／document（BoundedSemaphore 限並行）")
    s.self_(3, "model 或引擎不在 manifest.models → PermissionError", width=280)
    s.msg(3, 5, "cache_get（refresh 時不讀）")
    s.frame(3, 5, "opt", "未命中", pad=60)
    s.msg(3, 4, "POST；逾時、連不上、429、5xx 重試 2 次（等 2、10 秒）")
    s.msg(4, 3, "回應", ret=True)
    s.msg(3, 5, "cache_put")
    s.end()
    s.msg(3, 7, "gateway_log(project, model, cached)")
    s.msg(3, 2, "文字、回報的 model", ret=True)
    s.end()
    s.frame(1, 5, "alt", "plugin 丟出例外", pad=90)
    s.self_(1, "status = failed；records = prev（舊輸出原樣保留）；check error（例外類別）", width=330)
    s.else_("回傳 StageResult")
    s.msg(2, 1, "StageResult(outputs, dropped, checks, …)", ret=True)
    s.self_(1, "每筆 Draft：support 須在輸入內（warning；空了即 error）；core type 驗 schema；origin 須屬實", width=330)
    s.self_(1, "配發 id、算 lineage.locators 與 inputs_fp（輸入 id 清單的雜湊，D195）；現行另算 classification 取輸入最高者（D177 後不需要）", width=330)
    s.msg(1, 5, "latest(全部 id)：一次讀舊紀錄；相同的 lineage、acl、producer 沿用；否則 rev + 1")
    s.self_(1, "交代不變量：未被引用、未捨棄的輸入記 warning（Cluster 除外）", width=330)
    s.self_(1, "契約 3.3 數字比對、3.5 失敗時重試一次、5.4 時限：尚未實作", prop=C, width=330)
    s.end()
    s.msg(1, 5, "commit：一個交易內舊輸出 live=false、寫入 input_sets（清單已存在時不寫）與 records、upsert runs(input_fp, status, checks)")
    s.msg(1, 0, "{plugin, stage, unit, status, outputs, checks}：只有計數，不含內容", ret=True)
    s.note(1, 3, "A1 5.2 規定 inputs 與 prev 是 reviewed view；現行傳入的是 record 本身（沒有審核疊加層）。A1 5.4 第 5 點的 deterministic 欄位沒有被使用。", pad=110)
    bottom = s.finish()
    legend(p, LX, bottom + 20, 600, ["實心箭頭：呼叫；開口箭頭：回傳（現行的回傳為灰色虛線；未實作的呼叫與回傳依狀態為綠色或紫色虛線）"])
    return p


def seq3():
    p = Page("序列 3 呼叫 plugin 服務")
    y = title(p, LX, 20, 1800, "序列圖 3：呼叫 plugin 服務（呼叫與監控已確認；協定與排程細節為提案）",
              "Dagster 與 Plugin 服務本身已確認（D114、D156、D157），訊息的細節都是提案（D158、D159、D161）。依據：提案 run-on-dagster（sensor、run key、失敗的呈現）、host-plugin-services（design 第 3、6、8、9、11 節與 spec「逾時與錯誤」）。")
    s = Seq(p, y + 10, [("Dagster sensors（觸發、健康檢查）", C), ("Dagster asset 執行", C), ("Pipeline 服務（run_unit／服務代理）", False),
                        ("衍生資料（records、runs）", False), ("控制資料庫（服務註冊表）", False), ("Plugin 服務", C)],
            xs(6, 160, 260), headw=210)
    P = True
    s.msg(0, 2, "pending_runs(project) → （plugin, 單位, 輸入指紋）", P)
    s.msg(0, 4, "讀服務的 status、up_since", P)
    s.self_(0, "status 不是 up：不觸發。run key = <asset>:<分割鍵>:<指紋>:<上一次執行的時間>，同一 key 不重複觸發", P, width=420)
    s.msg(0, 1, "觸發執行", P)
    s.msg(1, 2, "run_unit(project, plugin, unit)", P)
    s.msg(2, 3, "inputs、prev；輸入指紋含 <version>+<build>", P)
    s.msg(2, 5, "POST /run {inputs, prev, cfg, blobs}；timeout 為註冊值；不跟隨轉址", P)
    s.frame(1, 5, "alt", "200，version 與 build 相符", prop=True, pad=90)
    s.msg(5, 2, "{version, build, outputs, dropped, proposals, checks, metrics, models, blobs}", P, ret=True)
    s.self_(2, "既有檢查（出處、schema、origin）＋ output_types、within、blob 名稱與雜湊、64 MB 上限", P, width=360)
    s.msg(2, 3, "commit ok；只存被輸出引用的 blob", P)
    s.else_("version 或 build 不符")
    s.msg(2, 3, "commit failed：build_mismatch（記在這次的指紋下）", P)
    s.msg(2, 5, "立刻 check_service：GET /manifest", P)
    s.msg(2, 4, "只換建置：更新 build（指紋改變，該單位重新 pending）", P)
    s.else_("500 帶 error、其他非 200、無法解析、超過大小")
    s.msg(2, 3, "commit failed：例外類別、unexpected_status、bad_response、response_too_large", P)
    s.else_("連不上（拒絕、連線逾時、中斷、502–504）、太慢（讀取逾時）、服務用的 model 斷線（503）")
    s.msg(2, 3, "不提交；runs 記 unavailable，同指紋次數 + 1（不改記 failed，D253）", P)
    s.msg(2, 4, "只有連不上時：status = down", P)
    s.msg(2, 1, "ServiceUnavailable（只有服務名稱與原因）", P, ret=True)
    s.end()
    s.self_(1, "狀態不是 ok 即標為失敗；metadata 只有狀態、code、筆數，不含內容", P, width=330)
    s.note(0, 5, "之後：健康檢查 sensor 每 60 秒呼叫 check_service。", P, pad=110)
    s.msg(0, 2, "check_service(name)", P)
    s.msg(2, 5, "GET /manifest（逾時 5 秒）", P)
    s.msg(5, 2, "manifest、defaults、build", P, ret=True)
    s.msg(2, 4, "status：up／down／changed；由其他狀態變 up 時記 up_since", P)
    s.self_(0, "恢復在線：未提交的單位立刻再觸發。太慢、model 斷線：等 10、60 分鐘。同指紋滿 3 次後由人重跑（D256）", P, width=420)
    s.note(1, 3, "以同樣輸入失敗的單位不自動重跑：等輸入、設定或建置改變，或由人在 Dagster 介面重跑。", P, pad=110)
    bottom = s.finish()
    legend(p, LX, bottom + 20, 600, ["實心箭頭：呼叫；開口箭頭：回傳（現行的回傳為灰色虛線；未實作的呼叫與回傳依狀態為綠色或紫色虛線）"])
    return p


def seq4():
    p = Page("序列 4 發佈 現行")
    y = title(p, LX, 20, 1500, "序列圖 4：發佈一個 artifact 版本（現行，Milvus）",
              "依據：artifact.py（publish、lineage_of、_upstream）、gateway.embed、formats.write（D194）。")
    s = Seq(p, y + 10, [("資料管理者", False), ("Pipeline 服務（artifact.publish）", False), ("控制資料庫", False),
                        ("衍生資料", False), ("Model gateway（embedding 服務）", False), ("Serving store（Milvus 與同名的 PostgreSQL schema）", False)],
            xs(6, 160, 240), headw=200)
    s.msg(0, 1, "publish(project, \"<project>/chunks\")；其他名稱拒絕")
    s.msg(1, 2, "data_project → key；artifact_versions 筆數 → version = <日期>.<n>")
    s.self_(1, "collection = dp_<key>_<sha1(name@version) 前 10 碼>", width=330)
    s.msg(1, 3, "records(compose)：只取 state = active")
    s.frame(1, 3, "loop", "每個 chunk", pad=90)
    s.msg(1, 3, "get(support id)：沿 support 往上追，收集上游（id、type、rev）與 retained_as")
    s.self_(1, "envelope：item_id、content、classification（D177 後平台不解讀）、source_project、review = auto-passed（寫死）、state、locators、retained", width=360)
    s.end()
    s.frame(1, 4, "opt", "有設定 KMP_EMBED_URL", pad=90)
    s.msg(1, 4, "embed(project, model, 全部 chunk 的文字)")
    s.msg(4, 1, "向量", ret=True)
    s.end()
    s.msg(1, 5, "create_collection（BM25 稀疏向量；有向量時加 dense）")
    s.msg(1, 5, "同一交易：schema dp_<key>_<h> 的 lineage(rid, lineage, lineage_ids)；Milvus insert(rows：id、text、meta{envelope}、lineage_ids、dense)（D194）")
    s.msg(1, 2, "同一交易：insert artifact_versions(name, version, collection, embed_model)；artifacts.current = version")
    s.msg(1, 0, "version", ret=True)
    s.note(1, 3, "現行沒有：待處理單位的檢查、快照、審核政策（A1 6 第 2 點）。控制資料庫寫入失敗時，已建的 collection 不會被刪除。", pad=110)
    bottom = s.finish()
    legend(p, LX, bottom + 20, 600, ["實心箭頭：呼叫；開口箭頭：回傳（現行的回傳為灰色虛線；未實作的呼叫與回傳依狀態為綠色或紫色虛線）"])
    return p


def seq5():
    p = Page("序列 5 發佈一份成品的全部部件")
    y = title(p, LX, 20, 1800, "序列圖 5：發佈一份成品的全部部件（define-artifact-formats，依 D178 修訂）",
              "一份成品是若干部件的組合，每個部件屬於四種型別之一（D178，已確認）。成品內全部部件取同一快照、一起換版，發佈時檢查部件間引用、不合格整次不上架（已確認、尚未實作）；"
              "同一 project 的多份成品是否也同一快照一起發佈待確認（Q5，圖中依規劃者建議畫成一起）。紀錄怎麼對到部件（label，Q6）、引用的表示法（refs，Q8）、位置命名（Q17）、發佈時驗證的規則（D167）為提案。"
              "現行 artifact.publish_parts 是最小版本：已實作部件間引用檢查、逐部件寫入、記每個部件的位置與 composer（灰色）；沒有快照、宣告表、發佈時驗證、一起換版。依據：提案 define-artifact-formats 的 spec；docs/archive/composite-artifact-impact.md 2.1–2.4；artifact.publish_parts。另一個提案 review-before-publish 把發佈分成候選與定稿，兩者尚未整合，這裡沒有畫。")
    s = Seq(p, y + 10, [("資料管理者", False), ("Pipeline 服務（artifact.publish）", False), ("衍生資料（含 dp_<key>.snapshots）", False),
                        ("控制資料庫", False), ("Milvus（檢索索引部件）", False), ("PostgreSQL（表格、關係圖部件）", False), ("MinIO（檔案目錄部件）", False)],
            xs(7, 160, 230), headw=200)
    P = C
    s.msg(0, 1, "publish(project)：該 project 宣告的全部成品（跨成品同一快照：Q5 待確認）", P)
    s.msg(1, 2, "有待處理的（plugin, 單位）？", P)
    s.frame(0, 2, "alt", "有", prop=P, pad=60)
    s.msg(1, 0, "拒絕，列出待處理單位；不建立任何位置", P, ret=True)
    s.end()
    s.msg(1, 2, "取快照：寫 snapshots(id, rev)", P)
    s.msg(1, 3, "讀各成品的部件清單（每個部件：名稱、型別、composer、選填 label）", P)
    s.self_(1, "對到部件（Q6，提案）：每個部件取該 composer 現行、active、屬於該型別的紀錄；有 label 時只取 payload.part 等於標籤者", True, width=420)
    s.self_(1, "每筆加必備欄位：rid、review、state、locators、lineage、lineage_ids（classification 依 D177 不再是平台的必備欄位，待確認）", P, width=420)
    s.self_(1, "部件內的發佈時驗證（D167，提案）：rdb 同欄型別一致；files 的 path 不重複、asset 存在；graph 的邊兩端都有節點", True, width=420)
    s.self_(1, "部件間引用檢查（D178 第 (3) 點，已確認）：每個 refs 指到的部件在同一成品的本次宣告中，且有這個鍵（refs 的表示法：Q8 提案）。publish_parts 已實作", False, width=420)
    s.frame(0, 3, "alt", "驗證或引用檢查不通過", prop=P, pad=60)
    s.msg(1, 0, "拒絕整次發佈，列出違反者；不建任何位置；各 current 不變", False, ret=True)
    s.end()
    s.frame(1, 6, "loop", "每份成品的每個部件，寫到自己的位置（<h> 由「成品@版本/部件」算：Q17 提案）", prop=P, pad=90)
    s.frame(1, 6, "alt", "檢索索引部件", prop=P, pad=70)
    s.msg(1, 4, "collection dp_<key>_<h>", False)
    s.else_("表格或關係圖部件")
    s.msg(1, 5, "schema dp_<key>_<h>：items、t_<表名>；graph 為 items、nodes、edges", False)
    s.else_("檔案目錄部件")
    s.msg(1, 6, "dp-<key>/artifacts/<h>/…、index.json", False)
    s.end()
    s.end()
    s.msg(1, 2, "快照與開始時相同？", P)
    s.frame(1, 6, "alt", "不同（期間有提交）", prop=P, pad=90)
    s.msg(1, 6, "刪除這次建立的全部部件位置（三種儲存），作廢", P)
    s.else_("相同")
    s.msg(1, 3, "同一交易：每個成品版本記 snapshot，每個部件記位置、composer、cfg；移動各 current", P)
    s.end()
    s.msg(1, 0, "各成品的新版本（含全部部件；共用同一 snapshot）", P, ret=True)
    bottom = s.finish()
    legend(p, LX, bottom + 20, 600, ["實心箭頭：呼叫；開口箭頭：回傳（現行的回傳為灰色虛線；未實作的呼叫與回傳依狀態為綠色或紫色虛線）"])
    return p
