"""在加固設定下呼叫 LibreOffice（design 4.8、10.3，研究 2.23）。給 Extract 的 plugin 共用。只用標準函式庫。

規則：
- 每次轉檔用一個新的暫時目錄（前綴 kmp-office-），內含 profile、輸入檔與輸出。用完刪除。不碰使用者的 profile。
- profile 在啟動前寫入加固設定（HARDENING）。一律 headless。
- LibreOffice 第一次用一個 profile 時要多花約 1.6 秒建立它。所以保留一份範本，每次轉檔複製一份，用完刪除。每次轉檔仍有自己的程序與 profile [D290]。
  範本只轉過程式自己的小檔 WARM，沒有轉過使用者的檔。複製之後重寫整份設定檔，所以加固設定不依賴範本的內容。
  範本放在使用者的快取目錄（$XDG_CACHE_HOME/kmp-office，預設 ~/.cache/kmp-office）。範本不能用時，用全新的 profile。
- 程序在自己的程序群組（start_new_session）。逾時時與結束後都以 killpg 終止整個群組：soffice 是啟動腳本，實際工作的是 soffice.bin。
- 找不到 soffice 時拒收 converter_missing。環境變數 KMP_NO_TOOLS=1 讓程式當作找不到（模擬伺服器沒有工具）。
- 版本低於 24.8.4（CVE-2024-12425、CVE-2024-12426 修正的版本）時留 warning office_outdated。
- 輸入不可信：legacy 在轉檔前檢查大小與加密。訊息只帶代碼與建議的作法，不帶 LibreOffice 的輸出。

實測（tests/test_office.py，LibreOffice 26.2）：
- 加固後開檔不執行 macro（對照組：macro 安全等級 0 時會執行）。--convert-to 不論設定都沒有執行 macro。
- 加固後不讀簡報中連到本機檔案的圖片（對照組：不加固時會讀）。HTTP 的連結兩種設定都沒有連線。
- xls 載入時重算全部的 formula（沒有設定可以關掉）。core.extract.sheet 另外處理（design 4.8）。
"""
import hashlib
import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
from pathlib import Path

from kmp import safety

PREFIX = "kmp-office-"  # 暫時目錄的前綴。測試以它辨認 kmp.office 啟動的程序
MIN_VERSION = (24, 8, 4)
SCRIPTING = "/org.openoffice.Office.Common/Security/Scripting"
HARDENING = {  # (設定的路徑, 名稱): (型別, 值)。值的意義見 LibreOffice 的 officecfg schema（main.xcd）
    (SCRIPTING, "MacroSecurityLevel"): ("int", "3"),               # 最高：只執行受信任位置的 macro（沒有設定任何位置）
    (SCRIPTING, "DisableMacrosExecution"): ("boolean", "true"),    # 停用 Basic、Python 等全部的 macro
    (SCRIPTING, "BlockUntrustedRefererLinks"): ("boolean", "true"),  # 不載入文件中指向外部的連結（含本機檔案的圖片）
    ("/org.openoffice.Office.Calc/Content/Update", "Link"): ("int", "1"),  # Calc 開檔時不更新連結（0 一律、1 從不、2 詢問）
}
# 建範本時轉的小檔。實測 txt、svg、fodt、fods、fodp 做出的範本，對 pptx、ppt、xls、svg、emf 一樣快
WARM = b'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"><rect width="9" height="9"/></svg>'
_versions: dict[str, bytes | None] = {}  # soffice 的路徑 -> --version 的輸出。每個程序只查一次
_templates: dict[str, Path | None] = {}  # 範本的鍵 -> 範本。None：這個程序不再試
_lock = threading.Lock()


def find() -> str | None:
    if os.environ.get("KMP_NO_TOOLS"):
        return None
    return shutil.which("soffice") or shutil.which("libreoffice")


def _harden(profile: Path) -> None:
    items = "".join(f'<item oor:path="{path}"><prop oor:name="{name}" oor:op="fuse"><value>{value}</value></prop></item>'
                    for (path, name), (_, value) in HARDENING.items())
    (profile / "user" / "registrymodifications.xcu").write_text(
        '<?xml version="1.0" encoding="UTF-8"?><oor:items xmlns:oor="http://openoffice.org/2001/registry" '
        f'xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">{items}</oor:items>',
        encoding="utf-8")


def write_profile(root: Path, template: Path | None = None) -> Path:
    """在 root 下建立 profile 目錄，寫入加固設定。有 template 時從它複製，設定檔照樣重寫。回傳 profile 目錄。"""
    profile = Path(root) / "profile"
    if template:
        shutil.copytree(template, profile, symlinks=True, ignore=shutil.ignore_patterns(".lock"))
    (profile / "user").mkdir(parents=True, exist_ok=True)
    _harden(profile)
    return profile


def _run(args: list[str], timeout: float) -> tuple[int, bytes]:
    """在新的程序群組執行。逾時時丟出 TimeoutExpired。不論結果，最後都終止整個群組。"""
    p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        out, _ = p.communicate(timeout=timeout)
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:  # 群組已經沒有程序
            pass
        p.stdout.close()
        p.wait()
    return p.returncode, out


def _check_version(soffice: str, tmp: Path, note) -> None:
    if soffice not in _versions:
        try:
            _versions[soffice] = _run([soffice, f"-env:UserInstallation={(tmp / 'version').as_uri()}", "--headless", "--version"], 60)[1]
        except subprocess.TimeoutExpired:
            _versions[soffice] = None
    m = re.search(rb"(\d+)\.(\d+)\.(\d+)", _versions[soffice] or b"")
    found = tuple(map(int, m.groups())) if m else None
    if note and (found is None or found < MIN_VERSION):
        shown = ".".join(map(str, found)) if found else "無法判斷"
        note("warning", "office_outdated", f"LibreOffice 的版本 {shown} 低於 24.8.4（修正 CVE-2024-12425、CVE-2024-12426 的版本）。請更新 LibreOffice")


def _soffice(soffice: str, profile: Path, src: Path, to: str, outdir: Path, timeout: float) -> bytes | None:
    """轉一個檔。失敗時回傳 None，逾時時丟出 TimeoutExpired。"""
    code, _ = _run([soffice, f"-env:UserInstallation={profile.as_uri()}", "--headless", "--norestore", "--nologo", "--nolockcheck",
                    "--convert-to", to, "--outdir", str(outdir), str(src)], timeout)
    result = outdir / f"{src.stem}.{to.split(':')[0]}"
    return (result.read_bytes() or None) if code == 0 and result.is_file() else None


def _key(soffice: str) -> str:
    """LibreOffice 的路徑、版本、加固設定、暖機的小檔，任何一項改變時就是另一份範本。"""
    return hashlib.sha256(repr((os.path.realpath(soffice), _versions[soffice], sorted(HARDENING.items()), WARM)).encode()).hexdigest()[:32]


def _private(path: Path) -> bool:
    """是真的目錄、屬於自己、別人不能寫入。"""
    st = path.lstat()
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o022


def _template(soffice: str) -> Path | None:
    """這個 LibreOffice 的範本 profile，沒有時建立。不能用時回傳 None，呼叫端用全新的 profile。"""
    # ponytail: 舊版 LibreOffice 的範本不清除，一份約 230 KB。別的執行緒正在建立時不等它
    if not _versions.get(soffice):
        return None
    key, new = _key(soffice), None
    with _lock:
        if key in _templates:
            return _templates[key]
        _templates[key] = None  # 建立中，或下面任何一步失敗：這個程序用全新的 profile
    try:
        cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "kmp-office"
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not _private(cache):
            return None
        path = cache / key
        if not path.exists():
            new = Path(tempfile.mkdtemp(prefix=PREFIX, dir=cache))
            (new / "warm.svg").write_bytes(WARM)
            profile = write_profile(new)
            if not _soffice(soffice, profile, new / "warm.svg", "pdf", new / "out", 60):
                return None
            try:
                profile.rename(path)
            except OSError:  # 別的程序先建好了
                pass
        if _private(path):
            _templates[key] = path
        return _templates[key]
    except (OSError, RuntimeError, subprocess.TimeoutExpired):  # RuntimeError：沒有家目錄
        return None
    finally:
        if new:
            shutil.rmtree(new, ignore_errors=True)


def _discard(template: Path) -> None:
    """丟掉損壞的範本。先改名再刪除，正在複製的程序才不會只複製到一半。"""
    _templates[template.name] = None
    try:
        gone = Path(tempfile.mkdtemp(prefix=PREFIX, dir=template.parent))
        template.rename(gone / "profile")
        shutil.rmtree(gone, ignore_errors=True)
    except OSError:
        pass


def convert(data: bytes, ext: str, to: str, *, timeout: float = 300, note=None) -> bytes:
    """把 data（副檔名 ext）轉成 to（LibreOffice 的 --convert-to 參數，例 xlsx、png、pdf:impress_pdf_Export:{...}）。回傳轉出的位元組。

    note(level, code, detail) 記下 office_outdated。轉檔失敗拒收 conversion_failed，逾時拒收 conversion_timeout。
    用範本的複本轉檔失敗時，用全新的 profile 再試一次。逾時不重試。timeout 不含第一次建立範本的時間。
    """
    if not (soffice := find()):
        safety.reject("converter_missing", "這個環境沒有 LibreOffice（soffice），無法轉檔。請安裝 LibreOffice，或另存成新格式（pptx、xlsx、png）後重新上傳。")
    tmp = Path(tempfile.mkdtemp(prefix=PREFIX))
    try:
        _check_version(soffice, tmp, note)
        src = tmp / f"in.{ext}"
        src.write_bytes(data)
        template, out = _template(soffice), None
        try:
            if template:
                try:
                    out = _soffice(soffice, write_profile(tmp / "copy", template), src, to, tmp / "copy" / "out", timeout)
                except OSError:  # 範本讀不到或複製到一半
                    pass
            if out is None:
                out = _soffice(soffice, write_profile(tmp / "fresh"), src, to, tmp / "fresh" / "out", timeout)
                if template and out is not None:  # 全新的 profile 可以轉：問題在範本，不在檔案
                    _discard(template)
        except subprocess.TimeoutExpired:
            safety.reject("conversion_timeout", f"LibreOffice 轉檔超過 {timeout:g} 秒，已終止。請以 Office 另存成新格式後重新上傳，或把 timeout 調高。")
        if out is None:
            safety.reject("conversion_failed", f"LibreOffice 無法把 {ext} 轉成 {to.split(':')[0]}。請確認檔案完整，或以 Office 另存成新格式後重新上傳。")
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def legacy(data: bytes, ext: str, to: str, *, timeout: float = 300, note) -> bytes:
    """舊格式（ppt、xls）轉成新格式（pptx、xlsx）。design 4.8。

    - 檔頭是 CFB（舊版 Office）：檢查大小與加密，再轉檔，留 info converted_from_legacy。加密的檔在轉檔之前拒收 encrypted。
      有 VBA 時留 info has_macro。
    - 其他內容原樣回傳：zip（被改名的新格式）直接讀，HTML 與文字由呼叫端的 safety.check_office 拒收 format_mismatch。
    """
    if safety.sniff(data) != "cfb":
        return data
    safety.check_size(data)
    if detail := safety.cfb_encryption(data):
        safety.reject("encrypted", "檔案有密碼保護。請移除密碼後重新上傳。", detail)
    if "_VBA_PROJECT".encode("utf-16-le") in data:  # ponytail: 以位元組比對 CFB 目錄的串流名稱，不解析目錄
        note("info", "has_macro", "檔內有 macro（VBA），沒有讀也沒有執行，轉檔後不保留")
    out = convert(data, ext, to, timeout=timeout, note=note)
    note("info", "converted_from_legacy", f"由舊格式 {ext} 以 LibreOffice 轉成 {to.split(':')[0]} 後讀取。轉檔可能改變版面、字型與部分內容")
    return out


def picture(blob: bytes, ext: str, *, timeout: float = 120, note=None) -> bytes:
    """EMF、WMF 轉成 PNG（design 4.6）。先認檔頭：LibreOffice 會把認不得的內容當成文字檔，轉出一張「印著亂碼的圖」。"""
    known = blob[40:44] == b" EMF" if ext == "emf" else blob[:4] in (b"\xd7\xcd\xc6\x9a", b"\x01\x00\x09\x00", b"\x02\x00\x09\x00")
    if not known:
        safety.reject("corrupt_file", f"圖片的內容不是 {ext.upper()}。")
    return convert(blob, ext, "png", timeout=timeout, note=note)
