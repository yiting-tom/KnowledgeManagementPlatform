"""Synthetic encrypted files: PDF (RC4-40, R2) with/without user password, and a zip with the encrypted flag.
Checks how pypdfium2, zipfile, openpyxl and python-pptx report them."""
import hashlib, io, os, struct, sys, zipfile
out = sys.argv[1]
PAD = bytes.fromhex("28BF4E5E4E758A4164004E56FFFA01082E2E00B6D0683E802F0CA9FE6453697A")


def rc4(key, data):
    S = list(range(256)); j = 0
    for i in range(256):
        j = (j + S[i] + key[i % len(key)]) % 256; S[i], S[j] = S[j], S[i]
    i = j = 0; res = bytearray()
    for c in data:
        i = (i + 1) % 256; j = (j + S[i]) % 256; S[i], S[j] = S[j], S[i]; res.append(c ^ S[(S[i] + S[j]) % 256])
    return bytes(res)


def pad(pw): return (pw.encode() + PAD)[:32]


def make_pdf(user_pw, owner_pw, path):
    fid = b"0123456789abcdef"
    P = -44  # print disallowed etc.
    O = rc4(hashlib.md5(pad(owner_pw)).digest()[:5], pad(user_pw))
    key = hashlib.md5(pad(user_pw) + O + struct.pack("<i", P) + fid).digest()[:5]
    U = rc4(key, PAD)
    content = b"0 0 1 rg 10 10 50 50 re f"
    objkey = hashlib.md5(key + struct.pack("<I", 4)[:3] + b"\x00\x00").digest()[:10]
    enc = rc4(objkey, content)
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] /Contents 4 0 R >>",
            b"<< /Length %d >>\nstream\n" % len(enc) + enc + b"\nendstream",
            b"<< /Filter /Standard /V 1 /R 2 /O <" + O.hex().encode() + b"> /U <" + U.hex().encode() + b"> /P %d >>" % P]
    buf = io.BytesIO(); buf.write(b"%PDF-1.4\n"); offs = []
    for n, o in enumerate(objs, 1):
        offs.append(buf.tell()); buf.write(b"%d 0 obj\n" % n + o + b"\nendobj\n")
    x = buf.tell(); buf.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for o in offs: buf.write(b"%010d 00000 n \n" % o)
    buf.write(b"trailer\n<< /Size %d /Root 1 0 R /Encrypt 5 0 R /ID [<%s> <%s>] >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, fid.hex().encode(), fid.hex().encode(), x))
    open(path, "wb").write(buf.getvalue())


import pypdfium2 as pdfium
print("pypdfium2", pdfium.version.PYPDFIUM_INFO if hasattr(pdfium, "version") else "")
for name, upw, opw in [("owner_only.pdf", "", "owner"), ("user_pw.pdf", "user", "owner")]:
    p = os.path.join(out, name); make_pdf(upw, opw, p)
    for tried in (None, "user", "owner", "wrong"):
        try:
            doc = pdfium.PdfDocument(p, password=tried)
            img = doc[0].render(scale=1).to_pil(); px = img.getpixel((30, 70))
            print(f"  {name:15s} pw={tried!s:6s} OPEN pages={len(doc)} pixel={px}")
        except pdfium.PdfiumError as e:
            print(f"  {name:15s} pw={tried!s:6s} PdfiumError: {e}")
    raw = open(p, "rb").read(); print(f"  {name}: b'/Encrypt' in bytes ->", b"/Encrypt" in raw)

# zip with encrypted flag on one member (traditional PKWARE flag bit 0)
zp = os.path.join(out, "flag_encrypted.xlsx")
with zipfile.ZipFile(zp, "w") as z:
    z.writestr("[Content_Types].xml", "<Types/>"); z.writestr("xl/workbook.xml", "<workbook/>")
b = bytearray(open(zp, "rb").read())
for sig, off in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
    i = 0
    while (i := b.find(sig, i)) != -1:
        b[i + off] |= 1; i += 4
open(zp, "wb").write(bytes(b))
z = zipfile.ZipFile(zp)
print("zip members encrypted flags:", [(i.filename, bool(i.flag_bits & 1)) for i in z.infolist()])
try:
    z.read("xl/workbook.xml")
except Exception as e:
    print("zipfile.read on encrypted member:", type(e).__name__, e)
try:
    import openpyxl; openpyxl.load_workbook(zp)
except Exception as e:
    print("openpyxl on encrypted-flag zip:", type(e).__name__, str(e)[:80])
# CFB magic check (what an encrypted OOXML looks like at byte 0)
print("CFB magic:", bytes.fromhex("D0CF11E0A1B11AE1"))
try:
    import pptx; open(os.path.join(out, "fake_cfb.pptx"), "wb").write(bytes.fromhex("D0CF11E0A1B11AE1") + b"\0" * 504)
    pptx.Presentation(os.path.join(out, "fake_cfb.pptx"))
except Exception as e:
    print("python-pptx on CFB file:", type(e).__name__, str(e)[:80])
try:
    openpyxl.load_workbook(os.path.join(out, "fake_cfb.pptx"))
except Exception as e:
    print("openpyxl on CFB file:", type(e).__name__, str(e)[:80])
