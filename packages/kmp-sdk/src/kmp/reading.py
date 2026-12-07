"""把 Extract 的共用 node 寫成可讀的文字，給 Densify 的 plugin 共用（plugin 之間不能互相 import）。只用標準函式庫。

元素之間的關係轉成句子（流程的方向、圖說歸屬、被強調的元素、疊在上面的標記 [D140]），其餘 node 取它的文字。
上下標與刪除線寫進文字；範本上每頁重複的頁首頁尾、只表示版面的關係回傳空字串。
"""
WRAP = {"sup": ("^", ""), "sub": ("_", ""), "strike": ("~~", "~~（已刪除）")}
MARKS = {"check": "打勾", "cross": "打叉", "circle": "圈起來", "frame": "框起來", "underline": "畫底線", "arrow": "箭頭指向",
         "highlight": "以色塊標示", "other": "標記"}


def kind(node) -> str:
    return node["type"].split("@")[0].split("/")[-1].split(".")[-1]


def marked(text: str, spans: list[dict]) -> str:
    """把上下標與刪除線寫進文字：10^-6、~~45 sccm~~（已刪除）。超連結附上網址。"""
    # ponytail: 粗體、顏色等強調不寫進文字，留給原子事實判斷它的意義。
    for s in sorted(spans, key=lambda s: -s["start"]):
        before, after = "".join(WRAP[m][0] for m in s["marks"] if m in WRAP), "".join(WRAP[m][1] for m in s["marks"] if m in WRAP)
        after += f"（{s['link']}）" if "link" in s else ""
        text = text[:s["start"]] + before + text[s["start"]:s["end"]] + after + text[s["end"]:]
    return text


def reader(inputs: list[dict]):
    """回傳 text(node) -> str。inputs 是同一次執行的全部 node：關係的成員要用其他 node 的文字稱呼。"""
    label = {n["id"]: " ".join(n["payload"]["text"].split())[:40] for n in inputs if n["payload"].get("text")}
    label |= {n["payload"]["target"]: label[n["id"]] for n in inputs if kind(n) in ("ocr", "figure") and n["id"] in label}  # 圖片以它的描述代表
    name = lambda i: f"「{label.get(i, '圖形')}」"

    def text(n) -> str:
        p, kind = n["payload"], kind(n)
        if kind == "ocr":  # 整頁影像的 OCR 與原生文字重複，只取圖片的
            return f"圖中文字（OCR）：{p['text']}" if p.get("target_type") == "picture" and p["text"] else ""
        if kind == "figure" and p.get("figure_type") == "page":
            return f"頁面上另有（僅來自整頁解讀）：{p['text']}"
        if kind == "structure":
            m, note = [name(i) for i in p["members"]], f"（{p['note']}）" if p.get("note") else ""
            if p["kind"] == "flow":
                return "\n".join(f"流程：{e.get('from_text') or '?'} {'→' if e.get('directed') else '—'} {e.get('to_text') or '?'}"
                                 for e in p.get("edges", []))
            if p["kind"] == "mark":  # 疊在其他元素上的標記 [D140]；members 的最後一個是被標記的元素
                where = (f"表格（列：{p['cell'].get('row_header') or p['cell']['row']}；欄：{p['cell'].get('col_header') or p['cell']['col']}）"
                         if "cell" in p else "" if "checked" in p else name(p["members"][-1]))
                if "checked" in p:
                    return (f"方格勾選{'：' + where if where else ''}：已勾選{'、'.join(f'「{o}」' for o in p['checked']) or '（無）'}"
                            + (f"；未勾選{'、'.join(f'「{o}」' for o in p['unchecked'])}" if p.get("unchecked") else ""))
                return f"被{MARKS[p['mark']]}：{where}" + (f"的「{p['target_text']}」" if p.get("target_text") else "") + note
            if p["origin"] != "model":  # 程式劃出的群組、外框、格內圖片：成員的文字已各自列出
                return ""
            if p["kind"] == "caption_of" and len(m) > 1:
                return f"{m[0]}說明的是{'、'.join(m[1:])}{note}"
            if p["kind"] == "emphasis":
                return f"被強調：{'、'.join(m)}{note}"
            return f"同一組：{'、'.join(m)}{note}" if p["kind"] == "group" and len(m) > 1 else ""
        if kind == "text":
            if p["role"] in ("header", "footer"):
                return ""
            return ("〔備忘稿〕" if p.get("retained_as") == "notes" else "") + marked(p["text"], p.get("spans", []))
        return p.get("text", "")
    return text
