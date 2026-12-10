from lib import *

LX = 40
SW, SH = 170, 54
SI = E_IMPL + STRAIGHT
SP = E_PROP + STRAIGHT
SC = E_CONF + STRAIGHT


def st(p, x, y, text, prop=False, w=SW, hh=SH):
    return p.vertex(x, y, w, hh, text, pick(prop, IMPL_STATE, PROP_STATE))


def dot(p, x, y, final=False, prop=False):
    style = pick(prop, FINAL, PROP_FINAL) if final else pick(prop, INIT, PROP_INIT)
    return p.vertex(x, y, 26 if final else 22, 26 if final else 22, "", style)


def note(p, x, y, w, text, prop=False):
    n = sum(lines_needed(t, w - 16, 11) for t in text.split("\n"))
    sty = pick(prop, NOTE, NOTE.replace("strokeColor=#A0A0A0", "strokeColor=#7A4FA0;dashed=1").replace("fontColor=#404040", "fontColor=#3B2557").replace("fillColor=#F7F7F7", "fillColor=#FBF8FD"))
    return p.vertex(x, y, w, n * 15 + 14, text, sty)


def state1():
    p = Page("狀態 1 處理單位")
    y0 = title(p, LX, 20, 1700, "狀態圖 1：一個（plugin, 處理單位）的狀態",
               "狀態名稱是 pipeline.plan() 回傳的值；runs 表只存 ok 或 failed 與輸入指紋。依據：pipeline.plan、run_unit、set_profile、storage.retire、driver.refresh；提案 host-plugin-services 第 6 節、run-on-dagster。")
    gx, gy = LX + 20, y0 + 70
    g = p.vertex(gx, gy, 1300, 560, "列入 plan()：每次呼叫依 runs 表與輸入指紋重新推導", GROUP)
    ax, bx_, cx_ = gx + 60, gx + 520, gx + 980
    ra, rb = gy + 110, gy + 400
    wait = st(p, ax, ra, "wait\n同階段在前的 plugin 還沒跑完")
    pend = st(p, bx_, ra, "pending\n可以執行")
    ok = st(p, cx_, ra, "ok\n輸入與設定都沒變")
    dead = st(p, ax, rb, "dead\n同階段在前的非選用 plugin 失敗")
    unav = st(p, bx_, rb, "unavailable（runs 的值）\nplan 視同 pending", prop=True)
    fail = st(p, cx_, rb, "failed\n上次以同樣的輸入失敗")
    i0 = dot(p, bx_ + 74, y0 + 6)
    p.edge(i0, pend, "新文件上傳（acquire 有 active 的 core/source）", SI, exit=(0.5, 1), entry=(0.5, 0), label_pos=0.3)
    p.edge(wait, pend, "在前的 plugin 都不是\npending／wait", SI, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(pend, ok, "run_unit 提交 status=ok", SI, exit=(1, 0.25), entry=(0, 0.25), label_off=(0, -14))
    p.edge(ok, pend, "input_fp 改變：輸入、cfg、plugin 版本\n（提案：版本含服務的 build）", SI, exit=(0, 0.8), entry=(1, 0.8), label_off=(0, 22))
    p.edge(pend, fail, "", SI, exit=(1, 0.95), entry=(0.15, 0))
    p.vertex(gx + 870, gy + 225, 140, 34, "run_unit 提交\nstatus=failed", SUB)
    p.edge(fail, pend, "", SI, exit=(0, 0.35), entry=(0.85, 1))
    p.vertex(gx + 800, gy + 335, 100, 20, "input_fp 改變", SUB)
    p.edge(fail, ok, "人工重跑成功：\ndriver.refresh\n（提案：Dagster\n介面重跑）", SI + "", exit=(1, 0.5), entry=(1, 0.5),
           points=[(cx_ + 230, rb + 27), (cx_ + 230, ra + 27)])
    p.edge(wait, dead, "在前的非選用 plugin\n變為 failed／dead", SI, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(dead, pend, "在前的 plugin 恢復 ok，\n且本身輸入有變", SI, exit=(1, 0.2), entry=(0, 0.9))
    p.edge(pend, unav, "服務連不上\n（第 1、2 次）", SP, exit=(0.3, 1), entry=(0.3, 0), label_off=(-58, 0))
    p.edge(unav, pend, "服務恢復，\nsensor 再觸發", SP, exit=(0.7, 0), entry=(0.7, 1), label_off=(50, 0))
    p.edge(unav, fail, "同指紋第 3 次連不上：\nServiceUnavailable", SP, exit=(1, 0.6), entry=(0, 0.6))
    out = st(p, gx + 1400, gy + 250, "不列入\n（不在 plan 結果中）", w=160)
    p.edge(g, out, "plugin 被關閉（set_profile\n→ retire 清除 runs）；或上游\n階段有非選用 plugin 不是 ok", SI, exit=(1, 0.3), entry=(0.5, 0), points=[(gx + 1480, gy + 168)])
    p.edge(out, g, "重新啟用（runs 已清除）、\n上游階段全部 ok：\n依輸入重新判斷", SI, exit=(0.5, 1), entry=(1, 0.8), points=[(gx + 1480, gy + 448)])
    note(p, gx, gy + 580, 1300,
         "• 任何狀態：同階段在前的 plugin 為 pending／wait → wait；為非選用的 failed／dead → dead。選用的 plugin 失敗不擋後面的 plugin。\n"
         "• 沒有「執行中」的狀態：執行中的單位在 plan() 裡仍是 pending。也沒有終止狀態。\n"
         "• 輸入為空時判為 ok（不執行，舊輸出留著；pipeline.py 的 ponytail 註記）；若上次失敗則仍是 failed。\n"
         "• pending → failed 的原因，現行只有 plugin 的例外；提案另有服務的例外、逾時、無效回應、build_mismatch。\n"
         "• failed 不會自動重跑：要等輸入指紋改變，或有人以 refresh 重跑（refresh 不經 plan，直接執行並提交）。")
    legend(p, gx, gy + 700, 600)
    return p


def state2():
    p = Page("狀態 2 Record")
    y0 = title(p, LX, 20, 1400, "狀態圖 2：一筆 record（兩個獨立的欄位）",
               "左：storage 的 live 旗標（已實作，決定是不是「現行輸出」）。右：record 的 state（A1 1.6）；程式只寫入 active。依據：storage.commit、retire、records；pipeline._execute、upload；A1 1.5、1.6；D23、D82。")
    ax = LX + 20
    p.vertex(ax, y0 + 20, 520, 470, "已實作：live（dp_<key>.records 的欄位）", GROUP)
    i1 = dot(p, ax + 249, y0 + 60)
    live = st(p, ax + 175, y0 + 130, "現行\nlive = true")
    dead = st(p, ax + 175, y0 + 380, "非現行\nlive = false")
    p.edge(i1, live, "commit 寫入新的 id 或新的 rev", SI, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(live, dead, "同一（plugin, 單位）重跑時\n沒有再產生；同 id 寫入新 rev\n時的舊 rev；plugin 被關閉", SI, exit=(0.25, 1), entry=(0.25, 0), label_pos=0, label_off=(-100, 0))
    p.edge(dead, live, "重跑又產生同一\n（id, rev）", SI, exit=(0.75, 0), entry=(0.75, 1), label_pos=0, label_off=(75, 0))
    bx = ax + 580
    p.vertex(bx, y0 + 20, 720, 470, "A1 1.6：state", GROUP)
    i2 = dot(p, bx + 129, y0 + 60)
    act = st(p, bx + 55, y0 + 130, "active\n有效，可見")
    stl = st(p, bx + 470, y0 + 130, "stale\n可見，帶標記", prop=C)
    tom = st(p, bx + 55, y0 + 340, "tombstoned\n不可見", prop=C)
    fin = dot(p, bx + 127, y0 + 445, final=True, prop=C)
    p.edge(i2, act, "框架提交時一律寫 active", SI, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(act, stl, "來源已過期或被取代\n（取代型新版，D82）", SC, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(act, tom, "來源撤回，沿 inputs 傳播；\n安全性撤回清除 payload", SC, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(tom, fin, "終態", SC, exit=(0.5, 1), entry=(0.5, 0), label_pos=0, label_off=(30, 0))
    note(p, LX + 20, y0 + 510, 1300,
         "• 兩個欄位互不影響：plan 與 publish 都只看 live 且 state = active。轉移只能由框架執行（A1 1.6 第 1 點）。\n"
         "• upload 的 supersedes 有存進 payload，但沒有程式把被取代的版本改為 stale；兩個版本都會繼續被處理與發佈。\n"
         "• stale 能否再轉為 tombstoned、取代關係改判後能否回到 active，契約沒有定義，所以沒有畫。")
    legend(p, LX + 20, y0 + 590, 600)
    return p


def state3():
    p = Page("狀態 3 審核")
    y0 = title(p, LX, 20, 1400, "狀態圖 3：審核狀態（reviewed view 中每筆 record 的 review）",
               "審核狀態屬於 reviewed view，不在 record 的 state 中（A1 第 4 節、D41、D43、D111）。A1 已定的審核動作為已確認未實作；review-before-publish（D146）為提案。依據：A1 3.4、3.5、4、7.1；提案 review-before-publish；artifact.publish（現行一律寫 auto-passed）。")
    gx, gy = LX + 330, y0 + 40
    g = p.vertex(gx, gy, 300, 400, "未經人審", GROUP)
    i0 = dot(p, LX + 40, gy + 190)
    ap = st(p, gx + 65, gy + 70, "auto-passed\n通過框架檢查、未經人審")
    fl = st(p, gx + 65, gy + 280, "flagged\n有 warning；不對外", prop=C)
    p.edge(i0, ap, "提交時沒有 warning\n（現行：發佈時一律\n寫 auto-passed）", SI, exit=(1, 0.5), entry=(0, 0.5), label_pos=-0.1)
    p.edge(i0, fl, "提交時有 warning\n（A1 3.5）", SC, exit=(1, 0.5), entry=(0, 0.5), label_pos=-0.1)
    hr = st(p, gx + 560, gy + 100, "human-reviewed\n人核准或修正過", prop=C)
    rj = st(p, gx + 560, gy + 330, "退回（reject）\n不在 reviewed view，下游讀不到", prop=C, w=200)
    rc = st(p, gx + 980, gy + 100, "待重新確認\n（review-before-publish）", prop=True)
    p.edge(g, hr, "approve、correct\n（修正值須通過 schema）", SC, exit=(1, 0.32), entry=(0, 0.5))
    p.edge(g, rj, "reject", SC, exit=(1, 0.88), entry=(0, 0.5))
    p.edge(hr, rc, "重跑後指紋改變或候選不唯一；\n確認前舊的審核內容仍有效", SP, exit=(1, 0.3), entry=(0, 0.3), label_off=(0, -28))
    p.edge(rc, hr, "審核者確認", SP, exit=(0, 0.8), entry=(1, 0.8), label_off=(0, 16))
    p.edge(hr, hr, "重跑後指紋相同且候選唯一：自動沿用到新 id", SP, exit=(0.3, 0), entry=(0.7, 0),
           points=[(gx + 611, gy + 50), (gx + 679, gy + 50)])
    note(p, gx, gy + 430, 1150,
         "• 審核紀錄只能新增，以較新的一筆為準（review-before-publish）。\n"
         "• flagged 與 tombstoned 的項目不出現在回應中（A1 7.1）；review_policy = all 時，定稿只含 human-reviewed（D44）。\n"
         "• A1 第 4 節另有動作 adjudicate（原文有誤時的裁決），它會使狀態變成什麼沒有定義，review-before-publish 也不做，所以沒有畫。")
    legend(p, gx, gy + 520, 600)
    return p


def state4():
    p = Page("狀態 4 Artifact 版本")
    y0 = title(p, LX, 20, 1400, "狀態圖 4：一個 artifact 版本",
               "依據：artifact.publish、resolve（現行）；A1 6、7.3 第 1 點；define-artifact-formats 的同一快照與作廢（D165，已確認未實作）、purge（D167，提案）；review-before-publish 的候選與定稿（D146，提案）。兩者都改 publish，尚未整合。一個版本包含成品全部部件的位置（D178，已確認）；同一 project 的多份成品是否同一快照、一起移動 current 待確認（Q5）。")
    y = y0 + 40
    ic = dot(p, LX + 40, y + 50, prop=True)
    cand = st(p, LX + 260, y + 35, "candidate\n只對審核 grant 可見", prop=True)
    iw = dot(p, LX + 40, y + 360, prop=C)
    wr = st(p, LX + 260, y + 345, "寫入中\n（逐部件寫入三種儲存）", prop=C)
    vo = st(p, LX + 260, y + 540, "作廢\n位置已刪除", prop=C)
    vof = dot(p, LX + 333, y + 650, final=True, prop=C)
    ii = dot(p, LX + 40, y + 213)
    cur = st(p, LX + 680, y + 200, "current\n跟隨 current 的查詢讀它")
    old = st(p, LX + 1080, y + 200, "非 current\n仍可用 name@version 鎖定查詢")
    pg = st(p, LX + 1080, y + 450, "purged\n查詢回 purged", prop=True)
    pgf = dot(p, LX + 1153, y + 580, final=True, prop=True)
    p.edge(ii, cur, "publish（現行：一步完成）", SI, exit=(1, 0.5), entry=(0, 0.5), label_pos=-0.3)
    p.edge(ic, cand, "發佈候選版本", SP, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(cand, cur, "定稿：套用審核結果、\n檢查 review_policy", SP, exit=(1, 0.5), entry=(0.3, 0))
    p.edge(iw, wr, "publish(project)：沒有待處理單位、\n通過發佈時驗證與部件間引用檢查\n（否則拒絕，不建立）", SC, exit=(1, 0.5), entry=(0, 0.5), label_pos=0, label_off=(10, -30))
    p.edge(wr, cur, "快照未變：同一交易\n移動各 artifact 的 current", SC, exit=(1, 0.5), entry=(0.3, 1))
    p.edge(wr, vo, "寫入後快照已變", SC, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(vo, vof, "", SC, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(cur, old, "同一 artifact 再次發佈", SI, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(old, pg, "purge(name, version)；\ncurrent 不能清除", SP, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(pg, pgf, "", SP, exit=(0.5, 1), entry=(0.5, 0))
    note(p, LX + 620, y + 340, 400,
         "• 現行的版本建立後永不刪除，沒有終止狀態。\n"
         "• 撤回作用在項目（查詢時過濾、erase 刪資料），不是版本的狀態；契約沒有「撤回整個版本」。\n"
         "• 版本內容不可變（A1 6 第 1 點）。\n"
         "• 一個版本包含全部部件的位置；purge 刪除全部部件的位置。")
    legend(p, LX + 620, y + 500, 440)
    return p


def state5():
    p = Page("狀態 5 Grant")
    y0 = title(p, LX, 20, 1300, "狀態圖 5：一個 grant（調取 project × artifact）",
               "申請、核准、撤銷、失效為 A1 已定、尚未實作。依據：control.grant、grants（現行）；A1 7.3（request_grant 只有簽名、第 4 點撤銷立即生效）；design-notes 2.4、2.5（D6、D18、D79）。driver.revoke 標 M2，未實作。")
    y = y0 + 40
    ip = dot(p, LX + 40, y + 213, prop=C)
    req = st(p, LX + 260, y + 200, "申請中\n有 RequestId", prop=C)
    ii = dot(p, LX + 734, y + 20)
    ok = st(p, LX + 660, y + 200, "有效\ncontrol.grants 有這一列")
    rv = st(p, LX + 1060, y + 80, "已撤銷", prop=C)
    ex = st(p, LX + 1060, y + 330, "已失效", prop=C)
    rvf = dot(p, LX + 1300, y + 94, final=True, prop=C)
    exf = dot(p, LX + 1300, y + 344, final=True, prop=C)
    p.edge(ip, req, "request_grant(artifact, purpose)", SC, exit=(1, 0.5), entry=(0, 0.5), label_pos=0, label_off=(0, -14))
    p.edge(req, ok, "指定簽核人員核准（簽核系統 callback）\n或符合 auto-approve rule", SC, exit=(1, 0.5), entry=(0, 0.5), label_off=(0, -26))
    p.edge(ii, ok, "現行：control.grant 直接寫入（沒有申請）", SI, exit=(0.5, 1), entry=(0.5, 0), label_pos=-0.2)
    p.edge(ok, rv, "撤銷：立即生效，\n含鎖定的舊版", SC, exit=(1, 0.2), entry=(0, 0.5))
    p.edge(ok, ex, "到期日到；\n調取 project 結束", SC, exit=(1, 0.8), entry=(0, 0.5))
    p.edge(rv, rvf, "", SC, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(ex, exf, "", SC, exit=(1, 0.5), entry=(0, 0.5))
    note(p, LX + 40, y + 440, 1100,
         "• 申請被駁回時的狀態，契約與設計都沒有定義，所以「申請中」沒有畫出駁回的出口。\n"
         "• 現行的 control.grants 只有（access_project, artifact），沒有用途、到期日、申請者、核准者；grant 沒有被刪除的路徑。\n"
         "• 撤銷與失效後的 grant 是刪除還是保留為紀錄，沒有定義。提案 review-before-publish 另加 purpose（use／review）。")
    legend(p, LX + 40, y + 540, 600)
    return p


def state6():
    p = Page("狀態 6 Plugin 服務")
    y0 = title(p, LX, 20, 1300, "狀態圖 6：一個 plugin 服務的註冊與 status（全部為提案 host-plugin-services）",
               "依據：提案 host-plugin-services 的 design 第 6、8、9 節與 spec「健康檢查」與「註冊、啟用」（該節的等級上限依 D177 取消）；run-on-dagster（觸發 sensor 只在 up 時觸發）。")
    y = y0 + 40
    gx = LX + 330
    g = p.vertex(gx, y, 760, 440, "已註冊（control.services 有這一列）", PROP_GROUP)
    i0 = dot(p, LX + 40, y + 209, prop=True)
    up = st(p, gx + 80, y + 190, "up", prop=True, w=130)
    dn = st(p, gx + 560, y + 80, "down", prop=True, w=130)
    ch = st(p, gx + 560, y + 320, "changed\n要重新註冊", prop=True, w=150)
    fin = dot(p, gx + 990, y + 207, final=True, prop=True)
    p.edge(i0, g, "register_service 通過檢查\n（status 的初值提案沒有寫）", SP, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(up, dn, "check_service 連不上或非 200；\nPOST /run 連不上", SP, exit=(1, 0.2), entry=(0, 0.3), label_off=(0, -22))
    p.edge(dn, up, "check_service 連得上且相符：\n記 up_since", SP, exit=(0, 0.75), entry=(1, 0.5), label_off=(0, 18))
    p.edge(up, ch, "manifest（版本以外）或 defaults\n與註冊不同", SP, exit=(1, 0.8), entry=(0, 0.5))
    p.edge(dn, ch, "恢復時 manifest 已變", SP, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(up, up, "只有版本或建置不同：\n更新註冊，單位重新 pending", SP, exit=(0.3, 0), entry=(0.7, 0),
           points=[(gx + 119, y + 120), (gx + 171, y + 120)], label_pos=0, label_off=(0, -14))
    p.edge(ch, g, "同 project 重新註冊（更新）", SP, exit=(0.5, 1), entry=(0.85, 1),
           points=[(gx + 635, y + 410), (gx + 646, y + 410)], label_pos=0, label_off=(0, 0))
    p.edge(g, fin, "remove_service：同一交易內輸出\n不再現行、刪除各 project 設定中\n這個名稱、刪除註冊", SP, exit=(1, 0.5), entry=(0, 0.5))
    note(p, gx, y + 470, 760,
         "• 平台本身不因 status 擋下呼叫，以實際呼叫的結果為準；只有 Dagster 的觸發 sensor 在非 up 時不觸發。\n"
         "• 註冊被拒（name_taken、consent_required 等）時不會產生這一列，不是一個狀態。\n"
         "• status 只寫在註冊表與 sensor 紀錄，沒有告警；長期 down 而沒有移除的服務沒有處置規則（responsibilities 第 3 節）。")
    legend(p, gx, y + 570, 600)
    return p
