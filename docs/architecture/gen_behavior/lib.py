"""draw.io 產生器的共用部分：樣式、頁面、泳道、序列、狀態圖的小工具。"""
from xml.sax.saxutils import escape

FONT = "fontFamily=Helvetica;"
IMPL_BOX = "spacingLeft=6;spacingRight=6;rounded=1;arcSize=10;html=1;whiteSpace=wrap;fontSize=12;fontColor=#0B2A4A;fillColor=#9CD3F5;strokeColor=#2086C9;" + FONT
PROP_BOX = "spacingLeft=6;spacingRight=6;rounded=1;arcSize=10;html=1;whiteSpace=wrap;fontSize=12;fontColor=#3B2557;fillColor=#ffffff;strokeColor=#7A4FA0;dashed=1;strokeWidth=2;" + FONT
IMPL_STATE = "rounded=1;arcSize=40;html=1;whiteSpace=wrap;fontSize=12;fontColor=#0B2A4A;fillColor=#9CD3F5;strokeColor=#2086C9;" + FONT
PROP_STATE = "rounded=1;arcSize=40;html=1;whiteSpace=wrap;fontSize=12;fontColor=#3B2557;fillColor=#ffffff;strokeColor=#7A4FA0;dashed=1;strokeWidth=2;" + FONT
IMPL_DEC = "rhombus;html=1;whiteSpace=wrap;fontSize=11;fontColor=#0B2A4A;fillColor=#9CD3F5;strokeColor=#2086C9;" + FONT
PROP_DEC = "rhombus;html=1;whiteSpace=wrap;fontSize=11;fontColor=#3B2557;fillColor=#ffffff;strokeColor=#7A4FA0;dashed=1;strokeWidth=2;" + FONT
NOTE = "shape=note;size=10;html=1;whiteSpace=wrap;align=left;verticalAlign=top;spacingLeft=6;spacingTop=2;fontSize=11;fontColor=#404040;fillColor=#F7F7F7;strokeColor=#A0A0A0;" + FONT
LEGEND = "rounded=0;html=1;whiteSpace=wrap;align=left;verticalAlign=top;spacingLeft=8;spacingTop=4;fontSize=11;fillColor=#ffffff;strokeColor=#999999;" + FONT
TITLE = "text;html=1;align=left;verticalAlign=top;fontSize=16;fontStyle=1;fontColor=#0B2A4A;whiteSpace=wrap;" + FONT
SUB = "text;html=1;align=left;verticalAlign=top;fontSize=11;fontColor=#404040;whiteSpace=wrap;" + FONT
GROUP = "rounded=1;arcSize=4;html=1;whiteSpace=wrap;fillColor=none;strokeColor=#A0A0A0;verticalAlign=top;align=left;spacingLeft=10;spacingTop=4;fontSize=12;fontStyle=1;fontColor=#404040;" + FONT
PROP_GROUP = "rounded=1;arcSize=4;html=1;whiteSpace=wrap;fillColor=none;strokeColor=#7A4FA0;dashed=1;strokeWidth=2;verticalAlign=top;align=left;spacingLeft=10;spacingTop=4;fontSize=12;fontStyle=1;fontColor=#3B2557;" + FONT
INIT = "ellipse;html=1;fillColor=#333333;strokeColor=#333333;"
FINAL = "ellipse;shape=endState;html=1;fillColor=#333333;strokeColor=#333333;"
PROP_INIT = "ellipse;html=1;fillColor=#7A4FA0;strokeColor=#7A4FA0;"
PROP_FINAL = "ellipse;shape=endState;html=1;fillColor=#7A4FA0;strokeColor=#7A4FA0;"

E_BASE = "html=1;endArrow=blockThin;endFill=1;fontSize=11;labelBackgroundColor=#ffffff;" + FONT
E_IMPL = E_BASE + "strokeColor=#828282;fontColor=#404040;"
E_PROP = E_BASE + "strokeColor=#7A4FA0;dashed=1;strokeWidth=1.5;fontColor=#5B3A7E;"
ORTHO = "edgeStyle=orthogonalEdgeStyle;rounded=1;orthogonalLoop=1;jettySize=auto;"
STRAIGHT = "edgeStyle=none;rounded=0;"

LANE = "swimlane;horizontal=0;html=1;startSize=120;fontSize=13;fontStyle=1;fillColor=#F2F7FB;strokeColor=#A0A0A0;fontColor=#0B2A4A;swimlaneFillColor=#ffffff;whiteSpace=wrap;" + FONT
PROP_LANE = "swimlane;horizontal=0;html=1;startSize=120;fontSize=13;fontStyle=1;fillColor=#F4EFF8;strokeColor=#A0A0A0;fontColor=#3B2557;swimlaneFillColor=#ffffff;whiteSpace=wrap;" + FONT


# 三種狀態：prop=False 已實作；prop=C 已確認、尚未實作（綠色虛線）；prop=True 提案、待需求方確認（紫色虛線）
C = "c"
GREEN = {"#7A4FA0": "#2E7D32", "#3B2557": "#1B5E20", "#5B3A7E": "#1B5E20", "#F4EFF8": "#EEF6EE", "#FBF8FD": "#F3F9F3"}


def green(style):
    for a, b in GREEN.items():
        style = style.replace(a, b)
    return style


def pick(prop, impl, purple):
    return impl if not prop else (green(purple) if prop == C else purple)


E_CONF = green(E_PROP)


def tw(s, size=11):
    """估計單行文字寬度。"""
    w = 0
    for ch in s:
        w += size * 1.0 if ord(ch) > 0x2E80 else size * 0.62
    return w


def lines_needed(text, width, size=11):
    n = 0
    for part in text.split("\n"):
        n += max(1, int(tw(part, size) / max(width, 1)) + 1 if tw(part, size) > width else 1)
    return n


def h(text):
    return escape(escape(text).replace("\n", "<br>"), {'"': "&quot;"})


class Page:
    def __init__(self, name):
        self.name, self.cells, self.n = name, [], 2

    def _id(self):
        self.n += 1
        return f"c{self.n}"

    def vertex(self, x, y, w, hgt, text, style, html_text=None):
        i = self._id()
        val = escape(html_text, {'"': "&quot;"}) if html_text is not None else h(text)
        self.cells.append(f'<mxCell id="{i}" value="{val}" style="{style}" vertex="1" parent="1">'
                          f'<mxGeometry x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" height="{hgt:.0f}" as="geometry"/></mxCell>')
        return i

    def edge(self, s, t, label="", style=E_IMPL + ORTHO, exit=None, entry=None, points=(), label_pos=None, label_off=None,
             sp=None, tp=None):
        i = self._id()
        st = style
        if exit:
            st += f"exitX={exit[0]};exitY={exit[1]};exitDx=0;exitDy=0;"
        if entry:
            st += f"entryX={entry[0]};entryY={entry[1]};entryDx=0;entryDy=0;"
        attrs = (f' source="{s}"' if s else "") + (f' target="{t}"' if t else "")
        geo_attr = f' x="{label_pos}"' if label_pos is not None else ""
        inner = ""
        if sp:
            inner += f'<mxPoint x="{sp[0]:.0f}" y="{sp[1]:.0f}" as="sourcePoint"/>'
        if tp:
            inner += f'<mxPoint x="{tp[0]:.0f}" y="{tp[1]:.0f}" as="targetPoint"/>'
        if points:
            inner += '<Array as="points">' + "".join(f'<mxPoint x="{x:.0f}" y="{y:.0f}"/>' for x, y in points) + "</Array>"
        if label_off:
            inner += f'<mxPoint x="{label_off[0]}" y="{label_off[1]}" as="offset"/>'
        self.cells.append(f'<mxCell id="{i}" value="{h(label)}" style="{st}" edge="1" parent="1"{attrs}>'
                          f'<mxGeometry relative="1"{geo_attr} as="geometry">{inner}</mxGeometry></mxCell>')
        return i

    def xml(self):
        return (f'<diagram id="{escape(self.name)}" name="{escape(self.name)}"><mxGraphModel dx="1600" dy="900" grid="0" gridSize="10" guides="1" '
                f'tooltips="1" connect="1" arrows="1" fold="1" page="0" pageScale="1" pageWidth="1600" pageHeight="900" math="0" shadow="0">'
                f'<root><mxCell id="0"/><mxCell id="1" parent="0"/>{"".join(self.cells)}</root></mxGraphModel></diagram>')


def legend(p, x, y, w, extra=()):
    rows = ["<b>圖例</b>",
            "藍色實線框、灰色實線箭頭：已實作（現行程式）",
            "<font color='#1B5E20'>綠色虛線框、綠色虛線箭頭：已確認（A1 契約或需求方已確認的決定）、尚未實作</font>",
            "<font color='#5B3A7E'>紫色虛線框、紫色虛線箭頭：提案、待需求方確認</font>"] + list(extra)
    return p.vertex(x, y, w, 18 + 16 * len(rows), "", LEGEND, html_text="<br>".join(rows))


def title(p, x, y, w, t, sub):
    p.vertex(x, y, w, 26, t, TITLE)
    n = sum(lines_needed(s, w - 10, 11) for s in sub.split("\n"))
    p.vertex(x, y + 28, w, 16 * n + 6, sub, SUB)
    return y + 28 + 16 * n + 6


# ---------- 泳道 ----------
class Swim:
    def __init__(self, page, top, lanes, ncols, colw=200, x0=0, boxw=170):
        """lanes：[(名稱, 高度, 是否提案)]"""
        self.p, self.colw, self.x0, self.boxw = page, colw, x0, boxw
        self.width = 120 + ncols * colw + 20
        self.lane_y = []
        y = top
        for name, hgt, prop in lanes:
            page.vertex(x0, y, self.width, hgt, name, pick(prop, LANE, PROP_LANE))
            self.lane_y.append((y, hgt))
            y += hgt
        self.bottom = y

    def cx(self, col):
        return self.x0 + 120 + col * self.colw + self.colw / 2

    def box(self, lane, col, text, prop=False, dy=0, w=None, kind="box", note=False):
        w = w or self.boxw
        ly, lh = self.lane_y[lane]
        if kind == "dec":
            bw, bh = (150, 100) if len(text) > 8 else (120, 80)
            style = pick(prop, IMPL_DEC, PROP_DEC)
        else:
            bw = w
            nl = lines_needed(text, bw - 20, 12 if not note else 11)
            bh = max(50, nl * 16 + 16)
            style = NOTE if note else pick(prop, IMPL_BOX, PROP_BOX)
        x = self.cx(col) - bw / 2
        y = ly + lh / 2 - bh / 2 + dy
        return self.p.vertex(x, y, bw, bh, text, style)


# ---------- 序列圖 ----------
class Seq:
    def __init__(self, page, top, names, xs, headw=170):
        self.p, self.xs, self.top = page, xs, top
        self.heads = []
        for (name, prop), x in zip(names, xs):
            nl = lines_needed(name, headw - 12, 12)
            self.heads.append((x, name, prop, max(46, nl * 16 + 14)))
        self.head_h = max(hh for *_, hh in self.heads)
        for x, name, prop, hh in self.heads:
            page.vertex(x - headw / 2, top, headw, self.head_h, name, pick(prop, IMPL_BOX, PROP_BOX))
        self.y = top + self.head_h + 30
        self.life_at = len(page.cells)
        self.frames = []
        self.deferred = []

    def _label(self, x1, x2, y, text, prop, align="center"):
        w = abs(x2 - x1) - 16
        w = max(w, 120)
        nl = lines_needed(text, w, 11)
        hh = nl * 15 + 2
        style = SUB.replace("align=left", f"align={align}").replace("verticalAlign=top", "verticalAlign=bottom") + "labelBackgroundColor=#ffffff;"
        style = pick(prop, style, style.replace("fontColor=#404040", "fontColor=#5B3A7E"))
        cx = (x1 + x2) / 2
        self.deferred.append((cx - w / 2, y - hh - 1, w, hh, text, style))
        return hh

    def msg(self, a, b, text, prop=False, ret=False, gap=12):
        x1, x2 = self.xs[a], self.xs[b]
        w = abs(x2 - x1) - 16
        nl = lines_needed(text, max(w, 120), 11)
        self.y += nl * 15 + 2
        st = pick(prop, E_IMPL, E_PROP) + STRAIGHT
        if ret:
            st += "dashed=1;endArrow=open;endFill=0;"
        self.p.edge(None, None, "", st, sp=(x1, self.y), tp=(x2, self.y))
        self._label(x1, x2, self.y, text, prop)
        self.y += gap

    def self_(self, a, text, prop=False, width=260, gap=12):
        x = self.xs[a]
        nl = lines_needed(text, width - 8, 11)
        hh = max(22, nl * 15 + 4)
        y1 = self.y + 4
        st = pick(prop, E_IMPL, E_PROP) + "edgeStyle=none;rounded=0;"
        self.p.edge(None, None, "", st, sp=(x, y1), tp=(x + 4, y1 + hh), points=[(x + 30, y1), (x + 30, y1 + hh)])
        style = SUB + "labelBackgroundColor=#ffffff;verticalAlign=middle;"
        style = pick(prop, style, style.replace("fontColor=#404040", "fontColor=#5B3A7E"))
        self.deferred.append((x + 36, y1, width, hh, text, style))
        self.y = y1 + hh + gap

    def note(self, a, b, text, prop=False, pad=70):
        x1, x2 = self.xs[a] - pad, self.xs[b] + pad
        nl = lines_needed(text, x2 - x1 - 14, 11)
        hh = nl * 15 + 10
        self.y += 6
        st = pick(prop, NOTE, NOTE.replace("strokeColor=#A0A0A0", "strokeColor=#7A4FA0;dashed=1").replace("fontColor=#404040", "fontColor=#3B2557").replace("fillColor=#F7F7F7", "fillColor=#FBF8FD"))
        self.deferred.append((x1, self.y, x2 - x1, hh, text, st))
        self.y += hh + 10

    def frame(self, a, b, kind, cond, prop=False, pad=90):
        self.y += 8
        self.frames.append([a, b, kind, cond, prop, pad, self.y, []])
        self.y += 24

    def else_(self, cond):
        self.y += 6
        self.frames[-1][7].append((self.y, cond))
        self.y += 22

    def end(self):
        a, b, kind, cond, prop, pad, y0, elses = self.frames.pop()
        self.y += 6
        x1, x2 = self.xs[a] - pad, self.xs[b] + pad
        col = pick(prop, "#666666", "#7A4FA0")
        fc = pick(prop, "#333333", "#3B2557")
        dash = "dashed=1;" if prop else ""
        self.p.vertex(x1, y0, x2 - x1, self.y - y0, "", f"rounded=0;html=1;fillColor=none;strokeColor={col};{dash}")
        tag = f"<b>{escape(kind)}</b> [{escape(cond)}]"
        self.p.vertex(x1, y0, min(x2 - x1, tw(kind + cond, 11) + 40), 20, "",
                      f"rounded=0;html=1;fillColor=#ffffff;strokeColor={col};{dash}align=left;spacingLeft=4;fontSize=11;fontColor={fc};{FONT}",
                      html_text=tag)
        for ye, c in elses:
            self.p.edge(None, None, "", f"html=1;endArrow=none;dashed=1;strokeColor={col};", sp=(x1, ye), tp=(x2, ye))
            self.p.vertex(x1 + 4, ye + 1, tw(c, 11) + 24, 18, f"[{c}]", SUB.replace("fontColor=#404040", f"fontColor={fc}") + "labelBackgroundColor=#ffffff;")
        self.y += 8

    def finish(self):
        self.y += 20
        for x, name, prop, hh in self.heads:
            self.p.edge(None, None, "", "html=1;endArrow=none;dashed=1;strokeColor=#9A9A9A;", sp=(x, self.top + self.head_h), tp=(x, self.y))
            self.p.cells.insert(self.life_at, self.p.cells.pop())
        for args in self.deferred:
            self.p.vertex(*args)
        return self.y
