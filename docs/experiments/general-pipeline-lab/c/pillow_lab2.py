"""More Pillow checks: 48-bit PNG, I mode TIFF, orientation in PNG eXIf, ICC-aware CMYK."""
import io, struct, zlib, sys, os
from PIL import Image, ImageOps, ImageCms

out = sys.argv[1]


def png_chunk(t, d):
    return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)


# 48-bit RGB PNG (16 bits per channel), 2x1: pixel0 = (65535, 0, 0), pixel1 = (32768, 32768, 32768)
w, h = 2, 1
raw = b"\x00" + struct.pack(">HHHHHH", 65535, 0, 0, 32768, 32768, 32768)
png = b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 16, 2, 0, 0, 0)) + png_chunk(b"IDAT", zlib.compress(raw)) + png_chunk(b"IEND", b"")
im = Image.open(io.BytesIO(png))
print("[a] 48-bit png mode", im.mode, "px", im.getpixel((0, 0)), im.getpixel((1, 0)))

# 16-bit RGBA (64-bit) PNG
raw = b"\x00" + struct.pack(">HHHH", 0, 0, 0, 0)
png = b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 16, 6, 0, 0, 0)) + png_chunk(b"IDAT", zlib.compress(raw)) + png_chunk(b"IEND", b"")
im = Image.open(io.BytesIO(png)); print("[b] 64-bit png mode", im.mode, im.getpixel((0, 0)))

# 32-bit float / int TIFF
fi = Image.new("F", (2, 1)); fi.putpixel((0, 0), 0.5); fi.putpixel((1, 0), 1000.0)
b = io.BytesIO(); fi.save(b, "TIFF"); t = Image.open(io.BytesIO(b.getvalue()))
print("[c] float tiff mode", t.mode, "convert L", [t.convert("L").getpixel((i, 0)) for i in range(2)])

# I;16 correct scaling recipe
g = Image.new("I;16", (3, 1)); [g.putpixel((i, 0), v) for i, v in enumerate((0, 1000, 4095))]
lo, hi = g.getextrema()
print("[d] 12-bit data in I;16 extrema", (lo, hi), "fixed /256 ->", [g.point(lambda v: v / 256).convert("L").getpixel((i, 0)) for i in range(3)],
      "autocontrast-like ->", [g.point(lambda v: (v - lo) * 255 / max(hi - lo, 1)).convert("L").getpixel((i, 0)) for i in range(3)])

# PNG with eXIf orientation=6 : does exif_transpose honour it?
base = Image.new("RGB", (40, 20), "white"); base.paste((255, 0, 0), (0, 0, 10, 20))
ex = Image.Exif(); ex[0x0112] = 6
b = io.BytesIO(); base.save(b, "PNG", exif=ex)
p = Image.open(io.BytesIO(b.getvalue())); print("[e] png eXIf orientation", p.getexif().get(0x0112), "transposed size", ImageOps.exif_transpose(p).size)
# TIFF orientation tag 274 in frame 2
f1 = Image.new("RGB", (40, 20), "white"); f2 = f1.copy()
ex2 = Image.Exif(); ex2[0x0112] = 6
f1.save(os.path.join(out, "orient.tif"), save_all=True, append_images=[f2], exif=ex2)
tt = Image.open(os.path.join(out, "orient.tif"))
for i in range(tt.n_frames):
    tt.seek(i); print("[f] tiff frame", i, "orientation", tt.getexif().get(0x0112), "transposed", ImageOps.exif_transpose(tt).size)

# WebP with EXIF + XMP: re-encode to png
b = io.BytesIO(); base.save(b, "WEBP", exif=ex, xmp=b"<x:xmpmeta>GPSLatitude 25</x:xmpmeta>")
wv = Image.open(io.BytesIO(b.getvalue())); print("[g] webp info keys", list(wv.info.keys()))
o = io.BytesIO(); ImageOps.exif_transpose(wv).save(o, "PNG"); ob = o.getvalue()
print("[g] re-encoded png contains XMP/GPS text:", b"GPSLatitude" in ob, b"eXIf" in ob, b"iTXt" in ob)
# JPEG with XMP and COM comment
b = io.BytesIO(); base.save(b, "JPEG", xmp=b"<x:xmpmeta>GPSLatitude 25</x:xmpmeta>", comment=b"owner secret")
j = Image.open(io.BytesIO(b.getvalue())); print("[h] jpeg info keys", list(j.info.keys()))
o = io.BytesIO(); ImageOps.exif_transpose(j).save(o, "PNG"); ob = o.getvalue()
print("[h] re-encoded png contains xmp/comment:", b"GPSLatitude" in ob, b"owner secret" in ob)

# ICC-aware CMYK conversion vs naive (needs a CMYK profile; Pillow cannot create one -> report unavailable)
try:
    ImageCms.createProfile("CMYK")
except Exception as e:
    print("[i] ImageCms cannot create CMYK profile:", type(e).__name__)

# Slice a long screenshot into overlapping tiles
long = Image.new("RGB", (1080, 9000), "white")
tile, overlap = 1920, 200
tops = list(range(0, long.height - overlap, tile - overlap))
print("[j] slices for 1080x9000 at tile=1920 overlap=200:", len(tops), tops[:6])
