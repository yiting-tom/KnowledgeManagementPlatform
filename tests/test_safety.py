"""kmp.safety：不可信的輸入在開檔前的檢查（design 4 開頭、4.1、4.5、10.4，A6、A7）。

攻擊樣本全部由測試在記憶體或暫存目錄產生，不放進 repo。大小都很小：要觸發的上限用很小的值，或用壓縮比觸發。
"""
import io
import struct
import zipfile

import pytest

from kmp import safety

SECRET = "SECRETMARKER-Q7"  # 放進每個樣本的內容。拒收訊息不可以帶檔案內容


def rejected(fn, *args, **kw) -> safety.Rejected:
    with pytest.raises(safety.Rejected) as info:
        fn(*args, **kw)
    assert SECRET not in str(info.value)
    assert str(info.value).startswith(f"{info.value.code}：") and type(info.value).__name__ == info.value.code  # 框架以類別名稱記 check 的代碼
    return info.value


def make_zip(members: dict[str, bytes], method=zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", method) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


def patch_headers(data: bytes, fn) -> bytes:
    """改每個 local header（PK\\3\\4）與 central header（PK\\1\\2）。fn(buf, 起點, 旗標的位移, 壓縮方法的位移)。"""
    b = bytearray(data)
    for sig, flag in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        i = 0
        while (i := b.find(sig, i)) != -1:
            fn(b, i, i + flag, i + flag + 2)
            i += 4
    return bytes(b)


def encrypted_flag(data: bytes) -> bytes:
    def set_bit(b, i, flag, method):
        b[flag] |= 1
    return patch_headers(data, set_bit)


def aes_method(data: bytes) -> bytes:
    def set_99(b, i, flag, method):
        b[method:method + 2] = struct.pack("<H", 99)
    return patch_headers(data, set_99)


OK_ZIP = make_zip({"[Content_Types].xml": b"<Types/>", "ppt/slides/slide1.xml": SECRET.encode() * 10})


# ---- 1.1 大小、zip、檔頭 ----

def test_size_limit():
    safety.check_size(b"x" * 10, max_bytes=10)
    e = rejected(safety.check_size, (SECRET * 2).encode(), max_bytes=10)
    assert e.code == "too_large" and "30" in str(e) and "10" in str(e) and "請" in str(e)


def test_normal_zip_passes():
    safety.check_zip(OK_ZIP)
    safety.check_office(OK_ZIP)


def test_zip_bomb_by_ratio():
    """1 MB 的零壓縮成約 1 KB：壓縮比約 1000 倍，超過預設的 100 倍。"""
    bomb = make_zip({"a.xml": b"\0" * 1_000_000, "b.xml": SECRET.encode()})
    assert len(bomb) < 10_000
    e = rejected(safety.check_zip, bomb)
    assert e.code == "zip_limits" and "100" in str(e) and "壓縮比" in str(e)


def test_zip_too_many_parts():
    e = rejected(safety.check_zip, make_zip({f"p{i}.xml": b"" for i in range(1001)}))
    assert e.code == "zip_limits" and "1,001" in str(e) and "1,000" in str(e)


def test_zip_part_and_total_size():
    data = make_zip({"a.bin": bytes(range(256)) * 24, "b.bin": bytes(range(256)) * 24}, zipfile.ZIP_STORED)  # 各 6,144 位元組
    e = rejected(safety.check_zip, data, max_part=5000)
    assert e.code == "zip_limits" and "6,144" in str(e) and "5,000" in str(e)
    e = rejected(safety.check_zip, data, max_total=10_000)
    assert e.code == "zip_limits" and "12,288" in str(e) and "10,000" in str(e)


def test_corrupt_zip():
    e = rejected(safety.check_zip, b"PK\x03\x04" + SECRET.encode() * 20)
    assert e.code == "corrupt_file"


@pytest.mark.parametrize("data, found", [(b"%PDF-1.7\n" + SECRET.encode(), "pdf"), (b"\x89PNG\r\n\x1a\n" + SECRET.encode(), "png"),
                                         (b"\xff\xd8\xff\xe0" + SECRET.encode(), "jpeg"), (b"GIF89a" + SECRET.encode(), "gif"),
                                         (b"RIFF\0\0\0\0WEBP" + SECRET.encode(), "webp"), (SECRET.encode(), "無法辨識")])
def test_office_with_other_content_is_format_mismatch(data, found):
    """副檔名寫 pptx，內容是其他格式：拒收 format_mismatch，訊息寫偵測到的格式。"""
    e = rejected(safety.check_office, data)
    assert e.code == "format_mismatch" and found in str(e)


def test_sniff():
    assert [safety.sniff(d) for d in (OK_ZIP, b"%PDF-1.4", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 8, b"hello")] == ["zip", "pdf", "cfb", None]


@pytest.mark.parametrize("data, found", [(OK_ZIP, "zip"), (b"%PDF-1.4\n" + SECRET.encode(), "pdf"), (b"\x89PNG\r\n\x1a\n" + SECRET.encode(), "png"),
                                         (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + SECRET.encode(), "cfb")])
def test_text_with_binary_signature_is_format_mismatch(data, found):
    """txt、md 的內容是其他格式的簽章：拒收 format_mismatch，不改走別的 plugin（design 4.1）。"""
    e = rejected(safety.decode_text, data)
    assert e.code == "format_mismatch" and found in str(e)


# ---- 1.2 XML ----

SVG = 'xmlns="http://www.w3.org/2000/svg"'
LAUGHS = ('<?xml version="1.0"?>\n<!DOCTYPE svg [\n<!ENTITY a "aaaaaaaaaa">\n'
          + "".join(f'<!ENTITY {n} "{("&" + p + ";") * 10}">\n' for p, n in zip("abcdefg", "bcdefgh"))
          + f"]>\n<svg {SVG}><text>&h;</text></svg>")
QUAD = f'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY x "{"A" * 50000}">]><svg {SVG}><text>{"&x;" * 5000}</text></svg>'
XXE = f'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY ext SYSTEM "file:///etc/hosts">]>\n<svg {SVG}><text>&ext;</text></svg>'
XXE_PARAM = f'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY % p SYSTEM "http://127.0.0.1:9/x.dtd"> %p;]>\n<svg {SVG}><text>hi</text></svg>'
DTD_EXT = ('<?xml version="1.0"?><!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">\n'
           f"<svg {SVG}><text>ok</text></svg>")
UNPARSED = f'<?xml version="1.0"?><!DOCTYPE svg [<!NOTATION n SYSTEM "x"><!ENTITY u SYSTEM "file:///etc/hosts" NDATA n>]><svg {SVG}/>'
NESTED = f'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "x"><!ENTITY b "&a;&a;">]><svg {SVG}><text>&b;</text></svg>'
MARKUP = f'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "<g/>">]><svg {SVG}>&a;</svg>'
LONG = f'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "{"A" * 1025}">]><svg {SVG}>&a;</svg>'
ATTACKS = {"laughs": LAUGHS, "quadratic": QUAD, "xxe": XXE, "xxe_param": XXE_PARAM, "dtd_ext": DTD_EXT, "unparsed": UNPARSED,
           "nested": NESTED, "markup": MARKUP, "long": LONG}
ILLUSTRATOR = ('<?xml version="1.0" encoding="utf-8"?>\n<!-- Generator: synthetic, Illustrator style -->\n<!DOCTYPE svg [\n'
               '\t<!ENTITY ns_svg "http://www.w3.org/2000/svg">\n\t<!ENTITY ns_xlink "http://www.w3.org/1999/xlink">\n]>\n'
               '<svg version="1.1" xmlns="&ns_svg;" xmlns:xlink="&ns_xlink;" width="10" height="10"><text x="1" y="5">良率 93.5%</text></svg>')


def utf16(xml: str) -> bytes:
    return xml.replace('<?xml version="1.0"?>', '<?xml version="1.0" encoding="UTF-16"?>').encode("utf-16")


@pytest.mark.parametrize("name", list(ATTACKS))
@pytest.mark.parametrize("entities", [False, True])
def test_xml_attacks_are_rejected(name, entities):
    """研究 c/xml_lab.py 的 5 個 DTD 樣本與另外 4 個：OOXML（entities=False）與 SVG（entities=True）都拒收 xml_dtd。
    例外：SVG 允許帶 PUBLIC 識別碼的 DOCTYPE（Illustrator 會寫），但不讀它指向的 DTD（第 8 階段的決定 1）。"""
    if (name, entities) == ("dtd_ext", True):
        assert safety.parse_xml(ATTACKS[name].encode(), entities=True)[0].text == "ok"
        return
    assert rejected(safety.parse_xml, ATTACKS[name].encode(), entities=entities).code == "xml_dtd"


def test_svg_public_doctype_is_never_fetched(tmp_path):
    """SVG 的 DOCTYPE 帶 PUBLIC 識別碼時可以解析。系統識別碼指向本機的 HTTP 伺服器或本機的 DTD 檔，解析器都不讀：
    伺服器沒有收到請求，DTD 檔定義的 entity 沒有被展開。只有 SYSTEM 識別碼的 DOCTYPE 仍拒收 xml_dtd。"""
    import http.server
    import threading
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'<!ENTITY leak "FROM-SERVER">')

        def log_message(self, *args):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    dtd = tmp_path / "local.dtd"
    dtd.write_text('<!ENTITY leak "FROM-FILE">')
    try:
        for system in (f"http://127.0.0.1:{srv.server_port}/svg11.dtd", dtd.as_uri(), str(dtd)):
            data = (f'<?xml version="1.0"?><!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "{system}">'
                    f'<svg {SVG}><text>a&leak;b</text></svg>').encode()
            for raw in (data, utf16(data.decode())):
                assert safety.parse_xml(raw, entities=True)[0].text == "ab"
        assert hits == []
    finally:
        srv.shutdown()
        srv.server_close()
    system_only = f'<?xml version="1.0"?><!DOCTYPE svg SYSTEM "{dtd.as_uri()}"><svg {SVG}/>'.encode()
    assert rejected(safety.parse_xml, system_only, entities=True).code == "xml_dtd"


@pytest.mark.parametrize("name", ["laughs", "xxe"])
def test_xml_attacks_in_utf16_are_rejected(name):
    """位元組掃描看不到 UTF-16 的 <!DOCTYPE。pyexpat 的 handler 照樣擋下。"""
    data = utf16(ATTACKS[name])
    assert b"<!DOCTYPE" not in data
    assert rejected(safety.parse_xml, data, entities=True).code == "xml_dtd"


def test_xml_expansion_is_capped():
    """每個 entity 都合規（短、純文字），引用很多次仍會放大：展開後的字數有上限。"""
    data = f'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "{"A" * 1000}">]><svg {SVG}><text>{"&a;" * 2000}</text></svg>'.encode()
    assert len(data) < 10_000
    assert rejected(safety.parse_xml, data, entities=True).code == "xml_dtd"


def test_illustrator_style_svg_parses():
    root = safety.parse_xml(ILLUSTRATOR.encode(), entities=True)
    assert root.tag == "{http://www.w3.org/2000/svg}svg" and root[0].text == "良率 93.5%" and root.get("width") == "10"


def test_ooxml_with_doctype_is_rejected():
    """OOXML 的 part 不會有 DOCTYPE：有就拒收，連 Illustrator 式的內部 entity 也一樣。"""
    plain = b'<?xml version="1.0"?><p:sld xmlns:p="urn:p"><p:t a="1">x</p:t></p:sld>'
    root = safety.parse_xml(plain)
    assert root.tag == "{urn:p}sld" and root[0].get("a") == "1"
    assert rejected(safety.parse_xml, b'<?xml version="1.0"?><!DOCTYPE sld><sld/>').code == "xml_dtd"
    assert rejected(safety.parse_xml, ILLUSTRATOR.encode()).code == "xml_dtd"


def test_xinclude_is_not_followed():
    """XInclude 不是 DTD：可以解析，但不會讀檔。元素留著，由 SVG 的清除規則移除（design 4.5，第 8 階段）。"""
    data = f'<svg {SVG} xmlns:xi="http://www.w3.org/2001/XInclude"><xi:include href="file:///etc/hosts" parse="text"/></svg>'.encode()
    root = safety.parse_xml(data, entities=True)
    assert root[0].tag == "{http://www.w3.org/2001/XInclude}include" and "".join(root.itertext()) == ""


def test_broken_xml_is_corrupt_file():
    assert rejected(safety.parse_xml, f"<svg><text>{SECRET}</svg>".encode()).code == "corrupt_file"
    assert rejected(safety.parse_xml, f"<svg>&undefined;{SECRET}</svg>".encode()).code == "corrupt_file"


# ---- 1.3 加密 ----

CFB = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def biff(after_bof: int) -> bytes:
    """最小的 BIFF8：CFB 檔頭、補到 512 位元組、BOF 記錄（0x0809，16 位元組），之後接一筆記錄。"""
    bof = struct.pack("<HH", 0x0809, 16) + struct.pack("<HH", 0x0600, 0x0005) + b"\0" * 12
    return (CFB + b"\0" * 504) + bof + struct.pack("<HH", after_bof, 6) + b"\0" * 6 + SECRET.encode()


def current_user(token: int) -> bytes:
    """.ppt 的 Current User 串流：CurrentUserAtom（recType 0x0FF6），size 是 0x14，之後是 headerToken。
    headerToken 0xF3D1C4DF 表示加密，0xE391C05F 表示沒有加密（MS-PPT 2.3.2）。"""
    atom = struct.pack("<II", 0x14, token) + b"\0" * 16
    return CFB + b"\0" * 504 + struct.pack("<HHI", 0, 0x0FF6, len(atom)) + atom + SECRET.encode()


@pytest.mark.parametrize("data, detail", [
    (current_user(0xF3D1C4DF), "legacy_password"),  # 加密的 .ppt
    (CFB + b"\0" * 504 + "EncryptionInfo".encode("utf-16-le") + b"\0" * 10 + "EncryptedPackage".encode("utf-16-le") + SECRET.encode(), "ooxml_password"),
    (biff(0x002F), "legacy_password"),  # FILEPASS
    (encrypted_flag(OK_ZIP), "zip_member"),
    (aes_method(OK_ZIP), "zip_member"),
])
def test_encrypted_files_are_rejected(data, detail):
    e = rejected(safety.check_office, data)
    assert e.code == "encrypted" and e.detail == detail and detail in str(e)


def test_unencrypted_cfb():
    """沒有加密的舊格式不是 encrypted。check_office 只收 zip，所以是 format_mismatch（plugin 先以 kmp.office.legacy 轉檔）。"""
    assert safety.cfb_encryption(biff(0x00E1)) is None
    assert safety.cfb_encryption(current_user(0xE391C05F)) is None
    e = rejected(safety.check_office, biff(0x00E1))
    assert e.code == "format_mismatch" and "cfb" in str(e)


# ---- 1.5 上限 ----

def test_limit_rejects_by_default():
    assert safety.over("too_many_pages", 500, 500, "頁", "請分割檔案，或把 `max_pages` 調高。") is None
    e = rejected(safety.over, "too_many_pages", 742, 500, "頁", "請分割檔案，或把 `max_pages` 調高。")
    assert e.code == "too_many_pages" and str(e) == "too_many_pages：本檔 742 頁，上限 500 頁。請分割檔案，或把 `max_pages` 調高。"


def test_limit_truncate_returns_a_note():
    note = safety.over("too_many_pages", 742, 500, "頁", "請分割檔案。", on_limit="truncate")
    assert note == "本檔 742 頁，上限 500 頁。只處理前 500 頁。"
    assert safety.over("too_many_pages", 3, 500, "頁", "", on_limit="truncate") is None
