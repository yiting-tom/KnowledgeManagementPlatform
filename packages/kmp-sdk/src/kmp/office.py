"""在加固設定下呼叫 LibreOffice（design 4.8、10.3，研究 2.23）。給 Extract 的 plugin 共用。只用標準函式庫。

規則：
- 每次轉檔用一個新的暫時目錄（前綴 kmp-office-），內含 profile、輸入檔與輸出。用完刪除。不碰使用者的 profile。
- profile 在啟動前寫入加固設定（HARDENING）。一律 headless。
- 程序在自己的程序群組（start_new_session）。逾時時與結束後都以 killpg 終止整個群組：soffice 是啟動腳本，實際工作的是 soffice.bin。
- 找不到 soffice 時拒收 converter_missing。環境變數 KMP_NO_TOOLS=1 讓程式當作找不到（模擬伺服器沒有工具）。
- 版本低於 24.8.4（CVE-2024-12425、CVE-2024-12426 修正的版本）時留 warning office_outdated。
- 輸入不可信：legacy 在轉檔前檢查大小與加密。訊息只帶代碼與建議的作法，不帶 LibreOffice 的輸出。

實測（tests/test_office.py，LibreOffice 26.2）：
- 加固後開檔不執行 macro（對照組：macro 安全等級 0 時會執行）。--convert-to 不論設定都沒有執行 macro。
- 加固後不讀簡報中連到本機檔案的圖片（對照組：不加固時會讀）。HTTP 的連結兩種設定都沒有連線。
- xls 載入時重算全部的 formula（沒有設定可以關掉）。core.extract.sheet 另外處理（design 4.8）。
"""
import os
import re
import shutil
import signal
import subprocess
import tempfile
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
_versions: dict[str, tuple | None] = {}  # soffice 的路徑 -> 版本。每個程序只查一次


def find() -> str | None:
    if os.environ.get("KMP_NO_TOOLS"):
        return None
    return shutil.which("soffice") or shutil.which("libreoffice")


def write_profile(root: Path) -> Path:
    """在 root 下建立 profile 目錄，寫入加固設定。回傳 profile 目錄。"""
    profile = Path(root) / "profile"
    (profile / "user").mkdir(parents=True)
    items = "".join(f'<item oor:path="{path}"><prop oor:name="{name}" oor:op="fuse"><value>{value}</value></prop></item>'
                    for (path, name), (_, value) in HARDENING.items())
    (profile / "user" / "registrymodifications.xcu").write_text(
        '<?xml version="1.0" encoding="UTF-8"?><oor:items xmlns:oor="http://openoffice.org/2001/registry" '
        f'xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">{items}</oor:items>',
        encoding="utf-8")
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


def _check_version(soffice: str, profile: Path, note) -> None:
    if soffice not in _versions:
        try:
            _, out = _run([soffice, f"-env:UserInstallation={profile.as_uri()}", "--headless", "--version"], 60)
            m = re.search(rb"(\d+)\.(\d+)\.(\d+)", out)
            _versions[soffice] = tuple(map(int, m.groups())) if m else None
        except subprocess.TimeoutExpired:
            _versions[soffice] = None
    found = _versions[soffice]
    if note and (found is None or found < MIN_VERSION):
        shown = ".".join(map(str, found)) if found else "無法判斷"
        note("warning", "office_outdated", f"LibreOffice 的版本 {shown} 低於 24.8.4（修正 CVE-2024-12425、CVE-2024-12426 的版本）。請更新 LibreOffice")


def convert(data: bytes, ext: str, to: str, *, timeout: float = 300, note=None) -> bytes:
    """把 data（副檔名 ext）轉成 to（LibreOffice 的 --convert-to 參數，例 xlsx、png、pdf:impress_pdf_Export:{...}）。回傳轉出的位元組。

    note(level, code, detail) 記下 office_outdated。轉檔失敗拒收 conversion_failed，逾時拒收 conversion_timeout。
    """
    if not (soffice := find()):
        safety.reject("converter_missing", "這個環境沒有 LibreOffice（soffice），無法轉檔。請安裝 LibreOffice，或另存成新格式（pptx、xlsx、png）後重新上傳。")
    tmp = Path(tempfile.mkdtemp(prefix=PREFIX))
    try:
        profile = write_profile(tmp)
        _check_version(soffice, profile, note)
        src, outdir = tmp / f"in.{ext}", tmp / "out"
        src.write_bytes(data)
        try:
            code, _ = _run([soffice, f"-env:UserInstallation={profile.as_uri()}", "--headless", "--norestore", "--nologo", "--nolockcheck",
                            "--convert-to", to, "--outdir", str(outdir), str(src)], timeout)
        except subprocess.TimeoutExpired:
            safety.reject("conversion_timeout", f"LibreOffice 轉檔超過 {timeout:g} 秒，已終止。請以 Office 另存成新格式後重新上傳，或把 timeout 調高。")
        result = outdir / f"in.{to.split(':')[0]}"
        if code != 0 or not result.is_file() or not result.stat().st_size:
            safety.reject("conversion_failed", f"LibreOffice 無法把 {ext} 轉成 {to.split(':')[0]}。請確認檔案完整，或以 Office 另存成新格式後重新上傳。")
        return result.read_bytes()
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
