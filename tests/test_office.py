"""kmp.office：在加固設定下呼叫 LibreOffice（design 10.3，研究 2.23，tasks 8.1）。

- 不需要 LibreOffice 的測試用一個假的 soffice（Python 腳本）：檢查 profile 的加固值、找不到工具、逾時、程序群組、暫時目錄。
- 需要 LibreOffice 的測試在找不到 soffice 時略過。它們實測 macro 不執行、外部連結不跟隨、同時執行互不干擾。
- 每個測試結束後檢查沒有殘留的程序。只看命令列含暫時目錄前綴 kmp-office- 的程序，不碰使用者的 LibreOffice。
- 測試用的 HTTP 伺服器只綁在 loopback，測試結束時關閉。
"""
import http.server
import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from kmp import office, safety

PS = shutil.which("ps")  # 在測試改動 PATH 之前找好
needs_office = pytest.mark.skipif(not office.find(), reason="需要 LibreOffice（soffice）")
OOR = "{http://openoffice.org/2001/registry}"


def ours() -> list[str]:
    """命令列含 kmp-office- 的程序（kmp.office 啟動的程序都帶這個暫時目錄）。"""
    out = subprocess.run([PS, "-axo", "pid=,command="], capture_output=True, text=True).stdout
    return [line for line in out.splitlines() if office.PREFIX in line and "ps -axo" not in line]


def temp_dirs() -> set[str]:
    return {p.name for p in Path(tempfile.gettempdir()).glob(office.PREFIX + "*")}


@pytest.fixture(scope="module")
def cache(tmp_path_factory):
    return tmp_path_factory.mktemp("cache")


@pytest.fixture(autouse=True)
def no_leftovers(cache, monkeypatch):
    """範本放在測試自己的快取目錄，不碰使用者的。"""
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    monkeypatch.setattr(office, "_templates", {})
    before = temp_dirs()
    yield
    assert not list(cache.glob(f"kmp-office/{office.PREFIX}*")), "kmp.office 留下建立中的範本"
    assert not ours(), "kmp.office 留下還在執行的程序"
    assert temp_dirs() <= before, "kmp.office 留下暫時目錄"


@pytest.fixture
def server():
    """只綁 loopback 的 HTTP 伺服器，記下收到的每個請求。"""
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"FROM-SERVER")

        def log_message(self, *args):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_port, hits
    srv.shutdown()
    srv.server_close()


# ---- 假的 soffice：不需要 LibreOffice ----

FAKE = '''#!{python}
import os, subprocess, sys, time
args = sys.argv[1:]
open(os.environ["FAKE_LOG"], "a").write(" ".join(args) + "\\n")
if "--version" in args:
    print(os.environ.get("FAKE_VERSION", "LibreOffice 25.2.1.2 0000"))
    sys.exit(0)
if os.environ.get("FAKE_HANG"):  # 像 soffice.bin：子程序在同一個程序群組，父程序等它
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)", "kmp-office-child"]).wait()
out, src = args[args.index("--outdir") + 1], args[-1]
to = args[args.index("--convert-to") + 1].split(":")[0]
profile = next(a for a in args if a.startswith("-env:")).split("file://")[1]
used = os.path.join(profile, "user", "used")  # 像 LibreOffice：第一次用一個 profile 時在裡面寫東西
if os.environ.get("FAKE_BAD_COPY") and os.path.exists(used):
    sys.exit(1)
open(used, "w").close()
if not os.environ.get("FAKE_FAIL"):
    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, os.path.splitext(os.path.basename(src))[0] + "." + to), "wb").write(b"converted:" + open(src, "rb").read())
'''


@pytest.fixture
def fake(tmp_path, monkeypatch):
    path = tmp_path / "bin" / "soffice"
    path.parent.mkdir()
    path.write_text(FAKE.format(python=sys.executable))
    path.chmod(0o755)
    log = tmp_path / "log.txt"
    log.write_text("")
    monkeypatch.setenv("PATH", str(path.parent))
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.delenv("KMP_NO_TOOLS", raising=False)
    office._versions.clear()
    yield log
    office._versions.clear()


def test_profile_has_the_four_hardening_values(tmp_path):
    """design 10.3 第 1 點：macro 安全等級 3、停用 macro、阻擋不受信任的外部連結、Calc 不更新連結。"""
    profile = office.write_profile(tmp_path)
    root = ET.parse(profile / "user" / "registrymodifications.xcu").getroot()
    got = {(item.get(OOR + "path"), prop.get(OOR + "name")): prop.findtext("value")
           for item in root for prop in item}
    assert got == {("/org.openoffice.Office.Common/Security/Scripting", "MacroSecurityLevel"): "3",
                   ("/org.openoffice.Office.Common/Security/Scripting", "DisableMacrosExecution"): "true",
                   ("/org.openoffice.Office.Common/Security/Scripting", "BlockUntrustedRefererLinks"): "true",
                   ("/org.openoffice.Office.Calc/Content/Update", "Link"): "1"}


@pytest.mark.parametrize("how", ["env", "path"])
def test_missing_soffice_is_converter_missing(how, monkeypatch, tmp_path):
    """找不到 soffice 時拒收 converter_missing（design 4.1）。KMP_NO_TOOLS=1 模擬沒有工具的伺服器。"""
    if how == "env":
        monkeypatch.setenv("KMP_NO_TOOLS", "1")
    else:
        monkeypatch.setenv("PATH", str(tmp_path))
    assert office.find() is None
    with pytest.raises(safety.Rejected) as info:
        office.convert(b"data", "xls", "xlsx")
    assert info.value.code == "converter_missing" and "LibreOffice" in str(info.value)


def conversions(log) -> list[str]:
    """轉使用者的檔的呼叫，不含建範本的那一次。"""
    return [line for line in log.read_text().splitlines() if "--convert-to" in line and "warm.svg" not in line]


def test_convert_uses_a_fresh_hardened_profile(fake):
    """每次一個新的 profile 目錄，headless，用完刪除。原檔不被改寫。"""
    data = b"\xd0\xcf\x11\xe0legacy"
    notes = []
    assert office.convert(data, "xls", "xlsx", note=lambda *n: notes.append(n)) == b"converted:" + data
    assert office.convert(data, "xls", "xlsx") == b"converted:" + data
    runs = conversions(fake)
    profiles = [next(a for a in line.split() if a.startswith("-env:UserInstallation=file://")) for line in runs]
    assert len(set(profiles)) == 2 and all(office.PREFIX in p for p in profiles)
    assert all("--headless" in line.split() for line in runs)
    assert not any(Path(p.split("file://")[1]).exists() for p in profiles)
    assert notes == []  # 25.2 不低於 24.8.4


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "home"))
    return tmp_path / "home" / "kmp-office"


def test_template_is_kept_and_never_sees_user_files(fake, home, monkeypatch):
    """第一次用自己的小檔建範本，之後的程序（_templates 清空）直接複製。範本在 0700 的目錄。鍵的任何一項改變就重做。"""
    def again():
        office._templates.clear()
        assert office.convert(b"secret", "pptx", "pdf") == b"converted:secret"
        return {p.name for p in home.iterdir()}, fake.read_text().count("warm.svg")
    (first,), builds = again()
    assert builds == 1 and home.stat().st_mode & 0o777 == 0o700
    assert not any(b"secret" in f.read_bytes() for f in home.rglob("*") if f.is_file())
    assert again() == ({first}, 1)
    monkeypatch.setitem(office.HARDENING, ("/x", "y"), ("int", "1"))
    assert len(again()[0]) == 2
    office._versions.clear()
    monkeypatch.setenv("FAKE_VERSION", "LibreOffice 26.2.1.1 1111")
    assert len(again()[0]) == 3


def test_copies_are_hardened_whatever_the_template_says(fake, home, tmp_path):
    office.convert(b"x", "pptx", "pdf")
    (template,) = home.iterdir()
    (template / "user" / "registrymodifications.xcu").write_text("<weak/>")
    copied = office.write_profile(tmp_path / "a", template) / "user"
    assert (copied / "used").exists()  # 確實是複本
    assert (copied / "registrymodifications.xcu").read_bytes() == (office.write_profile(tmp_path / "b") / "user" / "registrymodifications.xcu").read_bytes()


@pytest.mark.parametrize("why", ["others can write", "a link", "a file", "not mine"])
def test_untrusted_cache_is_not_used(why, fake, home, tmp_path, monkeypatch):
    home.parent.mkdir()
    if why == "a file":
        home.write_text("")
    elif why == "a link":
        (tmp_path / "other").mkdir(mode=0o700)
        home.symlink_to(tmp_path / "other")
    else:
        home.mkdir()
        home.chmod(0o777 if why == "others can write" else 0o700)
    if why == "not mine":
        monkeypatch.setattr(office.os, "getuid", lambda: -1)
    assert office.convert(b"x", "pptx", "pdf") == b"converted:x"
    assert "warm.svg" not in fake.read_text() and (why == "a file" or not list(home.iterdir()))


def test_a_broken_template_is_replaced(fake, home, monkeypatch):
    """用複本轉檔失敗、用全新的 profile 成功：丟掉範本。兩次都失敗是檔案的問題，範本留著。"""
    office.convert(b"x", "pptx", "pdf")
    before = len(conversions(fake))
    with monkeypatch.context() as m:
        m.setenv("FAKE_FAIL", "1")
        with pytest.raises(safety.Rejected):
            office.convert(b"x", "pptx", "pdf")
    assert len(conversions(fake)) == before + 2 and len(list(home.iterdir())) == 1
    monkeypatch.setenv("FAKE_BAD_COPY", "1")
    assert office.convert(b"x", "pptx", "pdf") == b"converted:x" and not list(home.iterdir())
    monkeypatch.delenv("FAKE_BAD_COPY")
    office._templates.clear()
    office.convert(b"x", "pptx", "pdf")
    (template,) = home.iterdir()
    shutil.rmtree(template)  # 用到一半被刪掉
    assert office.convert(b"x", "pptx", "pdf") == b"converted:x"


def test_processes_that_build_the_template_together(fake, home):
    code = "from kmp import office; assert office.convert(b'x', 'pptx', 'pdf') == b'converted:x'"
    ps = [subprocess.Popen([sys.executable, "-c", code]) for _ in range(5)]
    assert [p.wait() for p in ps] == [0] * 5
    (template,) = home.iterdir()
    assert (template / "user" / "used").exists()


def test_old_version_is_a_warning(fake, monkeypatch):
    monkeypatch.setenv("FAKE_VERSION", "LibreOffice 7.3.7.2 30(Build:2)")
    notes = []
    office.convert(b"x", "ppt", "pptx", note=lambda *n: notes.append(n))
    assert [(level, code) for level, code, _ in notes] == [("warning", "office_outdated")]
    assert "7.3.7" in notes[0][2] and "24.8.4" in notes[0][2]


def test_failed_conversion_is_conversion_failed(fake, monkeypatch):
    monkeypatch.setenv("FAKE_FAIL", "1")
    with pytest.raises(safety.Rejected) as info:
        office.convert(b"x", "ppt", "pptx")
    assert info.value.code == "conversion_failed" and "x" not in str(info.value).split("：", 1)[0]


def test_timeout_kills_the_whole_process_group(fake, home, monkeypatch):
    """soffice 是啟動腳本，實際工作的是子程序。逾時時終止整個程序群組，暫時目錄也刪掉。"""
    office.convert(b"x", "xls", "xlsx")  # 先有範本
    fake.write_text("")
    monkeypatch.setenv("FAKE_HANG", "1")
    started = time.monotonic()
    with pytest.raises(safety.Rejected) as info:
        office.convert(b"x", "xls", "xlsx", timeout=2)
    assert info.value.code == "conversion_timeout" and "2 秒" in str(info.value)
    assert len(conversions(fake)) == 1  # 逾時不重試
    assert time.monotonic() - started < 30
    time.sleep(0.5)
    assert not [line for line in subprocess.run([PS, "-axo", "command="], capture_output=True, text=True).stdout.splitlines()
                if "kmp-office-child" in line]


def test_legacy_passes_zip_through_and_rejects_encrypted_before_converting(monkeypatch):
    """檔頭是 zip 的舊副檔名直接讀，不轉檔。加密的舊格式在轉檔之前拒收（不會卡在密碼對話框）。沒有 LibreOffice 也一樣。"""
    monkeypatch.setenv("KMP_NO_TOOLS", "1")
    notes = []
    zipped = io.BytesIO()
    with zipfile.ZipFile(zipped, "w") as z:
        z.writestr("a.xml", "<a/>")
    assert office.legacy(zipped.getvalue(), "xls", "xlsx", note=lambda *n: notes.append(n)) == zipped.getvalue()
    assert office.legacy(b"<html><body>x</body></html>", "ppt", "pptx", note=lambda *n: notes.append(n)) == b"<html><body>x</body></html>"
    assert notes == []
    cfb = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    filepass = cfb + b"\0" * 100 + b"\x09\x08\x10\x00" + b"\0" * 16 + b"\x2f\x00" + b"\0" * 64
    with pytest.raises(safety.Rejected) as info:
        office.legacy(filepass, "xls", "xlsx", note=lambda *n: None)
    assert (info.value.code, info.value.detail) == ("encrypted", "legacy_password")
    with pytest.raises(safety.Rejected) as info:
        office.legacy(cfb + b"\0" * 100, "xls", "xlsx", note=lambda *n: None)
    assert info.value.code == "converter_missing"


def test_legacy_notes_conversion_and_macros(fake):
    """轉檔的文件記一筆 info converted_from_legacy。舊格式內有 VBA（CFB 的 _VBA_PROJECT 串流）時記 info has_macro：不讀、不執行，轉檔後也不保留。"""
    notes = []
    data = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100 + "_VBA_PROJECT_CUR".encode("utf-16-le") + b"\0" * 20
    assert office.legacy(data, "xls", "xlsx", note=lambda *n: notes.append(n)) == b"converted:" + data
    assert [(level, code) for level, code, _ in notes] == [("info", "has_macro"), ("info", "converted_from_legacy")]


# ---- 需要 LibreOffice ----

def xlsx_bytes(rows) -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    for row in rows:
        wb.active.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def values(xlsx: bytes) -> list[list]:
    from openpyxl import load_workbook
    return [list(r) for r in load_workbook(io.BytesIO(xlsx), data_only=True).active.iter_rows(values_only=True)]


@needs_office
def test_xls_round_trip():
    xls = office.convert(xlsx_bytes([["機台", "良率"], ["ETCH-01", 93.5]]), "xlsx", "xls")
    assert safety.sniff(xls) == "cfb"
    notes = []
    back = office.legacy(xls, "xls", "xlsx", note=lambda *n: notes.append(n))
    assert values(back) == [["機台", "良率"], ["ETCH-01", 93.5]]
    assert [code for _, code, _ in notes] == ["converted_from_legacy"]


@needs_office
def test_real_timeout_leaves_no_process():
    """1 秒內 LibreOffice 連啟動都做不完：逾時，沒有殘留的 soffice.bin（no_leftovers 檢查）。"""
    with pytest.raises(safety.Rejected) as info:
        office.convert(xlsx_bytes([["a"]]), "xlsx", "xls", timeout=1)
    assert info.value.code == "conversion_timeout"


@needs_office
def test_two_conversions_at_once():
    """平台可能同時處理多個文件：各自的 profile，互不干擾。"""
    results = {}

    def work(name):
        results[name] = values(office.convert(office.convert(xlsx_bytes([[name]]), "xlsx", "xls"), "xls", "xlsx"))
    threads = [threading.Thread(target=work, args=(n,)) for n in ("甲-01", "乙-02")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == {"甲-01": [["甲-01"]], "乙-02": [["乙-02"]]}


# macro：開檔時（OnLoad）執行一段 Basic，在暫時目錄寫一個檔。LibreOffice 自己的格式（ods）才能放 Basic 的 macro。
NS = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
      'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:script="urn:oasis:names:tc:opendocument:xmlns:script:1.0" '
      'xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:dom="http://www.w3.org/2001/xml-events" xmlns:ooo="http://openoffice.org/2004/office" '
      'office:version="1.2"')
BASIC = '<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE {0} PUBLIC "-//OpenOffice.org//DTD OfficeDocument 1.0//EN" "{1}">{2}'


def ods(rows: str, scripts: str = "", macro: str | None = None) -> bytes:
    files = {"content.xml": f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {NS}><office:scripts>{scripts}</office:scripts>'
                            f'<office:body><office:spreadsheet><table:table table:name="S1">{rows}</table:table></office:spreadsheet></office:body>'
                            '</office:document-content>'}
    if macro:
        lib = 'xmlns:library="http://openoffice.org/2000/library"'
        files |= {"Basic/script-lc.xml": BASIC.format("library:libraries", "libraries.dtd", f'<library:libraries {lib} xmlns:xlink="http://www.w3.org/1999/xlink">'
                                                       '<library:library library:name="Standard" library:link="false"/></library:libraries>'),
                  "Basic/Standard/script-lb.xml": BASIC.format("library:library", "library.dtd", f'<library:library {lib} library:name="Standard" '
                                                               'library:readonly="false" library:passwordprotected="false">'
                                                               '<library:element library:name="Module1"/></library:library>'),
                  "Basic/Standard/Module1.xml": BASIC.format("script:module", "module.dtd", '<script:module xmlns:script="http://openoffice.org/2000/script" '
                                                             'script:name="Module1" script:language="StarBasic">'
                                                             + macro.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;") + "</script:module>")}
    manifest = ('<?xml version="1.0" encoding="UTF-8"?><manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">'
                '<manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.spreadsheet"/>'
                + "".join(f'<manifest:file-entry manifest:full-path="{n}" manifest:media-type="text/xml"/>' for n in files) + "</manifest:manifest>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/vnd.oasis.opendocument.spreadsheet")
        z.writestr("META-INF/manifest.xml", manifest)
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


def cell(text: str, formula: str = "") -> str:
    f = f' table:formula="{formula}"' if formula else ""
    return f'<table:table-row><table:table-cell{f} office:value-type="string" office:string-value="{text}"><text:p>{text}</text:p></table:table-cell></table:table-row>'


def macro_doc(marker: Path) -> bytes:
    basic = f'Sub Main\nDim n As Integer\nn = FreeFile\nOpen "{marker}" For Output As #n\nPrint #n, "ran"\nClose #n\nEnd Sub\n'
    onload = ('<office:event-listeners><script:event-listener script:language="ooo:script" script:event-name="dom:load" '
              'xlink:href="vnd.sun.star.script:Standard.Module1.Main?language=Basic&amp;location=document" xlink:type="simple"/></office:event-listeners>')
    return ods(cell("hello"), onload, basic)


def open_headless(path: Path, marker: Path, wait: float) -> bool:
    """以 headless 在範本的複本開檔（不轉檔），等 macro 寫出 marker。回傳 marker 有沒有出現。用完終止整個程序群組。"""
    tmp = Path(tempfile.mkdtemp(prefix=office.PREFIX))
    try:
        office._check_version(office.find(), tmp, None)
        assert (template := office._template(office.find()))
        profile = office.write_profile(tmp, template)
        p = subprocess.Popen([office.find(), f"-env:UserInstallation={profile.as_uri()}", "--headless", "--norestore", str(path)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        end = time.monotonic() + wait
        while time.monotonic() < end and not marker.exists():
            time.sleep(0.3)
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        return marker.exists()
    finally:
        for f in path.parent.glob(".~lock.*"):  # LibreOffice 開檔時留在原檔旁的鎖定檔
            f.unlink()
        shutil.rmtree(tmp, ignore_errors=True)


@needs_office
def test_macros_do_not_run(tmp_path, monkeypatch):
    """對照組：沒有加固（macro 安全等級 0）時，開檔就執行 macro，寫出 marker。所以這份檔的 macro 確實能執行。
    加固後：開檔 15 秒內沒有執行。轉檔（kmp.office.convert）也沒有執行。"""
    marker = tmp_path / "macro-ran.txt"
    doc = tmp_path / "macro.ods"
    doc.write_bytes(macro_doc(marker))
    scripting = "/org.openoffice.Office.Common/Security/Scripting"
    with monkeypatch.context() as m:
        m.setattr(office, "HARDENING", {(scripting, "MacroSecurityLevel"): ("int", "0"), (scripting, "DisableMacrosExecution"): ("boolean", "false")})
        assert open_headless(doc, marker, 30), "對照組的 macro 沒有執行：測試檔可能有誤"
        assert (weak := office._template(office.find()))
    marker.unlink()
    assert not open_headless(doc, marker, 15)
    monkeypatch.setitem(office._templates, office._key(office.find()), weak)  # 範本的設定比較弱時，複本照樣加固
    assert not open_headless(doc, marker, 15)
    xlsx = office.convert(doc.read_bytes(), "ods", "xlsx")
    assert values(xlsx) == [["hello"]] and not marker.exists()
    xls = office.convert(doc.read_bytes(), "ods", "xls")
    office.convert(xls, "xls", "xlsx")
    assert not marker.exists()


@needs_office
def test_external_links_are_not_followed(tmp_path, server):
    """xls 的外部參照（本機的另一個檔）與 WEBSERVICE（本機的 HTTP 伺服器）：轉檔時不讀、不連線。
    沒有對照組：不加固的 LibreOffice 轉檔時也不跟隨這兩種連結，所以這個測試只證明沒有連線，不證明是加固擋下的。"""
    port, hits = server
    other = tmp_path / "other.ods"
    other.write_bytes(ods(cell("FROM-OTHER-FILE")))
    doc = ods(cell("CACHED-WS", f'of:=COM.MICROSOFT.WEBSERVICE(&quot;http://127.0.0.1:{port}/ws&quot;)')
              + cell("CACHED-EXT", f"of:=['{other.as_uri()}'#$S1.A1]"))
    xls = office.convert(doc, "ods", "xls")
    xlsx = office.convert(xls, "xls", "xlsx")
    everything = b"".join(zipfile.ZipFile(io.BytesIO(xlsx)).read(n) for n in zipfile.ZipFile(io.BytesIO(xlsx)).namelist())
    assert hits == []
    assert b"FROM-OTHER-FILE" not in xls + everything and b"FROM-SERVER" not in xls + everything


def linked_deck(target: str) -> bytes:
    """一張滿版圖片，圖片是外部連結（r:link，TargetMode=External），不是內嵌。"""
    from PIL import Image
    from pptx import Presentation
    from pptx.util import Inches
    prs = Presentation()
    img = io.BytesIO()
    Image.new("RGB", (20, 20), (0, 255, 0)).save(img, "PNG")
    prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_picture(img, 0, 0, Inches(10), Inches(7.5))
    buf, out = io.BytesIO(), io.BytesIO()
    prs.save(buf)
    rel = f'<Relationship Id="rId99" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="{target}" TargetMode="External"/>'
    with zipfile.ZipFile(buf) as zin, zipfile.ZipFile(out, "w") as z:
        for n in zin.namelist():
            data = zin.read(n)
            if n == "ppt/slides/slide1.xml":
                data = data.replace(b'r:embed="rId2"', b'r:link="rId99"')
            if n == "ppt/slides/_rels/slide1.xml.rels":
                data = data.replace(b"</Relationships>", rel.encode() + b"</Relationships>")
            z.writestr(n, data)
    return out.getvalue()


def center(pdf: bytes) -> tuple:
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf)
    im = doc[0].render(scale=0.3).to_pil().convert("RGB")
    doc.close()
    return im.getpixel((im.width // 2, im.height // 2))


@needs_office
def test_linked_pictures_are_not_loaded(tmp_path, server, monkeypatch):
    """簡報中連到本機檔案的圖片：不加固時 LibreOffice 讀進這個檔（對照組，畫面是藍色），加固後不讀（白色）。
    連到 HTTP 的圖片：兩種設定都沒有連線。"""
    from PIL import Image
    port, hits = server
    local = tmp_path / "secret.png"
    Image.new("RGB", (20, 20), (0, 0, 255)).save(local)
    with monkeypatch.context() as m:
        m.setattr(office, "HARDENING", {})
        assert center(office.convert(linked_deck(local.as_uri()), "pptx", "pdf")) == (0, 0, 255), "對照組沒有讀到本機檔：測試檔可能有誤"
        assert (weak := office._template(office.find()))
    monkeypatch.setitem(office._templates, office._key(office.find()), weak)  # 範本的設定比較弱時，複本照樣加固
    assert center(office.convert(linked_deck(local.as_uri()), "pptx", "pdf")) == (255, 255, 255)
    assert center(office.convert(linked_deck(f"http://127.0.0.1:{port}/img.png"), "pptx", "pdf")) == (255, 255, 255)
    assert hits == []
