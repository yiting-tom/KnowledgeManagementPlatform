"""Pillow experiments on synthetic images. Run: .venv/bin/python -I pillow_lab.py <outdir>"""
import io, sys, os, warnings
from PIL import Image, ImageOps, ImageSequence, ExifTags, ImageCms

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
P = lambda n: os.path.join(out, n)
print("Pillow", Image.__version__ if hasattr(Image, "__version__") else "")


def to_png(src_bytes):
    im = Image.open(io.BytesIO(src_bytes))
    im = ImageOps.exif_transpose(im)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue(), im


# 1. EXIF with GPS + orientation 6, re-encode to PNG
im = Image.new("RGB", (40, 20), "white")
im.paste((255, 0, 0), (0, 0, 10, 20))  # red stripe on left
exif = Image.Exif()
exif[0x0112] = 6  # orientation: rotate 90 CW to display
exif[0x010F] = "FakeCam"  # Make
exif[0x0110] = "Model-X"  # Model
exif[0xA431] = "SN123456"  # BodySerialNumber (in IFD Exif normally, test top-level)
gps = exif.get_ifd(0x8825)
gps[1] = "N"; gps[2] = (25.0, 2.0, 3.0); gps[3] = "E"; gps[4] = (121.0, 30.0, 0.0)
buf = io.BytesIO(); im.save(buf, "JPEG", exif=exif); jpg = buf.getvalue()
open(P("exif6_gps.jpg"), "wb").write(jpg)
src = Image.open(io.BytesIO(jpg))
print("[1] src size", src.size, "orientation", src.getexif().get(0x0112), "gps ifd", dict(src.getexif().get_ifd(0x8825)))
png, t = to_png(jpg)
re = Image.open(io.BytesIO(png))
print("[1] png size", re.size, "png info keys", list(re.info.keys()), "getexif len", len(re.getexif()), "b'Exif' in bytes", b"Exif" in png, b"eXIf" in png, b"FakeCam" in png, b"SN123456" in png)
print("[1] red stripe now at top? pixel(10,1)", re.getpixel((10, 1)), "pixel(10,38)", re.getpixel((10, 38)))
# Does PNG save keep exif if passed through im.info? exif_transpose result info:
print("[1] transposed im.info keys", list(t.info.keys()))
# explicit danger: saving with exif=im.info['exif']
if "exif" in t.info:
    b2 = io.BytesIO(); t.save(b2, "PNG", exif=t.info["exif"]); print("[1] PNG saved with exif= kwarg contains eXIf:", b"eXIf" in b2.getvalue())
# PNG source with eXIf chunk and text chunk
b3 = io.BytesIO(); pnginfo = __import__("PIL.PngImagePlugin", fromlist=["PngInfo"]).PngInfo(); pnginfo.add_text("Author", "Someone")
im.save(b3, "PNG", exif=exif, pnginfo=pnginfo); srcpng = b3.getvalue()
print("[1b] src png has eXIf", b"eXIf" in srcpng, "tEXt Author", b"Author" in srcpng)
png2, t2 = to_png(srcpng)
print("[1b] re-encoded: eXIf", b"eXIf" in png2, "Author", b"Author" in png2, "size", Image.open(io.BytesIO(png2)).size, "t2.info", list(t2.info.keys()))

# ICC profile carry-over
srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
b4 = io.BytesIO(); im.save(b4, "JPEG", icc_profile=srgb)
png3, t3 = to_png(b4.getvalue())
print("[1c] icc in source info", "icc_profile" in Image.open(io.BytesIO(b4.getvalue())).info, "re-encoded has iCCP", b"iCCP" in png3)

# 2. Multi-page TIFF
frames = [Image.new("RGB", (30, 30), c) for c in ("red", "green", "blue")]
frames[0].save(P("3page.tif"), save_all=True, append_images=frames[1:], compression="tiff_lzw")
t = Image.open(P("3page.tif"))
print("[2] tiff n_frames", t.n_frames, "is_animated", getattr(t, "is_animated", None))
for i, f in enumerate(ImageSequence.Iterator(t)):
    print("   frame", i, f.mode, f.size, f.convert("RGB").getpixel((0, 0)))
# 3. Animated WebP
w = [Image.new("RGBA", (30, 30), c) for c in ((255, 0, 0, 255), (0, 255, 0, 128), (0, 0, 255, 0))]
w[0].save(P("anim.webp"), save_all=True, append_images=w[1:], duration=100, loop=0, lossless=True)
a = Image.open(P("anim.webp"))
print("[3] webp n_frames", a.n_frames, "is_animated", a.is_animated, "mode", a.mode)
for i in range(a.n_frames):
    a.seek(i); print("   frame", i, a.mode, a.convert("RGBA").getpixel((0, 0)))
# animated GIF too
g = [Image.new("P", (10, 10), i) for i in range(3)]
g[0].save(P("anim.gif"), save_all=True, append_images=g[1:])
gi = Image.open(P("anim.gif")); print("[3b] gif n_frames", gi.n_frames, gi.is_animated)
# PNG APNG
w[0].save(P("anim.png"), save_all=True, append_images=w[1:])
ap = Image.open(P("anim.png")); print("[3c] apng n_frames", getattr(ap, "n_frames", 1), getattr(ap, "is_animated", False))

# 4. CMYK JPEG
c = Image.new("CMYK", (10, 10), (0, 255, 255, 0))  # red in CMYK
c.save(P("cmyk.jpg"))
cj = Image.open(P("cmyk.jpg")); print("[4] cmyk mode", cj.mode, "convert RGB pixel", cj.convert("RGB").getpixel((0, 0)))
try:
    b = io.BytesIO(); cj.save(b, "PNG"); print("[4] direct save CMYK as PNG: ok")
except Exception as e:
    print("[4] direct save CMYK as PNG fails:", type(e).__name__, e)

# 5. 16-bit grayscale PNG and 16-bit TIFF
g16 = Image.new("I;16", (10, 10)); g16.putpixel((0, 0), 65535); g16.putpixel((1, 0), 32768); g16.putpixel((2, 0), 256)
g16.save(P("gray16.png"))
o = Image.open(P("gray16.png")); print("[5] 16-bit png opens as mode", o.mode, "px", [o.getpixel((i, 0)) for i in range(3)])
print("[5] naive convert('L')", [o.convert("L").getpixel((i, 0)) for i in range(3)], " convert('RGB')", o.convert("RGB").getpixel((1, 0)))
import numpy  # noqa: availability check only
print("[5] scaled: ", [o.point(lambda v: v / 256).convert("L").getpixel((i, 0)) for i in range(3)])
# 16-bit RGB tiff
try:
    Image.new("RGB", (4, 4)).save(P("rgb.tif"))
except Exception as e:
    print(e)

# 6. Palette with transparency, LA, RGBA flatten onto white
pal = Image.new("P", (10, 10), 0); pal.putpalette([255, 0, 0, 0, 0, 255] + [0] * 762); pal.info["transparency"] = 0
pal.save(P("pal_trans.png"))
pt = Image.open(P("pal_trans.png")); print("[6] palette mode", pt.mode, "info transparency", pt.info.get("transparency"))
print("[6] palette convert RGB (loses transparency) px", pt.convert("RGB").getpixel((0, 0)))
rgba = pt.convert("RGBA"); bg = Image.new("RGB", rgba.size, "white"); bg.paste(rgba, mask=rgba.getchannel("A"))
print("[6] flattened on white px", bg.getpixel((0, 0)))
# black text on transparent: naive RGB conversion
t_im = Image.new("RGBA", (10, 10), (0, 0, 0, 0)); t_im.putpixel((5, 5), (0, 0, 0, 255))
print("[6b] transparent bg + black text naive RGB px bg", t_im.convert("RGB").getpixel((0, 0)), "text", t_im.convert("RGB").getpixel((5, 5)))
la = Image.new("LA", (4, 4), (0, 0)); print("[6c] LA naive RGB", la.convert("RGB").getpixel((0, 0)))

# 7. Decompression bomb thresholds
print("[7] MAX_IMAGE_PIXELS", Image.MAX_IMAGE_PIXELS)
big = Image.new("1", (20000, 10000))  # 2e8 px > 2x 89M
big.save(P("bomb.png"))
print("[7] bomb file bytes", os.path.getsize(P("bomb.png")))
try:
    Image.open(P("bomb.png"))
    print("[7] opened without error")
except Image.DecompressionBombError as e:
    print("[7] DecompressionBombError at open:", str(e)[:90])
mid = Image.new("1", (10000, 10000)); mid.save(P("mid.png"))
with warnings.catch_warnings(record=True) as wl:
    warnings.simplefilter("always")
    Image.open(P("mid.png"))
    print("[7] 1e8 px warning:", [type(x.message).__name__ for x in wl])
# open() is lazy: header-only check before decode
hi = Image.open(P("mid.png")); print("[7] lazy open size", hi.size, "decoded?", hi._im is not None)

# 8. Truncated image
data = open(P("exif6_gps.jpg"), "rb").read()[:200]
try:
    x = Image.open(io.BytesIO(data)); x.load(); print("[8] truncated loaded")
except Exception as e:
    print("[8] truncated:", type(e).__name__, str(e)[:80])
# 9. Wrong extension
open(P("is_jpeg.png"), "wb").write(open(P("exif6_gps.jpg"), "rb").read())
print("[9] .png that is jpeg -> format", Image.open(P("is_jpeg.png")).format)
# 10. Long scrolling screenshot
long = Image.new("RGB", (1080, 20000), "white"); print("[10] long px", 1080 * 20000, "< MAX", 1080 * 20000 < Image.MAX_IMAGE_PIXELS)
# 11. TIFF with JPEG compression / CMYK tiff / 16-bit RGB tiff via raw
Image.new("CMYK", (8, 8), (0, 0, 255, 0)).save(P("cmyk.tif"))
ct = Image.open(P("cmyk.tif")); print("[11] cmyk tiff", ct.mode, ct.convert("RGB").getpixel((0, 0)))
# 12. formats Pillow can identify, to whitelist
x = Image.open(P("anim.webp")); print("[12] webp format", x.format, "tif format", Image.open(P("3page.tif")).format)
# 13. draft for big JPEG decode at reduced scale
jb = Image.new("RGB", (4000, 3000), "white"); jb.save(P("big.jpg"))
d = Image.open(P("big.jpg")); d.draft("RGB", (1000, 1000)); print("[13] jpeg draft size", d.size)
# 14. TIFF frames: per-frame sizes differ
f1 = Image.new("RGB", (30, 30), "red"); f2 = Image.new("L", (60, 10), 128)
f1.save(P("mixed.tif"), save_all=True, append_images=[f2])
m = Image.open(P("mixed.tif")); m.seek(1); print("[14] mixed frame 1", m.mode, m.size)
