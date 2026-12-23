"""不可信的輸入在開檔前的檢查，給 Extract 的 plugin 共用（design 4 開頭、4.1、4.2、4.5、10.4，A6、A7、A14）。只用標準函式庫。

不通過時丟出 Rejected。訊息只帶固定的代碼、實際值、上限值與建議的作法，不帶檔案內容，也不帶函式庫的例外文字。
框架把例外的類別名稱記成 check 的代碼、訊息的前 500 字記成 detail（pipeline._execute），所以每個代碼是一個同名的子類別。
"""
import codecs
import functools
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from xml.parsers import expat

KB, MB = 1024, 1024 * 1024
SIGNATURES = [("zip", b"PK\x03\x04"), ("zip", b"PK\x05\x06"), ("pdf", b"%PDF-"), ("png", b"\x89PNG\r\n\x1a\n"), ("jpeg", b"\xff\xd8\xff"),
              ("gif", b"GIF87a"), ("gif", b"GIF89a"), ("cfb", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")]
ENCODINGS = ("utf-8", "utf-16", "cp950", "gbk", "shift_jis", "euc-kr")  # 設定 encodings 可以選的值
ENTITY_MAX = 1024  # SVG 內部 entity 的值的上限（字）


class Rejected(ValueError):
    """拒收整份文件。code 是固定的原因代碼，detail 是加密等情況的細分（例 pdf_password）。"""
    code = "rejected"

    def __init__(self, message: str, detail: str | None = None):
        super().__init__(f"{self.code}：" + (f"{detail}。" if detail else "") + message)
        self.detail = detail


@functools.cache
def kind(code: str) -> type[Rejected]:
    """代碼對應的例外類別，類別名稱就是代碼。"""
    return type(code, (Rejected,), {"code": code})


def reject(code: str, message: str, detail: str | None = None):
    raise kind(code)(message, detail) from None  # 不帶函式庫的例外


def over(code: str, actual: int, limit: int, unit: str, advice: str, on_limit: str = "reject", what: str = "本檔") -> str | None:
    """上限的共用判斷（design 10.4）。沒有超過時回傳 None。

    超過時：on_limit 是 reject（預設，安全上限只能用它）時丟出 Rejected。是 truncate 時回傳截斷的提示，plugin 寫成 warning 並只處理前面的部分。
    """
    if actual <= limit:
        return None
    message = f"{what} {actual:,} {unit}，上限 {limit:,} {unit}。"
    if on_limit == "truncate":
        return message + f"只處理前 {limit:,} {unit}。"
    reject(code, message + advice)


def sniff(data: bytes) -> str | None:
    """依檔頭判斷格式：zip、pdf、png、jpeg、gif、webp、cfb（舊版 Office）。都不是時回傳 None。"""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return next((name for name, sig in SIGNATURES if data.startswith(sig)), None)


def check_size(data: bytes, max_bytes: int = 100 * MB) -> None:
    over("too_large", len(data), max_bytes, "位元組", "請分割檔案，或縮小內嵌的影像後重新上傳。")


def check_zip(data: bytes, *, max_parts: int = 1000, max_part: int = 200 * MB, max_total: int = 500 * MB, max_ratio: int = 100) -> None:
    """開檔前以中央目錄檢查 zip bomb 與加密的成員（A7）。

    中央目錄的大小可能是假的。zipfile 解壓縮時最多讀到宣告的大小，超過就是 CRC 錯誤，所以宣告的大小也是實際讀到的上限。
    """
    try:
        members = zipfile.ZipFile(io.BytesIO(data)).infolist()
    except Exception:  # 不可信的輸入：函式庫的任何例外都當成損壞
        reject("corrupt_file", "zip 的目錄讀不出來。請確認檔案完整，或重新匯出後上傳。")
    bomb = "檔案可能是 zip bomb。請確認檔案的來源。"
    over("zip_limits", len(members), max_parts, "個 part", bomb)
    for m in members:
        if m.flag_bits & 1 or m.compress_type == 99:  # 傳統加密旗標、AES（壓縮方法 99）
            reject("encrypted", "檔案有密碼保護。請移除密碼後重新上傳。", "zip_member")
        over("zip_limits", m.file_size, max_part, "位元組", bomb, what="單一 part 解壓縮後")
        if m.file_size > 100 * KB:
            over("zip_limits", m.file_size // max(m.compress_size, 1), max_ratio, "倍", bomb, what="單一 part 的壓縮比")
    over("zip_limits", sum(m.file_size for m in members), max_total, "位元組", bomb, what="解壓縮後共")


def cfb_encryption(data: bytes) -> str | None:
    """CFB 檔頭（舊版 Office 與加密的 OOXML）的加密種類：ooxml_password、legacy_password。沒有加密時回傳 None。"""
    if not data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return None
    # ponytail: 以位元組比對目錄的串流名稱、BIFF 記錄與 CurrentUserAtom，不解析 CFB 的目錄。內容剛好含這些位元組時會誤判成加密
    # （拒收，不會誤放）。升級：解析 CFB 的目錄、Workbook 與 Current User 串流。
    if "EncryptionInfo".encode("utf-16-le") in data:
        return "ooxml_password"
    if any(data[m.end() + 16:m.end() + 18] == b"\x2f\x00" for m in re.finditer(rb"\x09\x08\x10\x00", data)):  # BOF 之後緊接 FILEPASS
        return "legacy_password"
    # .ppt：CurrentUserAtom（recType 0x0FF6，size 0x14）的 headerToken 是 0xF3D1C4DF 時，文件有加密（MS-PPT 2.3.2）。
    # 加密的文件另有 UserEditAtom 的 encryptSessionPersistIdRef 指向 CryptSession10Container，這裡只看 headerToken。
    if re.search(rb"\xf6\x0f.{4}\x14\x00\x00\x00\xdf\xc4\xd1\xf3", data, re.S):
        return "legacy_password"
    return None


def check_office(data: bytes, *, max_bytes: int = 100 * MB) -> None:
    """OOXML（pptx、xlsx、xlsm）開檔前的檢查：大小、加密、檔頭、zip 的上限。"""
    check_size(data, max_bytes)
    if detail := cfb_encryption(data):
        reject("encrypted", "檔案有密碼保護。請移除密碼後重新上傳。", detail)
    if (found := sniff(data)) != "zip":
        reject("format_mismatch", f"內容不是 Office 的 zip 格式，偵測到的格式：{found or '無法辨識'}。請確認副檔名，或以 Office 另存新格式後重新上傳。")
    check_zip(data)


def parse_xml(data: bytes, *, entities: bool = False) -> ET.Element:
    """以 pyexpat 加 handler 解析不可信的 XML（A6）。回傳 ElementTree 的根元素，tag 與屬性名稱是 {namespace}local。

    - entities=False（OOXML 的 part）：有 DOCTYPE 就拒收 xml_dtd。
    - entities=True（SVG）：只接受內部的 DOCTYPE，與值是純文字（沒有 & 與 <）、不超過 1,024 字的內部 entity。
      Illustrator 的檔可以讀。外部 entity、參數 entity、unparsed entity 都拒收 xml_dtd。
      帶 PUBLIC 識別碼的 DOCTYPE（例 "-//W3C//DTD SVG 1.1//EN"）可以存在，但解析器不讀它指向的 DTD：pyexpat 預設不解析參數
      entity，外部的 DTD 子集不會被載入，也不會連線。只有 SYSTEM 識別碼的 DOCTYPE 仍拒收。
    - 每個 entity 都合規時仍可能引用很多次：展開後的字數超過原檔大小加 1 MB 時拒收 xml_dtd。
    - 結構錯誤拒收 corrupt_file。編碼依 XML 宣告與 BOM（UTF-16 也一樣受檢查）。
    """
    dtd = "XML 含有不允許的 DTD 或 entity 宣告。請以一般的方式重新匯出後上傳。"
    tree, budget = ET.TreeBuilder(), [len(data) + MB]
    p = expat.ParserCreate(namespace_separator="}")

    def no(*_):
        reject("xml_dtd", dtd)

    def doctype(name, system_id, public_id, internal):
        if not entities or (system_id and not public_id):
            no()

    def entity(name, is_parameter, value, base, system_id, public_id, notation):
        if not entities or is_parameter or value is None or notation or len(value) > ENTITY_MAX or "&" in value or "<" in value:
            no()

    def spend(n):
        budget[0] -= n
        if budget[0] < 0:
            reject("xml_dtd", "XML 展開 entity 之後太大。" + dtd)

    qname = lambda t: "{" + t if "}" in t else t

    def start(tag, attrs):
        spend(sum(len(v) for v in attrs.values()))
        tree.start(qname(tag), {qname(k): v for k, v in attrs.items()})

    def text(s):
        spend(len(s))
        tree.data(s)

    p.StartDoctypeDeclHandler, p.EntityDeclHandler = doctype, entity
    p.UnparsedEntityDeclHandler = p.ExternalEntityRefHandler = p.NotationDeclHandler = no
    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, lambda tag: tree.end(qname(tag)), text
    try:
        p.Parse(data, True)
    except expat.ExpatError as exc:
        reject("corrupt_file", f"XML 的結構有錯（第 {exc.lineno} 行）。請確認檔案完整，或重新匯出後上傳。")
    return tree.close()


def scan_xml(stream, start=None, chunk: int = MB) -> None:
    """串流檢查一個 OOXML 的 part（A6）：有 DOCTYPE 就拒收 xml_dtd，結構錯誤拒收 corrupt_file。不建樹，記憶體只用 chunk。

    start(namespace, 名稱, 屬性) 在每個元素開始時呼叫。屬性的鍵是不含 namespace 的名稱。函式庫（openpyxl）開檔之前用它檢查每個 part。
    """
    p = expat.ParserCreate(namespace_separator="}")

    def no(*_):
        reject("xml_dtd", "XML 含有不允許的 DTD 或 entity 宣告。請以一般的方式重新匯出後上傳。")
    p.StartDoctypeDeclHandler = p.EntityDeclHandler = p.UnparsedEntityDeclHandler = p.ExternalEntityRefHandler = p.NotationDeclHandler = no
    if start:
        p.StartElementHandler = lambda tag, attrs: start(*(tag.rpartition("}")[::2]), {k.rpartition("}")[2]: v for k, v in attrs.items()})
    try:
        while data := stream.read(chunk):
            p.Parse(data, False)
        p.Parse(b"", True)
    except expat.ExpatError as exc:
        reject("corrupt_file", f"XML 的結構有錯（第 {exc.lineno} 行）。請確認檔案完整，或重新匯出後上傳。")


def _utf16(data: bytes) -> str | None:
    """沒有 BOM 的 UTF-16：一邊的位元組 NUL 比例大於 30%、另一邊小於 5%（英文的 UTF-16）。"""
    if len(data) < 4:
        return None
    even, odd = data[0::2].count(0) / len(data[0::2]), data[1::2].count(0) / len(data[1::2])
    return "utf-16-le" if odd > 0.3 and even < 0.05 else "utf-16-be" if even > 0.3 and odd < 0.05 else None


def looks_gb(data: bytes) -> bool:
    """Big5 的雙位元組字，第二位元組約四成在 0x40 到 0x7E。GB2312 的常用字兩個位元組都在 0xA1 到 0xFE。
    雙位元組字至少 8 個、且第二位元組幾乎都不在 0x40 到 0x7E 時，判成 GB 系列（或日韓文的編碼）。"""
    i, low, n = 0, 0, 0
    while i < len(data) - 1:
        if data[i] >= 0x81:
            n += 1
            low += 0x40 <= data[i + 1] <= 0x7E
            i += 2
        else:
            i += 1
    return n >= 8 and low / n < 0.08


def decode_text(data: bytes, encodings: tuple[str, ...] = ("utf-8", "cp950")) -> tuple[str, str]:
    """txt、md、csv 的編碼偵測（design 4.2，A14）。回傳（文字, 編碼）。

    順序：其他格式的簽章 → BOM → UTF-16 的 NUL 樣式 → 二進位檢查 → encodings 依序嚴格解碼。
    cp950 遇到像 GB 系列的位元組時跳過。都不成立時拒收 text_encoding_unknown。
    """
    if found := sniff(data):
        reject("format_mismatch", f"內容不是文字，偵測到的格式：{found}。請確認副檔名後重新上傳。")
    for bom, enc in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16")):
        if data.startswith(bom):
            try:
                return data.decode(enc), enc
            except UnicodeDecodeError:
                reject("text_encoding_unknown", f"檔頭標示 {enc}，內容卻不符合。請以 UTF-8 另存後重新上傳。")
    if (guess := _utf16(data)):
        try:
            return data.decode(guess), guess
        except UnicodeDecodeError:
            pass
    if re.search(rb"[\x00-\x08]", data):
        reject("format_mismatch", "內容有二進位的控制字元，不是文字。請確認副檔名後重新上傳。")
    hint = ""
    for enc in encodings:
        if enc == "cp950" and looks_gb(data):
            hint = "內容可能是簡體中文（GBK）或日韓文編碼。"
            continue
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            pass
    reject("text_encoding_unknown", f"試過的編碼：{'、'.join(encodings)}，都不符合。{hint}請以 UTF-8 另存後重新上傳。")
