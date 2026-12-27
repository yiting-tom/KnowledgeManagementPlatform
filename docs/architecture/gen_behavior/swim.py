from lib import *

LX = 40  # 泳道左緣


def swim1():
    p = Page("泳道 1 文件從上傳到可被取用")
    y = title(p, LX, 20, 2000, "泳道圖 1：文件從上傳到可被取用",
              "一份文件由誰交給誰，直到取用方查得到。依據：pipeline.py、driver.py、artifact.py、access.py；四種部件型別與成品是部件的組合（D162–D166、D178）有最小版本：artifact.publish_parts、formats.py；已確認未實作：A1 connector、Dagster 排程（D114、D156）、成品內同一快照、取用紀錄（D174、D175）；提案：review-before-publish（D146）、每個 plugin 一個 Dagster asset（D159）。")
    lanes = [("來源系統", 110, False), ("資料管理者", 120, False), ("Pipeline 服務\n（Acquire 與各階段）", 130, False),
             ("Pipeline 服務\n（發佈）", 140, False), ("審核", 110, False), ("Serving store", 130, False),
             ("Access layer", 120, False), ("取用方\n（Agent 系統、其他團隊的應用）", 120, False),
             ("取用紀錄\n（access_log schema）", 110, C)]
    s = Swim(p, y + 10, lanes, 13, x0=LX)
    A = s.box(0, 0, "connector 列舉、取得來源項目（A1 契約；現以手動上傳暫代）", prop=C)
    B = s.box(1, 1, "上傳檔案：owner 必填，supersedes 選填；現行另要求 classification（D177 後不解讀）")
    Cq = s.box(2, 1, "Acquire：副本存入來源副本，寫 core/source@1")
    D = s.box(1, 2, "執行 pipeline（M1：driver.run_pipeline 迴圈）")
    Dg = s.box(2, 2, "Dagster sensor 依 plan 自動觸發執行（粒度 D159 為提案）", prop=C)
    E = s.box(2, 3, "Extract：11 個 plugin，逐（plugin, 文件）執行並提交")
    F = s.box(2, 4, "Densify：頁單元、原子事實")
    G = s.box(2, 5, "Cluster、Synthesize：選用的 core.cluster.topics、core.synthesize.topics。輸出疊在單元之上（D198）")
    H = s.box(2, 6, "Compose：core.compose.chunks（整個 project 一個單位）")
    I = s.box(1, 7, "發佈：publish(project, <project>/chunks)")
    J = s.box(3, 7, "讀 Compose 的現行輸出、沿 support 算 lineage；review 一律寫 auto-passed")
    K = s.box(5, 8, "Milvus：每個版本一個 collection（BM25；有設定時加向量）")
    K2 = s.box(5, 9, "表格、關係圖（PostgreSQL）、檔案目錄（MinIO）部件：publish_parts 逐部件寫入（最小版本）；成品內同一快照（D178）未實作")
    L = s.box(3, 9, "寫 artifact_versions，移動 current")
    R = s.box(4, 8, "提案：審核者審候選版本 approve／reject／correct", prop=True)
    Pre = s.box(7, 8, "前提：調取 project 已有 grant（見泳道圖 3）", note=True)
    M = s.box(7, 9, "query(principal, access_project, artifacts, {text, top_k})")
    N = s.box(6, 10, "查成員資格與 grant，解析 current 或鎖定的版本")
    O = s.box(6, 11, "組 envelope，寫 control.audit 後回傳")
    Q = s.box(6, 12, "取代 audit：每次取用寫一筆取用紀錄；寫不進去則該次取用失敗（D174、D175）", prop=C)
    Lg = s.box(8, 12, "insert access_log 的紀錄：查詢內容、回傳項目的 id；不含回傳內容", prop=C)
    P = s.box(7, 11, "收到 envelope：content、locators…")

    p.edge(A, Cq, "交給 Acquire", E_CONF + ORTHO, exit=(0.5, 1), entry=(0, 0.5))
    p.edge(B, Cq, "上傳", exit=(0.5, 1), entry=(0.5, 0))
    p.edge(B, D, "", exit=(1, 0.5), entry=(0, 0.5))
    p.edge(D, E, "", exit=(1, 0.5), entry=(0.5, 0))
    p.edge(Dg, E, "", E_CONF + ORTHO, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(E, F, "", exit=(1, 0.5), entry=(0, 0.5))
    p.edge(F, G, "", exit=(1, 0.5), entry=(0, 0.5))
    p.edge(G, H, "", exit=(1, 0.5), entry=(0, 0.5))
    p.edge(H, I, "跑完後由人決定發佈", exit=(0.5, 0), entry=(0, 0.5))
    p.edge(I, J, "", exit=(0.5, 1), entry=(0.5, 0))
    p.edge(J, K, "寫入", exit=(0.25, 1), entry=(0, 0.5))
    p.edge(J, R, "提案：先產生候選版本", E_PROP + ORTHO, exit=(0.75, 1), entry=(0, 0.5))
    p.edge(J, L, "寫入 collection 之後", exit=(1, 0.5), entry=(0, 0.5))
    p.edge(R, L, "提案：定稿才移動 current", E_PROP + ORTHO, exit=(1, 0.5), entry=(0.5, 1))
    p.edge(M, N, "", exit=(1, 0.5), entry=(0.5, 1))
    p.edge(N, K, "檢索", exit=(0, 0.5), entry=(0.5, 1))
    p.edge(N, O, "", exit=(1, 0.5), entry=(0, 0.5))
    p.edge(O, P, "", exit=(0.5, 1), entry=(0.5, 0))
    p.edge(O, Q, "", E_CONF + ORTHO, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(Q, Lg, "access layer 直接寫入", E_CONF + ORTHO, exit=(0.5, 1), entry=(0.5, 0))
    legend(p, LX, s.bottom + 20, 620, ["灰色便條：說明，不是步驟", "查詢的把關順序見序列圖 1；run_unit 的內部見序列圖 2"])
    return p


def swim2():
    p = Page("泳道 2 Plugin 服務接入與執行")
    y = title(p, LX, 20, 2000, "泳道圖 2：Plugin 服務的接入、健康檢查與執行",
              "pipeline 提供者自架服務、平台呼叫與監控已確認（D156、D157）；註冊、健康檢查與呼叫的細節為提案（D158、D159、D161）。依據：提案 host-plugin-services（spec、design 第 6、8、9 節）、run-on-dagster（spec）、docs/architecture/responsibilities.md。呼叫結果的細節見序列圖 3。")
    lanes = [("pipeline 提供者\n（資料管理 project\n的負責人）", 130, False), ("Dagster", 170, C), ("Pipeline 服務", 220, False),
             ("Plugin 服務", 130, C), ("Control plane\n（控制資料庫）", 120, False)]
    s = Swim(p, y + 10, lanes, 12, x0=LX)
    a1 = s.box(0, 0, "以範本啟動服務（D156）：python -m kmp_service <plugin 目錄>", prop=C)
    s1 = s.box(3, 0, "服務提供 GET /manifest、POST /run", prop=True)
    a2 = s.box(0, 1, "執行註冊指令 kmp_dagster register（url、project、timeout）；誰執行未定", prop=True)
    p2 = s.box(2, 1, "register_service：GET /manifest，做 install_plugin 的同一組檢查", prop=True)
    d3 = s.box(2, 2, "檢查通過？", prop=True, kind="dec")
    r3 = s.box(0, 2, "註冊被拒：name_taken、consent_required、3xx、平台端點、循環等", prop=True)
    w4 = s.box(4, 3, "寫入 control.services（manifest、build、status、by）", prop=True)
    g5 = s.box(1, 4, "重新載入 code location：出現服務的 asset", prop=True)
    h6 = s.box(1, 5, "健康檢查 sensor（每 60 秒）", prop=True)
    p6 = s.box(2, 5, "check_service：GET /manifest（逾時 5 秒）", prop=True)
    s6 = s.box(3, 5, "回 manifest；或連不上", prop=True)
    d7 = s.box(2, 6, "結果？", prop=True, kind="dec")
    o7 = s.box(0, 6, "changed：要重新註冊。沒有告警，只記在 sensor 紀錄", prop=True)
    w7 = s.box(4, 7, "寫 status：up／down／changed；變為 up 時記 up_since", prop=True)
    t8 = s.box(1, 8, "觸發 sensor：\nstatus 為 up？", prop=True, kind="dec")
    nt = s.box(1, 9, "不觸發；恢復 up 後 run key 改變，再觸發", prop=True, dy=-40)
    p9 = s.box(2, 8, "run_unit：服務代理組請求（只送啟用它的 project）", prop=True)
    s9 = s.box(3, 8, "POST /run：執行 run(ctx, inputs, prev, cfg)，回 StageResult、models、blobs", prop=True)
    d10 = s.box(2, 10, "回應？", prop=True, kind="dec")
    ok = s.box(2, 11, "200 且 build 相符：檢查 output_types、within、blob 雜湊後原子提交", prop=True, dy=-55)
    fl = s.box(2, 11, "記為失敗：例外、逾時、無效回應、build_mismatch", prop=True, dy=55)
    dn = s.box(4, 11, "連不上：不提交、status 設為 down；仍 pending，同指紋滿 3 次後由人重跑", prop=True)

    P_ = E_PROP + ORTHO
    p.edge(a1, s1, "", P_, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(a2, p2, "", P_, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(p2, s1, "GET /manifest", P_, exit=(0.5, 1), entry=(1, 0.5))
    p.edge(p2, d3, "", P_, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(d3, r3, "否", P_, exit=(0.5, 0), entry=(0.5, 1))
    p.edge(d3, w4, "是", P_, exit=(1, 0.5), entry=(0.5, 0))
    p.edge(w4, g5, "指令接著重新載入", P_, exit=(1, 0.5), entry=(0.5, 1))
    p.edge(g5, h6, "", P_, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(h6, p6, "", P_, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(p6, s6, "", P_, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(s6, d7, "回應", P_, exit=(1, 0.5), entry=(0.5, 1))
    p.edge(d7, o7, "changed", P_, exit=(0.5, 0), entry=(0.5, 1))
    p.edge(d7, w7, "寫入結果", P_, exit=(1, 0.5), entry=(0.5, 0))
    p.edge(w7, t8, "讀 status", P_, exit=(1, 0.5), entry=(0, 0.5), points=[(s.cx(8) - 110, s.lane_y[4][0] + 60), (s.cx(8) - 110, s.lane_y[1][0] + 85)])
    p.edge(t8, nt, "否", P_, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(t8, p9, "是：run_unit", P_, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(p9, s9, "POST /run", P_, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(s9, d10, "", P_, exit=(1, 0.5), entry=(0, 0.5), points=[(s.cx(9) + 40, s.lane_y[3][0] + 65), (s.cx(9) + 40, s.lane_y[2][0] + 110)])
    p.edge(d10, ok, "200", P_, exit=(0.5, 0), entry=(0, 0.5))
    p.edge(d10, fl, "失敗", P_, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(d10, dn, "連不上", P_, exit=(0.5, 1), entry=(0, 0.5))
    legend(p, LX, s.bottom + 20, 640, ["Plugin 服務在平台之外，由 pipeline 提供者架設（D156、D157）", "原有的機密等級上限判斷依 D177 移除；送哪些 project 的內容由誰把關待決"])
    return p


def swim3():
    p = Page("泳道 3 取用授權")
    y = title(p, LX, 20, 2000, "泳道圖 3：取用授權（申請、核准、取用、撤銷）",
              "依據：control.py、access.py、driver.py（revoke 標 M2 未實作）；A1 7.2、7.3；design-notes 2.4、2.5（D6、D18、D79、D94）；提案 access-four-formats（discover，D168–D172）。申請、簽核、撤銷、失效是 A1 已定、尚未實作。")
    lanes = [("申請方\n（Agent 開發團隊、其他團隊）", 120, False), ("取用方\n（Agent 系統、其他團隊的應用）", 120, False),
             ("Access layer", 120, False), ("Control plane", 150, False), ("簽核系統", 110, False),
             ("資料管理者\n（指定簽核人員）", 130, False)]
    s = Swim(p, y + 10, lanes, 12, x0=LX)
    dsc = s.box(0, 0, "提案：discover 列出已上 catalog 的 artifact 與 granted", prop=True)
    q1 = s.box(1, 0, "query 一個還沒有 grant 的 artifact")
    a1 = s.box(2, 0, "已上 catalog 回 no_grant；未上 catalog 回 not_found")
    r2 = s.box(0, 1, "request_grant(artifact, purpose)（A1 7.3，只有簽名）", prop=C)
    c3 = s.box(3, 2, "判定是否需簽、送給誰（D6；設計 2.5）", prop=C)
    d4 = s.box(3, 3, "符合 auto-approve rule？", prop=C, kind="dec")
    s5 = s.box(4, 4, "送件給資料管理 project 的指定簽核人員", prop=C)
    m5 = s.box(5, 4, "審視用途與成員名單後核准", prop=C)
    cb = s.box(4, 5, "callback 回寫結果", prop=C)
    g6 = s.box(3, 6, "寫入 grant（用途、到期日）", prop=C)
    mg = s.box(5, 6, "現行：直接呼叫 control.grant（以平台內指定核准人暫代）")
    gi = s.box(3, 7, "insert control.grants（access_project, artifact）")
    q8 = s.box(1, 8, "query(principal, access_project, …)")
    a8 = s.box(2, 8, "每次即時查成員資格與 grant，回 envelope")
    rv = s.box(5, 9, "撤銷 grant（成員異動時由簽核人員決定，D18）", prop=C)
    x9 = s.box(3, 9, "刪除 grant：立即生效，含鎖定的舊版（A1 7.3 第 4 點）", prop=C)
    ex = s.box(3, 10, "到期日到，或調取 project 結束：grant 失效（設計 2.4）", prop=C)
    q11 = s.box(1, 11, "再次 query")
    a11 = s.box(2, 11, "查無 grant：回 no_grant／not_found")
    P_, C_ = E_PROP + ORTHO, E_CONF + ORTHO
    p.edge(q1, a1, "", exit=(0.5, 1), entry=(0.5, 0))
    p.edge(a1, r2, "得知可以申請", C_, exit=(1, 0.5), entry=(0.5, 1))
    p.edge(dsc, r2, "", P_, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(r2, c3, "回 RequestId，進入簽核", C_, exit=(1, 0.5), entry=(0.5, 0))
    p.edge(c3, d4, "", C_, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(d4, s5, "否", C_, exit=(0.5, 1), entry=(0, 0.5))
    p.edge(s5, m5, "", C_, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(m5, cb, "核准", C_, exit=(1, 0.5), entry=(0.5, 1))
    p.edge(cb, g6, "", C_, exit=(1, 0.5), entry=(0.5, 1))
    p.edge(d4, g6, "是", C_, exit=(0.5, 0), entry=(0.5, 0), points=[(s.cx(3), s.lane_y[3][0] + 22), (s.cx(6), s.lane_y[3][0] + 22)])
    p.edge(mg, gi, "", exit=(1, 0.5), entry=(0.5, 1))
    p.edge(q8, a8, "", exit=(0.5, 1), entry=(0.5, 0))
    p.edge(a8, gi, "查 grants", exit=(0.5, 1), entry=(1, 0.5))
    p.edge(rv, x9, "", C_, exit=(0.5, 0), entry=(0.5, 1))
    p.edge(q11, a11, "", exit=(0.5, 1), entry=(0.5, 0))
    legend(p, LX, s.bottom + 20, 700, ["申請被駁回之後的去向：契約與設計都沒有定義，所以沒有畫", "到期失效沒有觸發的步驟：由時間或調取 project 結束引起"])
    return p


def swim4():
    p = Page("泳道 4 撤回來源文件")
    y = title(p, LX, 20, 1900, "泳道圖 4：撤回一份來源文件（除標「提案」者外全部已確認、尚未實作；現行程式沒有撤回）",
              "依據：A1 1.6、5.2（ctx.blob.put）、7.1、7.3 第 4 點；design-notes 2.3、3.6（D23、D79、D81）；D163（查詢時以 lineage_ids 排除、安全性撤回實際刪除）。driver.withdraw 標 M3、revoke 標 M2，皆未實作。")
    lanes = [("來源系統", 110, False), ("資料管理者", 120, False), ("Pipeline 服務\n（撤回傳播）", 130, False),
             ("衍生資料", 140, False), ("Serving store", 130, False), ("Access layer", 130, False),
             ("取用方\n（Agent 系統、其他團隊的應用）", 120, False)]
    s = Swim(p, y + 10, lanes, 8, x0=LX)
    s0 = s.box(0, 0, "來源端刪除（connector 偵測）", prop=C)
    p1 = s.box(2, 0, "產生撤回提議（D81）", prop=C)
    m1 = s.box(1, 1, "確認撤回；或主動發起撤回", prop=C)
    d2 = s.box(2, 2, "原因？", prop=C, kind="dec")
    st = s.box(3, 2, "過期或被取代：後代標 stale，仍可見並帶標記（D23）", prop=C)
    t3 = s.box(3, 3, "撤回：來源版本與沿實際輸入集合（D195 起存在 input_sets）的後代改 tombstoned；安全性撤回清除 payload（A1 1.6）", prop=C, w=180)
    a3 = s.box(3, 4, "衍生 asset 隨 record 一起撤回（A1 5.2）", prop=C)
    e4 = s.box(4, 5, "安全性撤回：artifact.erase 刪除各版本、各部件中 lineage_ids 相交的資料", prop=C)
    f5 = s.box(5, 6, "每次查詢排除 lineage_ids 與已撤回 id 相交者，含鎖定的舊版（D163）", prop=C)
    r6 = s.box(5, 7, "提案（Q9）：目標全部看不到的部件間引用從回傳的 refs 拿掉，不透露被撤回的鍵", prop=True)
    c7 = s.box(6, 7, "之後查不到；已交付出去的內容平台收不回（README 第 5 節第 8 項）", note=True)
    P_ = E_CONF + ORTHO
    p.edge(s0, p1, "", P_, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(p1, m1, "", P_, exit=(1, 0.5), entry=(0.5, 1))
    p.edge(m1, d2, "", P_, exit=(1, 0.5), entry=(0.5, 0))
    p.edge(d2, st, "過期、被取代", P_, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(d2, t3, "撤回", P_, exit=(1, 0.5), entry=(0.5, 0))
    p.edge(t3, a3, "", P_, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(a3, e4, "", P_, exit=(1, 0.5), entry=(0.5, 0))
    p.edge(t3, f5, "讀已撤回的 id（資料流 15）", P_, exit=(0.5, 1), entry=(0, 0.5))
    p.edge(f5, r6, "", E_PROP + ORTHO, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(r6, c7, "", P_, exit=(0.5, 1), entry=(0.5, 0))
    legend(p, LX, s.bottom + 20, 700, ["灰色便條：設計上的界線，不是步驟"])
    return p
