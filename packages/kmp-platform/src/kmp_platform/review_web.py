"""人工校驗的 HTTP API 與網頁 [D292]。欄位與 docs/interfaces/validation-handoff.md 相同，說明見 docs/interfaces/review-api.md。

這裡只做傳送、畫面要的整理、背景工作與本機的紀錄。決定的檢查、套用、沿用與發佈的規則都在 review、pipeline、artifact，這裡不重做也不放寬。
一個伺服器服務一個 project。呼叫者先載入 plugin，再把成品的部件清單交給 app()。

state 目錄（本機檔案，不是平台的紀錄，不放進 repo）：
- pages/：原檔轉成的畫面（見 preview）。
- <project 的 key>/jobs.json：背景工作的狀態。submissions/：每個 review_id 的結果。timing.jsonl：每頁開啟與通過的時間。
"""
import contextlib
import copy
import csv
import difflib
import functools
import hashlib
import hmac
import io
import ipaddress
import json
import logging
import os
import re
import secrets
import tempfile
import threading
import time
import unicodedata
import warnings
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

import psycopg
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.schemas import SchemaGenerator

from kmp import safety
from kmp.contract import CLASSIFICATION_ORDER

from . import artifact as registry
from . import config, control, pipeline, preview, report, review, services, storage
from .config import pg

log = logging.getLogger("kmp.review")
WEB = Path(__file__).with_name("web")
STATIC = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/app.css": ("app.css", "text/css")}
BODY_MAX = 20 * safety.MB
ROWS = 200       # 一張表一次給畫面幾列。其餘用 /api/records 分段讀
CHANGES = 300    # 版本差異一次最多列幾筆
IMAGE_TYPES = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg", b"RIFF": "image/webp"}  # 只有這些在畫面上顯示。svg 不顯示：它可以帶程式
SHOWN = ("text", "table", "chart", "picture", "ocr", "figure")  # 每一頁都列出的讀取內容。其他種類只在成品直接用到時列出
STEPS = {"extract": "讀取檔案", "densify": "整理成句子", "cluster": "分主題", "synthesize": "寫重點", "compose": "準備成品", "publish": "發佈", "build": "加工"}
CHANGED = "你打開這一頁之後，有人對這一筆做了新的決定。請重新載入再看一次"
_ID = re.compile(r"(?:v_[0-9a-f]{12}|p_[0-9a-f]+)/[nurka]-[0-9a-f]{8,32}(?:\.\d+)?")
_warning = threading.Lock()  # warnings.catch_warnings 會改全行程的設定，所以一次一個


class Refused(Exception):
    """給使用者看的錯誤。"""

    def __init__(self, status: int, message: str, **more):
        super().__init__(message)
        self.status, self.body = status, {"message": message} | more


def _write(path: Path, data) -> None:
    """先寫暫存檔再換名字：中途停電時，檔案不是舊的就是新的。"""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, default=str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


kind = lambda type_: type_.split("@")[0].split("/")[-1].split(".")[-1]


def said(type_: str, payload: dict) -> str:
    """成品的一筆內容寫成一段文字，用來比對兩個版本。"""
    k = kind(type_)
    if k == "row":
        return "；".join(f"{payload.get('labels', {}).get(c, c)}：{v}" for c, v in payload["values"].items())
    if k == "edge":
        return ""
    if k == "node":
        props = payload.get("props") or {}
        return str(props.get("text") or props.get("statement") or props.get("label") or props.get("title") or "")
    return str(payload.get("text") or "")


def unmarked(text: str) -> str:
    """去掉審核狀態的標示：比對兩個版本時，只有人看過而內容沒變的，不算不同。"""
    return text.replace(registry.HUMAN_REVIEWED, registry.UNREVIEWED)


def snapshot(name: str, version: str) -> list[dict]:
    """一個版本發佈時存下的內容。version 可以帶加工版本的尾碼。"""
    row = pg().execute("""select a.project, v.snapshot from control.artifact_versions v join control.artifacts a on a.name = v.name
                          where v.name = %s and v.version = %s""", (name, registry._split(version)[0])).fetchone()
    if not row or not row["snapshot"]:
        raise Refused(404, "沒有這個版本的內容。")
    data = storage.get_blob(control.data_project(row["project"])["key"], row["snapshot"])
    return [json.loads(line) for line in data.splitlines()]


# ---- 原文上有、讀到的內容裡沒有的字 ----

_plain = lambda s: re.sub(r"\s+", "", unicodedata.normalize("NFKC", s)).casefold()


class Heard:
    """這一頁讀到的全部文字。短的字要整個詞相同，長的字只要出現過。"""

    def __init__(self, texts: list[str]):
        self.all = _plain("\n".join(texts))
        self.words = {_plain(w) for t in texts for w in [t, *re.split(r"[\s|:：,，;；。()（）/]+", unicodedata.normalize("NFKC", t))]}

    def __contains__(self, text: str) -> bool:
        p = _plain(text)
        return not re.search(r"\w", p) or p in self.words or (len(p) > 3 or not re.search(r"\d", p)) and p in self.all


def _strings(payload: dict) -> list[str]:
    return [s for k in ("text", "title", "name", "alt") if isinstance(s := payload.get(k), str)] + [str(c.get("text", "")) for c in payload.get("cells", [])]


def _missed(page: dict, heard: Heard, places: list[dict]) -> list[dict]:
    """原檔有、讀到的內容裡沒有的字：[{text, region}|{text, range}|{text, line}]。圖片裡的字沒有文字層，比不到。"""
    out = []
    if page["kind"] == "image":
        for x0, y0, x1, y1, text in page.get("words", []):
            if text in heard:
                continue
            last = out[-1] if out else None
            if last and abs(last["region"][1] - y0) < 0.012 and 0 <= x0 - last["region"][2] < 0.02:  # 同一行相鄰的字接成一段
                last["text"] += " " + text
                last["region"] = [last["region"][0], min(last["region"][1], y0), x1, max(last["region"][3], y1)]
            else:
                out.append({"text": text, "region": [x0, y0, x1, y1]})
    elif page["kind"] == "grid":
        for r, values in page["rows"]:
            out += [{"text": v, "range": f"{_letter(c)}{r}"} for c, v in enumerate(values, 1) if v and v not in heard]
    else:
        covered = {n for p in places for n in range(p["lines"][0], p["lines"][1] + 1) if "lines" in p}
        out += [{"text": t, "line": n} for n, t in enumerate(page["lines"], page["first"]) if t.strip() and n not in covered]
    return out


def _letter(n: int) -> str:
    return (_letter((n - 1) // 26) if n > 26 else "") + chr(65 + (n - 1) % 26)


def _place(loc: dict) -> dict:
    out = {k: loc[k] for k in ("region", "range", "order") if k in loc}
    if m := re.match(r"line:(\d+)-(\d+)", loc.get("anchor", "")):
        out["lines"] = [int(m[1]), int(m[2])]
    return out


class Site:
    """一個 project 的校驗。artifacts：{成品名: 部件清單}，和 publish_parts 相同。"""

    def __init__(self, project: str, artifacts: dict[str, list[dict]], state: Path):
        if not (dp := control.data_project(project)):
            raise ValueError(f"沒有這個 project：{project}")
        self.project, self.key, self.artifacts = project, dp["key"], artifacts
        self.pages_dir, self.dir = Path(state) / "pages", Path(state) / dp["key"]
        for d in (self.pages_dir, self.dir / "submissions"):
            d.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._lock, self._cached = threading.RLock(), (None, None)
        self._starting, self._begin = False, threading.Lock()
        self._converting, self._failed, self._pool = {}, {}, ThreadPoolExecutor(1, thread_name_prefix="kmp-preview")

    # ---- 讀 ----

    def book(self) -> dict:
        """全部現行紀錄與每一筆的狀態。紀錄、決定、執行與設定都沒變時沿用上一次的。"""
        # ponytail: 整個 project 的紀錄留在記憶體。內容達到數十萬筆時，改成依頁讀資料庫
        with self._lock:
            has = storage._has_reviews(self.key)
            stamp = pg().execute(f"""select (select max(seq) from dp_{self.key}.records) as a, (select count(*) from dp_{self.key}.records where live) as b,
                (select max(at) from dp_{self.key}.runs) as c, (select max(version) from control.profiles where project = %s) as d,
                (select md5(string_agg(doc->>'state', ',' order by seq)) from dp_{self.key}.records where stage = 'acquire') as e,
                {f'(select max(seq) from dp_{self.key}.reviews)' if has else '0'} as f""", (self.project,)).fetchone()
            jobs = [j for j in self.jobs() if j["kind"] == "apply"]
            stamp = (tuple(stamp.values()), jobs[-1]["at"] if jobs else None)
            if self._cached[0] != stamp:
                self._cached = (stamp, self._load(jobs[-1]["at"] if jobs else None))
            return self._cached[1]

    def _load(self, applied: str | None) -> dict:
        view = review.View(self.key)
        held = pipeline.inactive(self.key)
        sources = {i: s for i, s in view.sources.items() if i not in held}
        records = {r["id"]: r for st in ("extract", "densify", "cluster", "synthesize") for r in storage.records(self.key, st) if r["id"].split("/")[0] not in held}
        needed = {r["target_id"] for parts in self.artifacts.values() for r in review.unreviewed(self.project, parts)}
        get = lambda i: records.get(i) or storage.get(self.key, i)
        status, now = {}, {}
        for i, r in records.items():
            d = view.of(i)
            status[i] = "human" if d or view.reviewed(r, get) else "todo" if review._by_model(r) else "program"
            if d and d.action == "correct":
                now[i] = view.apply([r])[0]["payload"]
        ran = {(x["plugin"], x["unit"]): x["at"] for st in pipeline.STAGES[1:] for x in storage.runs(self.key, st)}
        memo: dict[str, list] = {}
        words = {}  # 圖片的說明以同一張圖的 OCR 為輸入，但 support 只指到圖片
        for i, r in records.items():
            if kind(r["type"]) == "ocr":
                words.setdefault(r["payload"].get("target"), []).append(i)

        def changed(i):  # 這筆紀錄的上游裡，人改變過內容的時間
            if i not in memo:
                memo[i], r = [], get(i)
                ups = [s["id"] for s in r["lineage"]["support"] if "locator" not in s] if r else []
                for u in ups + (words.get(r["payload"].get("target"), []) if r and kind(r["type"]) == "figure" else []):
                    d = view.of(u)
                    memo[i] = memo[i] + ([datetime.fromisoformat(d.review["at"])] if d and d.changed else []) + changed(u)
            return memo[i]
        # 上游改過，而產生它的 plugin 還沒有重跑：套用時會重寫，現在看它沒有用
        stale = {i for i, r in records.items() if review._by_model(r) and view.of(i) is None and (at := changed(i)) and
                 (done := ran.get((r["version"]["producer"]["plugin"], i.split("/")[0]))) and done < max(at)}
        fresh = {i for i in needed if applied and records[i]["version"]["at"] >= applied and review._by_model(records[i])} if applied else set()
        pages: dict[tuple, list[str]] = {}
        labels = {}
        for i, r in records.items():
            if review._stage(i) in ("extract", "densify"):
                for loc in r["lineage"].get("locators", []):
                    at = (loc["source"], loc["page"])
                    labels.setdefault(at, loc.get("label"))
                    if i not in (here := pages.setdefault(at, [])) and (i in needed or view.of(i) and review._editable(r) or self._listed(r)):
                        here.append(i)
        return {"view": view, "sources": sources, "records": records, "needed": needed, "status": status, "now": now, "fresh": fresh - stale, "stale": stale, "pages": pages, "labels": labels}

    @staticmethod
    def _listed(r: dict) -> bool:
        """這筆紀錄有沒有列在頁上。沒列出的（整頁的紀錄、版面關係等）不會被整頁通過。"""
        if review._stage(r["id"]) == "densify":
            return kind(r["type"]) == "fact"
        return r["type"].startswith("core/node.") and kind(r["type"]) in SHOWN and not (kind(r["type"]) == "ocr" and not r["payload"].get("text"))

    def row(self, book: dict, i: str, rows: tuple[int, int] | None = (0, ROWS)) -> dict:
        """一筆紀錄。欄位名稱同交接格式 2.2。payload 是原始內容，current 是人改正後的內容（沒有改正時沒有這個欄位）。
        rows：表格只給這一段列，partial 說明給了哪一段。"""
        r, d = book["records"][i], book["view"].of(i)
        out = {"id": i, "type": r["type"], "kind": kind(r["type"]), "stage": review._stage(i), "payload": r["payload"], "fingerprint": r["version"]["fingerprint"],
               "classification": r["acl"]["classification"], "locators": r["lineage"].get("locators", []),
               "support": [s["id"] for s in r["lineage"]["support"]], "status": book["status"][i], "needed": i in book["needed"], "new": i in book["fresh"], "stale": i in book["stale"],
               "editable": review._editable(r), "by_human": r["version"]["producer"]["plugin"] == review.HUMAN,
               "decision": d and {k: d.review.get(k) for k in ("target_id", "action", "reason", "reviewer", "at")}}
        if i in book["now"]:
            out["current"] = book["now"][i]
        if rows and (total := r["payload"].get("rows", 0)) > ROWS and kind(r["type"]) == "table":
            cut = lambda p: p | {"text": "", "cells": [c for c in p["cells"] if rows[0] <= c["row"] < rows[1]]}
            out["payload"], out["partial"] = cut(r["payload"]), {"from": rows[0], "to": min(rows[1], total), "total": total}
            if "current" in out:
                out["current"] = cut(out["current"])
        return out

    def _counts(self, book: dict, ids) -> dict:
        c = Counter("stale" if i in book["stale"] else book["status"][i] for i in ids)
        return {k: c[k] for k in ("human", "program", "todo", "stale")}

    def page_list(self, book: dict, sid: str) -> list[int]:
        """這份檔的頁：有紀錄的，加上原檔有而沒有讀到任何內容的（畫面已經轉好時才知道）。"""
        have = {p for s, p in book["pages"] if s == sid}
        shown = self._ready(sid, book)
        return sorted(have | ({p["page"] for p in shown[0]} if shown and shown[0] and shown[0][0]["kind"] != "text" else set()))

    def overview(self) -> dict:
        book, files = self.book(), []
        for sid, src in book["sources"].items():
            pages, shown = [], self._ready(sid, book)
            hidden = {p["page"]: p.get("name") for p in shown[0] if p.get("hidden")} if shown else {}
            for n in self.page_list(book, sid):
                ids = book["pages"].get((sid, n), [])
                pages.append({"page": n, "label": book["labels"].get((sid, n)) or (f"隱藏的「{hidden[n]}」" if n in hidden else f"第 {n} 頁"),
                              **self._counts(book, ids), "new": sum(i in book["fresh"] for i in ids), "needed": sum(i in book["needed"] for i in ids), "empty": not ids})
            files.append({"source": sid, "filename": src["payload"]["filename"], "classification": src["acl"]["classification"], "pages": pages})
        cross = [i for i in book["records"] if review._stage(i) in ("cluster", "synthesize")]
        levels = [f["classification"] for f in files]
        return {"project": self.project, "classification": min(levels, key=CLASSIFICATION_ORDER.index, default=None), "policy": review.policy(self.project), "files": files,
                "topics": self._counts(book, cross) | {"new": sum(i in book["fresh"] for i in cross), "needed": sum(i in book["needed"] for i in cross)},
                "unconfirmed": len(book["view"].unconfirmed(review._enabled(self.project))), "job": self.job(), "artifacts": list(self.artifacts)}

    def page(self, sid: str, n: int) -> dict:
        book = self.book()
        src = self._source(book, sid)
        ids = book["pages"].get((sid, n), [])
        if not ids and n not in self.page_list(book, sid) and (sid, n) not in book["labels"]:
            raise Refused(404, "沒有這一頁。")
        order = lambda i: next((l.get("order", 1e9) for l in book["records"][i]["lineage"]["locators"] if l["source"] == sid and l["page"] == n), 1e9)
        rows = []
        for i in sorted(ids, key=order):  # sorted 是穩定的：位置相同時依產生的順序
            row = self.row(book, i)
            rows.append(row | {"places": [_place(l) for l in row["locators"] if l["source"] == sid and l["page"] == n]})
        return {"source": sid, "filename": src["payload"]["filename"], "page": n, "label": book["labels"].get((sid, n)) or f"第 {n} 頁",
                "classification": src["acl"]["classification"], "records": rows}

    def topics(self) -> dict:
        """跨頁的內容：每個主題的句子與重點，附出處頁。"""
        book, out = self.book(), []

        def member(i):
            r = book["records"].get(i)
            if not r:
                return {"id": i, "text": "（這一筆已經不在現行的內容裡）", "at": []}
            payload, d = book["now"].get(i, r["payload"]), book["view"].of(i)
            return {"id": i, "text": payload.get("text") or payload.get("statement") or "", "rejected": bool(d and d.action == "reject"), "at": self._where(book, r)}
        points: dict[str, list] = {}
        for i, r in book["records"].items():
            if review._stage(i) == "synthesize":
                points.setdefault(r["payload"].get("topic", ""), []).append(self.row(book, i) | {"at": self._where(book, r), "basis": [
                    member(s["id"]) for s in r["lineage"]["support"] if s["id"].partition("/")[2][:1] == pipeline.LAYER["densify"]]})
        for i, r in book["records"].items():
            if review._stage(i) == "cluster":
                keep = set(book["now"].get(i, r["payload"])["members"])
                out.append(self.row(book, i) | {"members": [member(m) | {"kept": m in keep} for m in r["payload"]["members"]], "points": points.pop(r["payload"].get("label", ""), [])})
        for label, rest in points.items():  # 主題改名後、重跑前的重點
            out.append({"id": None, "payload": {"label": label}, "members": [], "points": rest})
        return {"topics": out}

    def _where(self, book: dict, r: dict) -> list[dict]:
        seen = {(l["source"], l["page"]): l for l in r["lineage"].get("locators", []) if l["source"] in book["sources"]}
        return [{"source": s, "page": p, "filename": book["sources"][s]["payload"]["filename"], "label": book["labels"].get((s, p)) or f"第 {p} 頁"} for s, p in seen]

    @staticmethod
    def _source(book: dict, sid: str) -> dict:
        if not (src := book["sources"].get(sid)):
            raise Refused(404, "沒有這個檔，或它已經被新版取代。請重新載入。")
        return src

    def unconfirmed(self) -> list[dict]:
        """檔案換新版或重跑後，找不到對應內容的決定。帶原本與改過的內容，以及可能的對象。"""
        book, out = self.book(), []
        for d in review.unconfirmed(self.project):
            old = storage.get(self.key, d["target_id"])
            out.append(d | {"kind": kind(d["type"]), "before": old["payload"], "by_human": old["version"]["producer"]["plugin"] == review.HUMAN, "fingerprint": old["version"]["fingerprint"],
                            "pages": sorted({l["page"] for l in old["lineage"].get("locators", [])}),
                            "candidates": [self.row(book, i) | {"at": self._where(book, book["records"][i])} for i in d["candidates"] if i in book["records"]]})
        return out

    # ---- 左邊的畫面 ----

    def _ready(self, sid: str, book: dict):
        """已經轉好的畫面。還沒有時回傳 None，不等它。"""
        src = book["sources"][sid]
        ext = Path(src["payload"]["filename"]).suffix.lower().lstrip(".")
        out = self.pages_dir / f"{src['payload']['sha256'][:32]}-{ext}-v{preview.VERSION}"
        if ext in preview.IMAGES or not (out / "pages.json").is_file():
            return None
        return json.loads((out / "pages.json").read_text(encoding="utf-8")), out

    def warm(self) -> None:
        """依序把每個檔轉成畫面。一次一個。"""
        for sid in self.book()["sources"]:
            self._convert(sid)

    def _convert(self, sid: str) -> None:
        src = self.book()["sources"][sid]
        ext = Path(src["payload"]["filename"]).suffix.lower().lstrip(".")
        with self._lock:
            if sid in self._failed or ext in preview.IMAGES or (f := self._converting.get(sid)) and not f.done():
                return

            def work():
                try:
                    preview.pages(storage.get_blob(self.key, src["payload"]["blob"]), ext, self.pages_dir)
                except safety.Rejected as exc:
                    self._failed[sid] = str(exc)
                except Exception:
                    log.exception("轉換畫面失敗")
                    self._failed[sid] = "這個檔轉不成畫面。"
            self._converting[sid] = self._pool.submit(work)

    def retry(self, sid: str) -> None:
        self._failed.pop(sid, None)
        self._convert(sid)

    def picture(self, sid: str, n: int) -> dict:
        """一頁的左邊：{state: ready|working|failed, …}。"""
        book = self.book()
        src = self._source(book, sid)
        ext = Path(src["payload"]["filename"]).suffix.lower().lstrip(".")
        here = [r for r in book["records"].values() if any(l["source"] == sid and l["page"] == n for l in r["lineage"].get("locators", []))]
        places = [_place(l) | {"id": r["id"]} for r in here for l in r["lineage"]["locators"] if l["source"] == sid and l["page"] == n and self._listed(r)]
        if ext in preview.IMAGES:
            shot = next((r["payload"] for r in here if kind(r["type"]) == "page_image"), None)
            if not shot:
                return {"state": "failed", "message": "平台沒有把這張圖轉成可以顯示的影像。它可能是空白的、損壞的，或這台電腦缺少轉圖的程式。請下載原檔對照。"}
            return {"state": "ready", "kind": "image", "image": f"/api/assets/{shot['asset'].removeprefix('assets/')}", "missed": [], "textless": True}
        if not (got := self._ready(sid, book)):
            if sid in self._failed:
                return {"state": "failed", "message": self._failed[sid]}
            self._convert(sid)
            return {"state": "working"}
        pages, _ = got
        page = copy.copy(next((p for p in pages if p["page"] == n), pages[0] if pages[0]["kind"] == "text" else None))
        if not page:
            return {"state": "failed", "message": "原檔轉出的畫面沒有這一頁。請下載原檔對照。"}
        if page["kind"] == "text":  # 整份檔一頁：切出這一頁的行。頁與頁之間沒有紀錄的行歸給前一頁
            starts = sorted({min(p["lines"][0] for p in v) for v in self._lines(book, sid).values()})
            first = min((p["lines"][0] for p in self._lines(book, sid).get(n, [])), default=1)
            nxt = next((s for s in starts if s > first), len(page["lines"]) + 1)
            first = 1 if first == min(starts, default=1) else first
            page |= {"first": first, "lines": page["lines"][first - 1:nxt - 1]}
        view = book["view"]
        texts = [s for r in here if (review._stage(r["id"]) == "extract") and not ((d := view.of(r["id"])) and d.action == "reject") for s in _strings(r["payload"]) + _strings(book["now"].get(r["id"], {}))]
        page["missed"] = _missed(page, Heard(texts), places)
        page["textless"] = page["kind"] == "image" and not page.get("words")
        page.pop("words", None)
        if page["kind"] == "image":
            page["image"] = f"/api/pages/{sid}/{n}/image"
        return {"state": "ready", **page}

    def _lines(self, book, sid) -> dict[int, list[dict]]:
        out = {}
        for r in book["records"].values():
            for l in r["lineage"].get("locators", []) if r["id"].startswith(sid + "/n-") else []:
                if "lines" in (p := _place(l)):
                    out.setdefault(l["page"], []).append(p)
        return out

    def image(self, sid: str, n: int) -> bytes:
        book = self.book()
        self._source(book, sid)
        got = self._ready(sid, book)
        page = got and next((p for p in got[0] if p["page"] == n and p["kind"] == "image"), None)
        if not page:
            raise Refused(404, "這一頁沒有影像。")
        return (got[1] / page["image"]).read_bytes()

    # ---- 寫 ----

    def submit(self, body: dict) -> dict:
        """收下一批決定。同一個 review_id 只處理一次，再送時回傳上次的結果。"""
        rid, decisions, additions = body.get("review_id"), body.get("decisions") or [], body.get("additions") or []
        if not isinstance(rid, str) or not 1 <= len(rid) <= 200:
            raise Refused(400, "review_id 必填，1 到 200 個字。重送同一批時用同一個 review_id。")
        if not all(isinstance(x, list) and all(isinstance(d, dict) for d in x) for x in (decisions, additions)) or not (decisions or additions):
            raise Refused(400, "decisions 與 additions 是清單，至少一邊有內容。")
        if body.get("schema_version", "1") != "1":
            raise Refused(400, "schema_version 只支援 \"1\"。")
        path = self.dir / "submissions" / f"{hashlib.sha256(rid.encode()).hexdigest()}.json"
        digest = hashlib.sha256(json.dumps([decisions, additions], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self._lock, _warning, storage.locked(self.key):  # 和別的程式的提交互斥，所以檢查 seen_at 之後不會有人插隊
            if past := _read(path, None):
                if past["digest"] != digest:
                    raise Refused(409, "這個 review_id 已經用在另一批內容。新的內容請用新的 review_id。")
                if past.get("result"):
                    return past["result"] | {"repeated": True}
            else:
                _write(path, past := {"digest": digest, "at": storage.clock().isoformat()})
            errors, todo, done, view = [], [], [], review.View(self.key)
            for d in decisions:
                last = view.last.get(d.get("target_id")) if isinstance(d.get("target_id"), str) else None
                if last and last.review["at"] > past["at"]:  # 上次寫到一半就中斷，這次是重送
                    if all(last.review.get(k) == d.get(k) for k in ("action", "reviewer", "reason")):
                        done.append(last.review)
                    else:
                        errors.append({"target_id": d["target_id"], "code": "changed", "message": CHANGED})
                    continue
                now = view.of(d["target_id"]) if isinstance(d.get("target_id"), str) else None
                if "seen_at" in d and d["seen_at"] != (now.review["at"] if now else None):
                    errors.append({"target_id": d.get("target_id"), "code": "changed", "message": CHANGED})
                    continue
                todo.append(d)
            added = []
            with warnings.catch_warnings(record=True) as heard:
                warnings.simplefilter("always")
                res = review.submit_many(self.project, todo) if todo else {"accepted": [], "errors": []}
                for n, a in enumerate(additions):
                    try:
                        if missing := [k for k in ("source", "type", "payload", "locator") if not a.get(k)]:
                            raise review.ReviewError(f"缺少 {'、'.join(missing)}")
                        added.append({"index": n, "id": review.add(self.project, *(a[k] for k in ("source", "type", "payload", "locator")), reason=a.get("reason", ""), reviewer=a.get("reviewer", ""))})
                    except (review.ReviewError, TypeError, AttributeError) as exc:
                        errors.append({"index": n, "code": "refused", "message": str(exc)[:500]})
            errors += [e | self._explain(e["message"]) for e in res["errors"]]
            notes = [{"message": _ID.sub("", str(w.message)).rstrip("：、 "), "target_ids": _ID.findall(str(w.message))} for w in heard if issubclass(w.category, UserWarning)]
            result = {"review_id": rid, "accepted": len(done) + len(res["accepted"]) + len(added), "decisions": [{k: d[k] for k in ("target_id", "action", "at")} for d in [*done, *res["accepted"]]],
                      "additions": added, "errors": errors, "warnings": notes}
        _write(path, past | {"result": result})  # 交易已經提交才記結果。這之前中斷時，重送會補完
        return result

    @staticmethod
    def _explain(message: str) -> dict:
        """機器可以判斷的代碼。表格的錯誤另帶列與欄（從 0 起算）。"""
        if "fingerprint" in message or "不是現行紀錄" in message or "沒有紀錄" in message:
            return {"code": "changed"}
        if m := re.search(r"第 (\d+) 列第 (\d+) 欄：?(.*)", message, re.S):
            return {"code": "cell", "row": int(m[1]) - 1, "col": int(m[2]) - 1}
        return {"code": "refused"}

    def timing(self, event: dict) -> None:
        """每頁開啟與通過的時間。只存本機檔案，用來量校驗要花多久。"""
        row = {"at": _now(), "event": event["event"], "source": str(event.get("source", ""))[:40], "page": event.get("page"), "reviewer": str(event.get("reviewer", ""))[:80],
               "seconds": round(min(max(float(event.get("seconds") or 0), 0), 86400), 1)}
        with self._lock, open(self.dir / "timing.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def times(self) -> list[dict]:
        """每頁花的秒數（畫面在前景的時間）、開啟次數與通過的時間。"""
        path, out = self.dir / "timing.jsonl", {}
        for line in path.read_text(encoding="utf-8").splitlines() if path.is_file() else []:
            r = json.loads(line)
            t = out.setdefault((r["source"], r["page"], r["reviewer"]), {"source": r["source"], "page": r["page"], "reviewer": r["reviewer"], "seconds": 0, "opened": 0, "passed_at": None})
            t["opened"] += r["event"] == "open"
            t["seconds"] = round(t["seconds"] + r["seconds"], 1)
            t["passed_at"] = r["at"] if r["event"] == "pass" else t["passed_at"]
        return list(out.values())

    # ---- 背景工作 ----

    def jobs(self) -> list[dict]:
        return _read(self.dir / "jobs.json", [])

    def _save(self, job: dict) -> None:
        with self._lock:
            _write(self.dir / "jobs.json", ([j for j in self.jobs() if j["id"] != job["id"]] + [job])[-50:])

    @contextlib.contextmanager
    def _alone(self):
        """整個 project 同時只有一個工作。鎖在資料庫，所以另一個伺服器也算。行程停止時資料庫會放開它。"""
        k = f"kmp.review.job:{self.key}"
        got = pg().execute("select pg_try_advisory_lock(hashtextextended(%s, 0)) as ok", (k,)).fetchone()["ok"]
        try:
            yield got
        finally:
            if got:
                pg().execute("select pg_advisory_unlock(hashtextextended(%s, 0))", (k,))

    def job(self) -> dict | None:
        """最近的工作。檔案寫「進行中」，但沒有人持有鎖時，就是伺服器在途中停止了。"""
        if not (jobs := self.jobs()) or jobs[-1]["state"] != "running":
            return jobs[-1] if jobs else None
        with self._alone() as free:
            last = self.jobs()[-1]  # 拿到鎖之後再讀一次：工作可能剛好完成
            if free and last["state"] == "running" and not self._starting:
                self._save(last := last | {"state": "interrupted", "ended": _now(), "message": "伺服器在工作途中停止了。已經做完的部分有保存。再按一次，就會接著做沒做完的部分。"})
        return last

    def start(self, name: str, by: str) -> dict:
        ready, box = threading.Event(), {}

        def work():
            try:
                with self._alone() as ok:
                    if not ok:
                        return ready.set()
                    job = {"id": secrets.token_hex(8), "kind": name, "state": "running", "by": by, "at": _now(), "ended": None, "steps": [], "message": "", "versions": {}}
                    self._save(job)
                    box["job"] = job
                    self._starting = False
                    ready.set()
                    try:
                        getattr(self, f"_{name}")(job)
                        job["state"] = "failed" if job.pop("broken", False) else "done"
                    except services.ServiceUnavailable as exc:
                        job |= {"state": "failed", "message": "有一個需要的服務連不上，所以還沒有做完。做完的部分有保存。服務恢復後，再按一次就會接著做。", "detail": str(exc)}
                    except (pipeline.ReviewPending, Refused) as exc:
                        job |= {"state": "failed", "message": "還不能發佈。請看下面還差什麼。" if isinstance(exc, pipeline.ReviewPending) else str(exc), "detail": str(exc)}
                    except Exception as exc:
                        log.exception("背景工作失敗")
                        job |= {"state": "failed", "message": "平台處理時發生錯誤。做完的部分有保存。請把下面的說明交給平台的管理者。", "detail": f"{type(exc).__name__}：{exc}"[:2000]}
                    self._save(job | {"ended": _now()})
            except Exception as exc:
                log.exception("背景工作無法開始")
                box["error"] = exc
            finally:
                self._starting = False
                ready.set()
                if conn := config._local.__dict__.pop("pg", None):
                    conn.close()
        with self._begin:  # 不能用 _lock：工作的執行緒存狀態時要它
            if (last := self.job()) and last["state"] == "running":
                raise Refused(409, "另一個工作還在進行。請等它完成。", job=last)
            self._starting = True
            threading.Thread(target=work, name="kmp-review-job", daemon=True).start()
            ready.wait(60)
        if "job" not in box:
            raise Refused(500 if "error" in box else 409, "工作無法開始。請稍後再試。" if "error" in box else "另一個程式正在處理這個 project。請等它完成。")
        return box["job"]

    def _apply(self, job: dict) -> None:
        """重跑受影響的部分。"""
        left = lambda: sum(s in ("pending", "wait") for s in pipeline.plan(self.project).values())
        job["left"] = left()
        self._save(job)
        failed = []
        for stage, done, secs in pipeline.run_rounds(self.project):
            failed += [r for r in done if r["status"] != "ok"]
            job["steps"].append({"name": STEPS[stage], "done": sum(r["status"] == "ok" for r in done), "failed": sum(r["status"] != "ok" for r in done), "seconds": round(secs, 1)})
            job["left"] = left()
            self._save(job)
        book = self.book()
        job["new"], job["broken"] = len(book["fresh"]), bool(failed)
        names = {r["unit"]: book["sources"][r["unit"]]["payload"]["filename"] if r["unit"] in book["sources"] else "跨檔的內容" for r in failed}
        job["message"] = (f"這些檔有部分內容處理失敗，仍是舊的內容：{'、'.join(sorted(set(names.values())))}。請交給平台的管理者。" if failed else
                          f"修改已經套用。有 {job['new']} 筆內容是新寫出來的，請再看一次。" if job["new"] else "修改已經套用。沒有新寫出來的內容。")

    def _publish(self, job: dict) -> None:
        """發佈每一份成品，再做加工。平台在這裡檢查審核政策、待確認與還沒套用的決定。"""
        for name, parts in self.artifacts.items():
            for step, fn in (("publish", lambda: registry.publish_parts(self.project, name, parts)), ("build", lambda: registry.build(name))):
                start = time.time()
                with _warning, warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    version = fn()
                job["steps"].append({"name": STEPS[step], "done": 1, "failed": 0, "seconds": round(time.time() - start, 1)})
                self._save(job)
            job["versions"][name] = version
        job["message"] = "新的版本做好了。agent 還讀不到它。確認內容後，按「開放給 agent」。"

    def gate(self) -> dict:
        """發佈前還差什麼。只是先告訴人，真正的檢查在 publish_parts。"""
        book, pages = self.book(), Counter()
        policy, cross = review.policy(self.project), 0
        for i in book["needed"] - book["stale"]:
            if review._stage(i) in ("cluster", "synthesize"):
                cross += 1
            else:
                l = book["records"][i]["lineage"]["locators"][0]
                pages[l["source"], l["page"]] += 1
        states = pipeline.plan(self.project).values()
        waiting, failed = sum(s in ("pending", "wait") for s in states), sum(s in ("failed", "dead") for s in states)
        todo = len(book["view"].unconfirmed(review._enabled(self.project)))
        left = [{"source": s, "page": p, "filename": book["sources"][s]["payload"]["filename"], "label": book["labels"].get((s, p)) or f"第 {p} 頁", "count": n} for (s, p), n in sorted(pages.items())]
        return {"policy": policy, "waiting": waiting, "failed": failed, "unconfirmed": todo, "pages": left, "topics": cross,
                "ready": not waiting and not todo and (policy != "all" or not (left or cross)), "versions": self.versions()}

    # ---- 版本與比較 ----

    def versions(self) -> list[dict]:
        out = []
        for name in self.artifacts:
            now = registry.resolve(name)
            rows = pg().execute("""select b.version || '-b' || b.build as version, v.at as at, max(r.at) as released_at, max(r.seq) as seq
                                   from control.artifact_builds b join control.artifact_versions v on v.name = b.name and v.version = b.version
                                   left join control.artifact_releases r on r.name = b.name and r.version = b.version and r.build = b.build
                                   where b.name = %s and b.completed_at is not null group by 1, v.at, b.at order by b.at desc limit 50""", (name,)).fetchall()
            out += [{"artifact": name, "version": r["version"], "published_at": r["at"], "released_at": r["released_at"], "current": bool(now and now["version"] == r["version"])} for r in rows]
        return out

    def release(self, name: str, version: str, by: str) -> str:
        if name not in self.artifacts:
            raise Refused(404, "這個 project 沒有這份成品。")
        try:
            return registry.release(name, version, by)
        except ValueError:
            raise Refused(409, "沒有這個版本，或它還沒有做完。") from None

    def compare(self, name: str, left: str, right: str, tool: str, args: dict) -> dict:
        """同一個查詢對兩個版本。直接呼叫 MCP server 的函式，所以結果就是 agent 會拿到的。"""
        from mcp.server.mcpserver.exceptions import ToolError

        from . import mcp_server
        fns = {"search": (mcp_server.search, {"text", "part", "top_k", "mode"}), "select": (mcp_server.select, {"table", "part", "columns", "where", "group_by", "aggregate", "order_by", "limit", "offset"}),
               "describe": (mcp_server.describe, {"part"})}
        if name not in self.artifacts or tool not in fns:
            raise Refused(400, "成品或查詢的種類不正確。種類是 search、select 或 describe。")
        fn, allowed = fns[tool]
        if not isinstance(args, dict) or set(args) - allowed:
            raise Refused(400, f"{tool} 的參數只能是 {'、'.join(sorted(allowed))}。")
        out = {}
        for side, version in (("left", left), ("right", right)):
            try:
                got = fn(f"{name}@{version}", **args)
            except ToolError as exc:
                got = {"error": str(exc)}
            except TypeError:
                raise Refused(400, f"{tool} 的參數不齊。") from None
            out[side] = {"version": version, "result": got, "rows": [self._hit(i, got.get("files", {})) for i in got.get("items", [])] if tool != "describe" else []}
        texts = {s: {unmarked(r["text"]) for r in out[s]["rows"]} for s in out}
        for side, other in (("left", "right"), ("right", "left")):
            for r in out[side]["rows"]:
                r["same"] = unmarked(r["text"]) in texts[other]
        return out

    @staticmethod
    def _hit(item: dict, files: dict) -> dict:
        c = item["content"]
        text = c.get("text") if isinstance(c.get("text"), str) else "；".join(f"{k}：{v}" for k, v in (c.get("values") or {k: v for k, v in c.items() if k not in ("refs", "key", "part", "labels", "table")}).items())
        at = [{"filename": files.get(l["source"], ""), "source": l["source"], "page": l.get("page"), "label": l.get("label") or (f"第 {l['page']} 頁" if l.get("page") else "")} for l in item.get("locators", [])]
        return {"item_id": item.get("item_id"), "text": text, "values": c.get("values"), "at": [dict(t) for t in dict.fromkeys(tuple(x.items()) for x in at)][:5]}

    def diff(self, name: str, left: str, right: str) -> dict:
        """兩個版本的內容差異，與造成它的人的決定。只比提供者的部件。平台加工的部件由它們轉換而來，內容相同，不重複列。"""
        if name not in self.artifacts:
            raise Refused(404, "這個 project 沒有這份成品。")
        old, new = (self._said(name, v) for v in (left, right))
        at = {r["version"]: r["at"] for r in pg().execute("select version, at from control.artifact_versions where name = %s", (name,))}
        lo, hi = (at[registry._split(v)[0]].astimezone() for v in (left, right))
        choices = [d for d in review.decisions(self.project) if min(lo, hi) < datetime.fromisoformat(d["at"]).astimezone() <= max(lo, hi)]
        book, changes, same = self.book(), [], 0
        for part in dict.fromkeys([*old, *new]):
            a, b = old.get(part, {}), new.get(part, {})
            gone, come = [a[t] for t in a.keys() - b.keys()], [b[t] for t in b.keys() - a.keys()]
            same += len(a.keys() & b.keys())
            for x in gone:  # 有共同的出處，而且文字相近：同一筆的前後
                near = [(difflib.SequenceMatcher(None, x["text"], y["text"]).ratio(), n) for n, y in enumerate(come) if y and set(x["ids"]) & set(y["ids"])] if len(gone) * len(come) < 250_000 else []
                best = max(near, default=(0, -1))
                mate = come[best[1]] if best[0] >= 0.5 else None
                if mate:
                    come[best[1]] = None
                changes.append((part, x, mate))
            changes += [(part, None, y) for y in come if y]
        rows = []
        for part, x, y in sorted(changes, key=lambda c: (c[0], (c[1] or c[2])["text"])):
            ids = {*(x or {"ids": []})["ids"], *(y or {"ids": []})["ids"]}
            why = [{"action": d["action"], "added": d["target_id"] in book["records"] and book["records"][d["target_id"]]["version"]["producer"]["plugin"] == review.HUMAN,
                    "reason": d["reason"], "reviewer": d["reviewer"], "at": d["at"], "what": self._short(d)} for d in choices if ({d["target_id"], *d["applies_to"]} & ids) and
                   (d["action"] != "approve" or d["target_id"] in book["records"] and book["records"][d["target_id"]]["version"]["producer"]["plugin"] == review.HUMAN)]
            rows.append({"part": part, "before": x and x["text"], "after": y and y["text"], "because": why, "review": {"before": x and x["review"], "after": y and y["review"]}})
        return {"same": same, "total": len(rows), "changes": rows[:CHANGES]}

    def _said(self, name: str, version: str) -> dict[str, dict[str, dict]]:
        out, own = {}, {p["name"] for p in self.artifacts[name] if p["composer"] != report.COMPOSER}
        for i in snapshot(name, version):
            if i["part"] in own and (text := said(i["type"], i["payload"])):
                out.setdefault(i["part"], {}).setdefault(unmarked(text), {"text": text, "ids": i["lineage_ids"], "review": i["review"]})
        return out

    def _short(self, d: dict) -> dict:
        old = storage.get(self.key, d["target_id"])["payload"]
        text = lambda p: str(p.get("text") or p.get("statement") or p.get("label") or "")
        return {"before": text(old)[:300], "after": text(d["value"])[:300] if d.get("value") else None}


# ---- HTTP ----

def _api(fn):
    """在 threadpool 執行 fn(site, request, body)，錯誤一律回 {"error": {"message": …}}。"""
    @functools.wraps(fn)
    async def run(request: Request) -> Response:
        body = None
        try:
            if request.method == "POST":
                if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                    raise Refused(415, "內容要是 JSON，Content-Type 是 application/json。")
                data = bytearray()
                async for chunk in request.stream():
                    data += chunk
                    if len(data) > BODY_MAX:
                        raise Refused(413, "一次送的內容太大。請分批送。")
                try:
                    body = json.loads(data)
                except ValueError:
                    raise Refused(400, "內容不是合法的 JSON。") from None
                if not isinstance(body, dict):
                    raise Refused(400, "內容要是 JSON 物件。")
            got = await run_in_threadpool(fn, request.app.state.site, request, body)
            return got if isinstance(got, Response) else _json(got)
        except Refused as exc:
            return _json({"error": exc.body}, exc.status)
        except psycopg.OperationalError:
            log.exception("資料庫連線中斷")
            await run_in_threadpool(_forget)
            return _json({"error": {"message": "資料庫連不上。請稍後再試。"}}, 503)
        except Exception:
            log.exception("處理請求時發生錯誤")  # 不把例外的內容交給瀏覽器
            return _json({"error": {"message": "伺服器發生錯誤。詳細的原因在伺服器的畫面上。"}}, 500)
    return run


def _forget() -> None:
    """丟掉這個執行緒壞掉的連線。"""
    # ponytail: 只清到 threadpool 的其中一條。其他執行緒各自失敗一次後也會走到這裡
    config._local.__dict__.pop("pg", None)


def _json(data, status: int = 200) -> Response:
    return Response(json.dumps(data, ensure_ascii=False, default=lambda x: x.isoformat() if hasattr(x, "isoformat") else str(x)), status, media_type="application/json")


def _name(body: dict, field: str = "by") -> str:
    if not isinstance(v := body.get(field), str) or not v.strip() or len(v) > 200:
        raise Refused(400, f"{field} 必填：誰做的。")
    return v.strip()


@_api
def get_project(site, request, body):
    """
    summary: project 的檔案、每頁的進度、最近的工作
    description: "每頁的 human、program、todo 是三種進度的筆數：人看過、只有程式檢查、還沒看（model 或 OCR 寫的）。needed 是審核政策 all 時還要看的筆數。new 是上次套用後新出現的筆數。"
    responses: {200: {description: "{project, classification, policy, files: [{source, filename, classification, pages: [{page, label, human, program, todo, stale, needed, new, empty}]}], topics, unconfirmed, job, artifacts}"}}
    """
    return site.overview()


@_api
def get_page(site, request, body):
    """
    summary: 一頁讀到的內容與由它寫出的句子
    description: "records 的欄位同交接格式 2.2，另有 current（人改正後的內容）、status、needed、new、places。送出決定時帶回 fingerprint，並以 seen_at 帶回 decision.at（沒有決定時是 null）。"
    responses: {200: {description: "{source, filename, page, label, classification, records}"}, 404: {description: 沒有這一頁}}
    """
    return site.page(request.path_params["source"], request.path_params["page"])


@_api
def get_picture(site, request, body):
    """
    summary: 一頁的原檔畫面
    description: "state 是 working 時，原檔還在轉換，請過一秒再問。failed 時 message 說明原因，請下載原檔。ready 時 kind 是 image（image 是影像的網址）、grid（rows 是 [[列號, [文字]]]）或 text（lines 與第一行的行號 first）。missed 是原檔有、讀到的內容裡沒有的字。textless 為 true 時原檔沒有文字層，比不出漏讀。"
    responses: {200: {description: "{state, kind, …}"}}
    """
    if request.query_params.get("retry"):
        site.retry(request.path_params["source"])
    return site.picture(request.path_params["source"], request.path_params["page"])


@_api
def get_image(site, request, body):
    """
    summary: 一頁的影像（PNG）
    responses: {200: {description: PNG, content: {image/png: {}}}}
    """
    return Response(site.image(request.path_params["source"], request.path_params["page"]), media_type="image/png")


@_api
def get_asset(site, request, body):
    """
    summary: 紀錄裡的圖片
    description: "只回傳 PNG、JPEG、WebP。其他格式（例如 SVG）不顯示，因為檔案裡可能有程式。"
    responses: {200: {description: 影像}, 415: {description: 不能顯示的格式}}
    """
    try:
        data = storage.get_blob(site.key, f"assets/{request.path_params['sha']}")
    except Exception:
        raise Refused(404, "沒有這張圖。") from None
    media = next((m for sig, m in IMAGE_TYPES.items() if data.startswith(sig)), None)
    if not media:
        raise Refused(415, "這種圖不能在網頁顯示。")
    return Response(data, media_type=media)


@_api
def get_file(site, request, body):
    """
    summary: 下載原檔
    responses: {200: {description: 原檔，一律當成附件下載, content: {application/octet-stream: {}}}}
    """
    src = site._source(site.book(), request.path_params["source"])
    return Response(storage.get_blob(site.key, src["payload"]["blob"]), media_type="application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(src['payload']['filename'], safe='')}"})


@_api
def get_record(site, request, body):
    """
    summary: 一筆紀錄的完整內容
    description: "不帶 from 時給全部。帶 from 時只給表格從這一列起的 200 列。"
    parameters: [{name: from, in: query, schema: {type: integer}}]
    responses: {200: {description: 同 records 的一筆}, 404: {description: 沒有這一筆}}
    """
    book, i, start = site.book(), request.path_params["id"], request.query_params.get("from")
    if i not in book["records"]:
        raise Refused(404, "這一筆已經不在現行的內容裡。請重新載入。")
    if start is not None and not start.isdecimal():
        raise Refused(400, "from 要是整數。")
    return site.row(book, i, (int(start), int(start) + ROWS) if start is not None else None)


@_api
def get_topics(site, request, body):
    """
    summary: 跨頁的內容，每個主題的句子與重點
    responses: {200: {description: "{topics: [紀錄 + members: [{id, text, kept, rejected, at}], points: [紀錄 + at, basis]]}"}}
    """
    return site.topics()


@_api
def get_unconfirmed(site, request, body):
    """
    summary: 要由人確認的舊決定
    description: "處理方法見交接格式 2.3。還有任何一筆時不能發佈。"
    responses: {200: {description: "{items: [決定 + before, by_human, fingerprint, pages, candidates]}"}}
    """
    return {"items": site.unconfirmed()}


@_api
def post_reviews(site, request, body):
    """
    summary: 送出決定與補上的內容
    description: "欄位同交接格式第 4 節。逐筆檢查：合格的寫入，不合格的列在 errors。同一個 review_id 重送時只處理一次，回傳上次的結果並帶 repeated。同一個 review_id 帶不同的內容時回 409。decisions 可以帶 seen_at：讀取時的 decision.at，沒有決定時是 null。之後有人改過時，這一筆會被拒絕（code changed）。"
    requestBody: {required: true, content: {application/json: {schema: {type: object, required: [review_id], properties: {schema_version: {type: string, enum: ["1"]}, review_id: {type: string}, decisions: {type: array, items: {type: object, required: [target_id, fingerprint, action, reason, reviewer], properties: {target_id: {type: string}, fingerprint: {type: string}, action: {type: string, enum: [approve, reject, correct]}, value: {type: object}, reason: {type: string}, reviewer: {type: string}, seen_at: {type: [string, "null"]}}}}, additions: {type: array, items: {type: object, required: [source, type, payload, locator, reason, reviewer], properties: {source: {type: string}, type: {type: string}, payload: {type: object}, locator: {type: object}, reason: {type: string}, reviewer: {type: string}}}}}}}}}
    responses: {200: {description: "{review_id, accepted, decisions, additions: [{index, id}], errors: [{target_id|index, code: changed|cell|refused, message}], warnings: [{message, target_ids}], repeated?}"}, 409: {description: review_id 已經用在另一批內容}}
    """
    return site.submit(body)


@_api
def get_gate(site, request, body):
    """
    summary: 發佈前還差什麼，與全部的版本
    responses: {200: {description: "{policy, waiting, failed, unconfirmed, pages: [{source, page, filename, label, count}], topics, ready, versions: [{artifact, version, published_at, released_at, current}]}"}}
    """
    return site.gate()


@_api
def get_job(site, request, body):
    """
    summary: 最近的背景工作
    description: "state 是 running、done、failed 或 interrupted（伺服器在途中停止）。steps 是已經做完的步驟，left 是還沒做的單位數。"
    responses: {200: {description: "{job: null | {id, kind, state, by, at, ended, steps, left, new, versions, message, detail}}"}}
    """
    return {"job": site.job()}


@_api
def post_job(site, request, body):
    """
    summary: 開始背景工作
    description: "kind 是 apply（套用修改：重跑受影響的部分）或 publish（發佈並加工新的版本）。立刻回傳，用 GET /api/job 查進度。同一個 project 同時只有一個工作。"
    requestBody: {required: true, content: {application/json: {schema: {type: object, required: [kind, by], properties: {kind: {type: string, enum: [apply, publish]}, by: {type: string}}}}}}
    responses: {202: {description: 開始的工作}, 409: {description: 另一個工作還在進行}}
    """
    if body.get("kind") not in ("apply", "publish"):
        raise Refused(400, "kind 是 apply 或 publish。")
    return _json({"job": site.start(body["kind"], _name(body))}, 202)


@_api
def post_release(site, request, body):
    """
    summary: 把一個版本開放給 agent
    description: "agent 只讀得到開放過的版本。退回舊版時，再開放舊的版本。"
    requestBody: {required: true, content: {application/json: {schema: {type: object, required: [artifact, version, by], properties: {artifact: {type: string}, version: {type: string}, by: {type: string}}}}}}
    responses: {200: {description: "{artifact, version}"}}
    """
    name, version = str(body.get("artifact")), str(body.get("version"))
    return {"artifact": name, "version": site.release(name, version, _name(body))}


@_api
def post_compare(site, request, body):
    """
    summary: 同一個查詢對兩個版本
    description: "呼叫的是 MCP server 的同一組函式，result 就是 agent 會拿到的回應。兩個版本都要開放過。rows 是整理過的結果，same 表示另一邊也有同樣的內容。"
    requestBody: {required: true, content: {application/json: {schema: {type: object, required: [artifact, left, right, tool], properties: {artifact: {type: string}, left: {type: string}, right: {type: string}, tool: {type: string, enum: [search, select, describe]}, args: {type: object}}}}}}
    responses: {200: {description: "{left: {version, result, rows: [{text, at, same}]}, right: …}"}}
    """
    return site.compare(str(body.get("artifact")), str(body.get("left")), str(body.get("right")), str(body.get("tool")), body.get("args") or {})


@_api
def get_diff(site, request, body):
    """
    summary: 兩個版本的內容差異，與造成它的決定
    parameters: [{name: artifact, in: query, required: true, schema: {type: string}}, {name: left, in: query, required: true, schema: {type: string}}, {name: right, in: query, required: true, schema: {type: string}}]
    responses: {200: {description: "{same, total, changes: [{part, before, after, because: [{action, added, reason, reviewer, at, what}], review}]}"}}
    """
    q = request.query_params
    return site.diff(q.get("artifact", ""), q.get("left", ""), q.get("right", ""))


@_api
def post_timing(site, request, body):
    """
    summary: 記錄一頁的開啟、離開與通過
    description: "只存在伺服器的本機檔案。seconds 是上一個事件之後，畫面在前景的秒數。"
    requestBody: {required: true, content: {application/json: {schema: {type: object, required: [event, source, page], properties: {event: {type: string, enum: [open, leave, pass]}, source: {type: string}, page: {type: integer}, reviewer: {type: string}, seconds: {type: number}}}}}}
    responses: {200: {description: 已記錄}}
    """
    if body.get("event") not in ("open", "leave", "pass") or not isinstance(body.get("page"), int) or not isinstance(body.get("seconds", 0), (int, float)):
        raise Refused(400, "event 是 open、leave 或 pass，page 是整數。")
    site.timing(body)
    return {"status": "ok"}


@_api
def get_timing(site, request, body):
    """
    summary: 每頁花的時間
    responses: {200: {description: "{pages: [{source, page, reviewer, seconds, opened, passed_at}]}"}}
    """
    return {"pages": site.times()}


def get_static(request: Request) -> Response:
    name, media = STATIC[request.url.path]
    return Response((WEB / name).read_bytes(), media_type=media)


ROUTES = [Route(p, get_static, include_in_schema=False) for p in STATIC] + [Route(p, f, methods=[m]) for m, p, f in (
    ("GET", "/api/project", get_project), ("GET", "/api/pages/{source}/{page:int}", get_page), ("GET", "/api/pages/{source}/{page:int}/original", get_picture),
    ("GET", "/api/pages/{source}/{page:int}/image", get_image), ("GET", "/api/assets/{sha}", get_asset), ("GET", "/api/files/{source}", get_file),
    ("GET", "/api/records/{id:path}", get_record), ("GET", "/api/topics", get_topics), ("GET", "/api/unconfirmed", get_unconfirmed),
    ("POST", "/api/reviews", post_reviews), ("GET", "/api/gate", get_gate), ("GET", "/api/job", get_job), ("POST", "/api/jobs", post_job),
    ("POST", "/api/releases", post_release), ("POST", "/api/compare", post_compare), ("GET", "/api/diff", get_diff),
    ("POST", "/api/timing", post_timing), ("GET", "/api/timing", get_timing))]


def openapi() -> dict:
    """由每個端點的說明產生。OpenAPI 3.1。"""
    doc = SchemaGenerator({"openapi": "3.1.0", "info": {"title": "知識管理平台的校驗 API", "version": "1"}, "paths": {},
                           "components": {"securitySchemes": {"token": {"type": "http", "scheme": "bearer"}}}, "security": [{"token": []}, {}]}).get_schema(ROUTES)
    for path, ops in doc["paths"].items():
        for op in ops.values():
            named = [{"name": n, "in": "path", "required": True, "schema": {"type": "integer" if n == "page" else "string"}} for n in re.findall(r"{(\w+)}", path)]
            op["parameters"] = named + op.get("parameters", [])
            op["responses"] = {str(k): v for k, v in op["responses"].items()}
    return doc


HEADERS = {"content-security-policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
           "x-content-type-options": "nosniff", "referrer-policy": "no-referrer", "cross-origin-resource-policy": "same-origin", "cross-origin-opener-policy": "same-origin",
           "x-frame-options": "DENY", "cache-control": "no-store"}
COOKIE = "kmp_review"


class Guard:
    """每個請求先過這裡：Host、Origin、權杖。回應一律加上安全的標頭。

    Host 要是這台電腦的位址，擋下把別的網域指到本機的網頁（DNS rebinding）。會改變資料的請求，Origin 要和 Host 相同。
    瀏覽器送 POST 時一定帶 Origin，所以沒有 Origin 的是程式，不是網頁。"""

    def __init__(self, inner, *, token: str | None, local: bool, names: tuple[str, ...]):
        self.inner, self.token, self.local, self.names = inner, token, local, {n.lower() for n in names}
        self.session = secrets.token_hex(32)  # cookie 不放權杖本身。伺服器重啟後要重新登入

    def _host(self, host: str) -> bool:
        try:
            name = (urlsplit(f"//{host}").hostname or "").lower()
        except ValueError:
            return False
        if name in self.names or name == "localhost":
            return True
        try:
            ip = ipaddress.ip_address(name)
        except ValueError:
            return False
        return ip.is_loopback if self.local else True

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.inner(scope, receive, send)
        request = Request(scope)

        async def safe(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), *((k.encode(), v.encode()) for k, v in HEADERS.items())]
            await send(message)
        no = lambda status, text: _json({"error": {"message": text}}, status)(scope, receive, safe)
        host, origin = request.headers.get("host", ""), request.headers.get("origin")
        if not self._host(host):
            return await no(421, "不接受這個主機名稱。請用啟動時印出的網址。")
        if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none") and scope["path"] != "/":
            return await no(403, "不接受其他網頁送來的請求。")
        if origin is not None and (urlsplit(origin).netloc.lower() != host.lower() or urlsplit(origin).scheme not in ("http", "https")):
            return await no(403, "不接受其他網頁送來的請求。")
        if self.token and scope["path"] not in STATIC:
            given = request.headers.get("authorization", "")
            bearer = given.startswith("Bearer ") and hmac.compare_digest(given[7:].encode(), self.token.encode())
            if scope["path"] == "/api/session" and request.method == "POST":
                if not bearer:
                    return await no(401, "權杖不正確。")
                done = _json({"status": "ok"})
                done.set_cookie(COOKIE, self.session, httponly=True, samesite="strict", path="/", secure=request.headers.get("x-forwarded-proto") == "https")
                return await done(scope, receive, safe)
            if not bearer and not hmac.compare_digest(request.cookies.get(COOKIE, "").encode(), self.session.encode()):
                return await no(401, "需要權杖。請用啟動時印出的完整網址打開。")
        await self.inner(scope, receive, safe)


def app(project: str, artifacts: dict[str, list[dict]], state: Path, *, token: str | None = None, local: bool = True, names: tuple[str, ...] = ()):
    """ASGI 應用程式。local 是 False（別台電腦連得到）時一定要有權杖。"""
    if not local and not token:
        raise ValueError("給其他電腦使用時，一定要有權杖。")
    if token is not None and len(token) < 16:
        raise ValueError("權杖至少 16 個字元。")
    inner = Starlette(routes=[*ROUTES, Route("/api/openapi.json", lambda _: _json(openapi()), include_in_schema=False)])
    inner.state.site = Site(project, artifacts, state)
    return Guard(inner, token=token, local=local, names=names)


def serve(project: str, artifacts: dict[str, list[dict]], state: Path, *, host: str = "127.0.0.1", port: int = 8788, names: tuple[str, ...] = (), show=functools.partial(print, flush=True)) -> None:
    """啟動伺服器，直到 Ctrl-C。不是本機位址時自動產生權杖，或用環境變數 KMP_REVIEW_TOKEN。"""
    import uvicorn
    local = host == "localhost" or _loopback(host)
    token = os.environ.get("KMP_REVIEW_TOKEN") or (None if local else secrets.token_urlsafe(32))
    web = app(project, artifacts, state, token=token, local=local, names=names)
    site = web.inner.state.site
    site._pool.submit(lambda: None)  # 先建立執行緒，再把每個檔排進去
    threading.Thread(target=site.warm, daemon=True).start()
    where = names[0] if names else "127.0.0.1" if host == "0.0.0.0" else host
    show(f"校驗網頁：http://{f'[{where}]' if ':' in where else where}:{port}/" + (f"#token={token}" if token else ""))
    if not local:
        show("其他電腦可以連線。網址裡的權杖等於密碼，只交給校驗的人。這裡沒有加密，請只在可信的內部網路使用，或放在 HTTPS 的 proxy 後面。")
        if where == "127.0.0.1":
            show("在其他電腦打開時，把網址的 127.0.0.1 換成這台電腦的位址。要用主機名稱連線時，用 --name 寫出那個名稱。")
    show("結束：按 Ctrl-C")
    uvicorn.run(web, host=host, port=port, log_level="warning", access_log=False, server_header=False)  # 不寫存取紀錄：權杖與檔名不進紀錄檔


def _loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
