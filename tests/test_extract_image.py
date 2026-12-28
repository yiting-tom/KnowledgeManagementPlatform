"""點陣影像的 Extract：core.extract.image（design 4.4、6）。以假的 ctx 執行，不呼叫 model，不連線。

測試影像都由這裡的程式以 Pillow 產生，做法照研究 general-pipeline-lab/c/pillow_lab.py 與 pillow_lab2.py。
"""
import io
import re
import json
import struct
import zlib

import pytest
from PIL import Image, ImageCms, ImageDraw, ImageFile, PngImagePlugin

from kmp import safety
from kmp.types import SCHEMAS
from jsonschema import Draft202012Validator

from .conformance.extract import violations
from .test_plugins import PLUGINS, kind, make_ctx, plugin, records

loc = lambda r: r["lineage"]["locators"][0]
codes = lambda result: {c.code for c in result.checks}
GPS = "GPSLatitude 25.0342"


def save(im, fmt, **kw) -> bytes:
    buf = io.BytesIO()
    im.save(buf, fmt, **kw)
    return buf.getvalue()


def extract(data: bytes, name="a.png", **cfg):
    """回傳（result, records, blobs）。"""
    manifest, module, defaults = plugin("extract_image")
    blobs = {"src": data}
    src = {"id": "src", "type": "core/source@1", "version": {"rev": 1}, "payload": {"filename": name}}
    result = module.run(make_ctx(blobs), [src], [], defaults | cfg)
    return result, records(result, manifest, [src]), blobs


def of(recs, what):
    return [r for r in recs if kind(r) == what]


def image(recs, blobs, what="picture", i=0) -> Image.Image:
    return Image.open(io.BytesIO(blobs[of(recs, what)[i]["payload"]["asset"]]))


def chunks(png: bytes) -> list[bytes]:
    """PNG 的 chunk 種類，依序。"""
    out, i = [], 8
    while i < len(png):
        n = struct.unpack(">I", png[i:i + 4])[0]
        out.append(png[i + 4:i + 8])
        i += 12 + n
    return out


def rejected(data, name="a.png", **cfg) -> safety.Rejected:
    with pytest.raises(safety.Rejected) as info:
        extract(data, name, **cfg)
    return info.value


def striped() -> Image.Image:
    """40×20，左邊 10 px 紅色：套用 EXIF 方向 6 之後變成 20×40，紅色在上面。"""
    im = Image.new("RGB", (40, 20), "white")
    im.paste((255, 0, 0), (0, 0, 10, 20))
    return im


def text_on_transparent(color) -> bytes:
    im = Image.new("RGBA", (120, 40), (0, 0, 0, 0))
    ImageDraw.Draw(im).rectangle((10, 10, 110, 30), fill=color + (255,))
    return save(im, "PNG")


# ---- 4.1 manifest ----

def test_manifest_declares_formats_and_config():
    manifest, _, defaults = plugin("extract_image")
    assert manifest["formats"] == ["png", "jpg", "jpeg", "webp", "tif", "tiff", "svg"]  # svg：第 8 階段
    assert manifest["models"] == [] and manifest["deterministic"] and manifest["unit_of_work"] == "document"
    assert set(manifest["output_types"]) == {"core/node.container@0", "core/node.page_image@0", "core/node.picture@0", "core/node.text@0"}
    props = manifest["config_schema"]["properties"]
    assert set(props) == set(defaults) == {"max_pixels", "max_side", "min_side", "tile_aspect", "tile_height", "tile_overlap", "max_pages", "on_limit",
                                           "max_svg_bytes", "svg_max_elements", "timeout"}
    assert props["max_pixels"]["maximum"] == defaults["max_pixels"] == 89_478_485  # 安全上限：使用者只能調低
    assert props["max_svg_bytes"]["maximum"] == defaults["max_svg_bytes"] == 10 * 1024 * 1024
    assert props["svg_max_elements"]["maximum"] == defaults["svg_max_elements"] == 100_000
    deps = (PLUGINS / "extract_image" / "pyproject.toml").read_text(encoding="utf-8")
    assert all(d in deps for d in ("pillow", "resvg_py", "pypdfium2"))


# ---- 4.2 開檔、metadata、色彩、透明、動畫、多頁 ----

def test_one_image_is_one_page_with_container_page_image_and_picture():
    result, recs, blobs = extract(save(striped(), "PNG"))
    assert [kind(r) for r in recs] == ["container", "page_image", "picture"] and not result.checks
    (c,), (pg,), (pic,) = of(recs, "container"), of(recs, "page_image"), of(recs, "picture")
    assert c["payload"] == {"origin": "native", "visibility": "visible", "kind": "page", "width": 40, "height": 20}
    assert pic["payload"]["standalone"] is True and pic["payload"]["media_type"] == "image/png"
    assert pg["payload"]["standalone"] is True  # OCR 與整頁解讀不重複讀整張影像
    assert pic["payload"]["asset"] == pg["payload"]["asset"]  # 同一份位元組：OCR 只算一次
    assert {(loc(r)["page"], loc(r)["kind"], loc(r)["label"]) for r in recs} == {(1, "page", "影像")}
    assert loc(pic)["region"] == [0, 0, 1, 1]
    assert violations(recs, blobs.__getitem__) == []


def test_exif_orientation_applied_and_gps_removed_from_jpeg():
    exif = Image.Exif()
    exif[0x0112], exif[0x010F] = 6, "FakeCam"
    exif.get_ifd(0x8825).update({1: "N", 2: (25.0, 2.0, 3.0), 3: "E", 4: (121.0, 30.0, 0.0)})
    result, recs, blobs = extract(save(striped(), "JPEG", exif=exif, comment=b"owner secret"), "photo.jpg")
    out = blobs[of(recs, "picture")[0]["payload"]["asset"]]
    im = Image.open(io.BytesIO(out))
    assert im.size == (20, 40) and im.getpixel((10, 2))[0] > 200 and im.getpixel((10, 37))[1] > 200  # 紅色在上面
    assert not {b"eXIf", b"tEXt", b"iTXt", b"zTXt", b"iCCP"} & set(chunks(out))
    assert b"FakeCam" not in out and b"owner secret" not in out
    assert "FakeCam" not in json.dumps([r["payload"] for r in recs]) and of(recs, "container")[0]["payload"]["width"] == 20


def test_png_text_and_exif_chunks_are_removed():
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", "Someone")
    info.add_itxt("Comment", GPS)
    exif = Image.Exif()
    exif[0x010F] = "FakeCam"
    result, recs, blobs = extract(save(striped(), "PNG", pnginfo=info, exif=exif))
    out = blobs[of(recs, "picture")[0]["payload"]["asset"]]
    assert not {b"eXIf", b"tEXt", b"iTXt", b"zTXt"} & set(chunks(out)) and b"Someone" not in out and b"GPS" not in out


def test_webp_with_gps_in_xmp():
    """spec：含 GPS 的照片。asset 沒有 metadata 的 chunk，任何 node 的 payload 都沒有 GPS。"""
    exif = Image.Exif()
    exif[0x0112] = 6
    data = save(striped(), "WEBP", exif=exif, xmp=f"<x:xmpmeta>{GPS}</x:xmpmeta>".encode(), lossless=True)
    result, recs, blobs = extract(data, "a.webp")
    out = blobs[of(recs, "picture")[0]["payload"]["asset"]]
    assert not {b"eXIf", b"tEXt", b"iTXt", b"zTXt"} & set(chunks(out)) and b"GPS" not in out
    assert "GPS" not in json.dumps([r["payload"] for r in recs]) + json.dumps([loc(r) for r in recs])
    assert Image.open(io.BytesIO(out)).size == (20, 40)


def test_icc_is_converted_to_srgb_and_dropped():
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    result, recs, blobs = extract(save(striped(), "JPEG", icc_profile=srgb, quality=95), "a.jpg")
    out = blobs[of(recs, "picture")[0]["payload"]["asset"]]
    assert b"iCCP" not in chunks(out) and Image.open(io.BytesIO(out)).getpixel((2, 10))[0] > 200 and not result.checks


def test_unreadable_icc_is_ignored_with_info():
    result, recs, blobs = extract(save(striped(), "PNG", icc_profile=b"not a profile"))
    assert "icc_ignored" in codes(result) and of(recs, "picture")


@pytest.mark.parametrize("fmt, name", [("JPEG", "a.jpg"), ("TIFF", "a.tif")])
def test_cmyk_without_icc(fmt, name):
    result, recs, blobs = extract(save(Image.new("CMYK", (30, 30), (0, 255, 255, 0)), fmt), name)
    r, g, b = image(recs, blobs).getpixel((5, 5))
    assert r > 200 and g < 60 and b < 60 and image(recs, blobs).mode == "RGB"


def gray16(values, size=(64, 32)) -> Image.Image:
    im = Image.new("I;16", size)
    for x in range(size[0]):
        for y in range(size[1]):
            im.putpixel((x, y), values[(x + y) % len(values)])
    return im


@pytest.mark.parametrize("fmt, name", [("TIFF", "a.tif"), ("PNG", "a.png")])
def test_16_bit_gray_with_12_bit_values_is_stretched(fmt, name):
    """spec：16-bit 灰階 TIFF 的值在 0 到 4095 之間。asset 不是全白也不是全黑，有 image_rescaled。"""
    result, recs, blobs = extract(save(gray16([0, 1000, 2000, 4095]), fmt), name)
    lo, hi = image(recs, blobs).convert("L").getextrema()
    assert (lo, hi) == (0, 255) and "image_rescaled" in codes(result)


def test_float_tiff_is_stretched():
    im = Image.new("F", (40, 20))
    for x in range(40):
        for y in range(20):
            im.putpixel((x, y), 0.25 + x * 0.01)
    result, recs, blobs = extract(save(im, "TIFF"), "a.tiff")
    assert image(recs, blobs).convert("L").getextrema() == (0, 255) and "image_rescaled" in codes(result)


def test_48_bit_png_is_8_bit_rgb():
    raw = b"".join(b"\x00" + struct.pack(">HHH", 65535, 0, 0) * 20 for _ in range(20))
    ihdr = struct.pack(">IIBBBBB", 20, 20, 16, 2, 0, 0, 0)
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    result, recs, blobs = extract(png)
    assert image(recs, blobs).mode == "RGB" and image(recs, blobs).getpixel((3, 3)) == (255, 0, 0)


def test_palette_with_transparency_is_flattened():
    pal = Image.new("P", (30, 30), 0)
    pal.putpalette([255, 0, 0, 0, 0, 255] + [0] * 762)
    pal.paste(1, (10, 10, 20, 20))
    result, recs, blobs = extract(save(pal, "PNG", transparency=0))
    im = image(recs, blobs)
    assert im.mode == "RGB" and im.getpixel((15, 15)) == (0, 0, 255) and im.getpixel((1, 1)) == (255, 255, 255)  # 暗的內容疊白底
    assert "image_flattened" in codes(result)


@pytest.mark.parametrize("color, background", [((255, 255, 255), (0, 0, 0)), ((0, 0, 0), (255, 255, 255))])
def test_transparent_background_follows_content_brightness(color, background):
    """spec：白字的透明 PNG。字疊在黑底上，看得見。黑字疊白底。"""
    result, recs, blobs = extract(text_on_transparent(color))
    im = image(recs, blobs)
    assert im.getpixel((50, 20)) == color and im.getpixel((2, 2)) == background and "image_flattened" in codes(result)


def test_opaque_alpha_is_dropped_without_info():
    result, recs, blobs = extract(save(Image.new("RGBA", (30, 30), (10, 20, 30, 255)), "PNG"))
    assert image(recs, blobs).getpixel((0, 0)) == (10, 20, 30) and not result.checks


def frames(colors, alpha=255):
    return [Image.new("RGBA", (30, 30), c + (alpha,)) for c in colors]


@pytest.mark.parametrize("fmt, name, kw", [("WEBP", "a.webp", {"lossless": True}), ("PNG", "a.png", {})])
def test_animation_takes_the_first_frame(fmt, name, kw):
    first, *rest = frames([(255, 0, 0), (0, 255, 0), (0, 0, 255)])
    result, recs, blobs = extract(save(first, fmt, save_all=True, append_images=rest, duration=100, **kw), name)
    assert len(of(recs, "picture")) == 1 and image(recs, blobs).getpixel((5, 5)) == (255, 0, 0)
    (note,) = [c for c in result.checks if c.code == "animation_first_frame"]
    assert note.level == "info" and "3" in note.detail


def test_animation_with_empty_first_frame_warns():
    first, *rest = frames([(255, 0, 0)], alpha=0) + frames([(0, 255, 0)])
    result, recs, blobs = extract(save(first, "WEBP", save_all=True, append_images=rest, duration=100, lossless=True), "a.webp")
    assert [(c.level, c.code) for c in result.checks if c.code.startswith("animation")] == [("warning", "animation_frames_ignored")]


def tiff_pages(n, size=(30, 30)) -> bytes:
    pages = [Image.new("RGB", size, (40 * i, 0, 0)) for i in range(n)]
    return save(pages[0], "TIFF", save_all=True, append_images=pages[1:])


def test_multi_page_tiff_is_one_page_per_frame():
    """spec：三頁的 TIFF。產出頁碼 1 到 3 的三組 container、page_image、picture。"""
    result, recs, blobs = extract(tiff_pages(3), "scan.tif")
    assert [(kind(r), loc(r)["page"]) for r in recs] == [(k, p) for p in (1, 2, 3) for k in ("container", "page_image", "picture")]
    assert [loc(r)["label"] for r in of(recs, "container")] == ["第 1 個 frame", "第 2 個 frame", "第 3 個 frame"]
    assert [image(recs, blobs, i=i).getpixel((0, 0)) for i in range(3)] == [(0, 0, 0), (40, 0, 0), (80, 0, 0)]
    assert violations(recs, blobs.__getitem__) == []


def test_tiff_orientation_is_applied_per_frame():
    exif = Image.Exif()
    exif[0x0112] = 6
    second = Image.new("RGB", (60, 30), "white")  # Pillow 把同一份 EXIF 寫進每個 frame：以不同的尺寸確認每個 frame 各自轉向
    data = save(striped(), "TIFF", save_all=True, append_images=[second], exif=exif)
    result, recs, blobs = extract(data, "a.tif")
    assert [image(recs, blobs, i=i).size for i in range(2)] == [(20, 40), (30, 60)]
    assert [(c["payload"]["width"], c["payload"]["height"]) for c in of(recs, "container")] == [(20, 40), (30, 60)]


def test_tiff_frames_over_max_pages_reject_or_truncate():
    error = rejected(tiff_pages(4), "a.tif", max_pages=3)
    assert type(error).__name__ == "too_many_pages" and "3" in str(error) and "4" in str(error)
    result, recs, _ = extract(tiff_pages(4), "a.tif", max_pages=3, on_limit="truncate")
    assert len(of(recs, "container")) == 3 and [c.code for c in result.checks if c.level == "warning"] == ["pages_truncated"]


def test_too_small_image_has_container_but_no_picture():
    result, recs, _ = extract(save(Image.new("RGB", (40, 10), "white"), "PNG"))
    assert [kind(r) for r in recs] == ["container"]
    (note,) = result.checks
    assert (note.level, note.code) == ("warning", "image_too_small") and "10" in note.detail and "16" in note.detail


def no_decoding(monkeypatch):
    def fail(self):
        raise AssertionError("影像被解碼了")
    monkeypatch.setattr(ImageFile.ImageFile, "load", fail)


def test_decompression_bomb_is_rejected_before_decoding(monkeypatch):
    """spec：解壓縮炸彈。宣告尺寸超過 max_pixels：處理單位 failed，訊息含 image_too_large，影像沒有被解碼。"""
    bomb = save(Image.new("1", (20000, 10000)), "PNG")  # 2 億像素，檔案很小
    no_decoding(monkeypatch)
    error = rejected(bomb)
    assert type(error).__name__ == "image_too_large" and "89,478,485" in str(error)
    assert "1,000" in str(rejected(bomb, max_pixels=1000))  # 拒收訊息寫設定的上限
    error = rejected(save(Image.new("RGB", (100, 100)), "PNG"), max_pixels=5000)  # 上限以內的 1 到 2 倍：Pillow 只發警告
    assert type(error).__name__ == "image_too_large" and "10,000" in str(error) and "5,000" in str(error)


def test_large_image_is_downscaled():
    result, recs, blobs = extract(save(Image.new("RGB", (300, 200), "white"), "PNG"), max_side=100)
    assert image(recs, blobs).size == (100, 67) and "image_downscaled" in codes(result)
    assert of(recs, "container")[0]["payload"]["width"] == 300  # 頁的大小是原圖
    assert violations(recs, blobs.__getitem__) == []


def test_large_jpeg_is_reduced_while_decoding(monkeypatch):
    from PIL import JpegImagePlugin
    asked = []
    draft = JpegImagePlugin.JpegImageFile.draft
    monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "draft", lambda self, mode, size: asked.append(size) or draft(self, mode, size))
    result, recs, blobs = extract(save(Image.new("RGB", (4000, 3000), "white"), "JPEG"), "a.jpg", max_side=1000)
    assert asked and image(recs, blobs).size == (1000, 750) and "image_downscaled" in codes(result)
    assert (of(recs, "container")[0]["payload"]["width"], of(recs, "container")[0]["payload"]["height"]) == (4000, 3000)


def test_extension_png_with_jpeg_content_is_read_by_content():
    result, recs, blobs = extract(save(striped(), "JPEG"), "a.png")
    assert image(recs, blobs).size == (40, 20) and not result.checks


@pytest.mark.parametrize("data, name, code", [
    (b"", "a.png", "empty_file"),
    (b"GIF89a" + b"\0" * 40, "a.png", "format_mismatch"),
    (b"%PDF-1.4\n" + b"\0" * 40, "a.jpg", "format_mismatch"),
    (b"PK\x03\x04" + b"\0" * 40, "a.tif", "format_mismatch"),
    (b"just some bytes that are not an image", "a.webp", "corrupt_file"),
])
def test_rejects(data, name, code):
    error = rejected(data, name)
    assert type(error).__name__ == code
    assert "just some" not in str(error)  # 訊息不帶檔案內容


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP", "TIFF"])
def test_truncated_image_is_corrupt(fmt):
    im = Image.effect_noise((200, 200), 64).convert("RGB")
    data = save(im, fmt)
    assert type(rejected(data[:len(data) // 2])).__name__ == "corrupt_file"
    assert not ImageFile.LOAD_TRUNCATED_IMAGES


def test_lab_tiff_is_converted():
    result, recs, blobs = extract(save(Image.new("LAB", (30, 30), (255, 128, 128)), "TIFF"), "a.tif")
    assert all(v > 250 for v in image(recs, blobs).getpixel((5, 5)))  # L 100、a 與 b 為 0：白色


def test_mode_without_rgb_conversion_has_a_code(monkeypatch):
    """Pillow 不能轉成 RGB 的色彩模式：拒收 image_mode_unsupported。四種格式目前沒有這種模式，以替身模擬。"""
    def no(self, mode=None, *a, **k):
        raise ValueError("conversion not supported")
    monkeypatch.setattr(Image.Image, "convert", no)
    error = rejected(save(Image.new("P", (30, 30)), "PNG"))
    assert type(error).__name__ == "image_mode_unsupported" and "P" in str(error)


# ---- 4.3 長擷圖 ----

def test_long_screenshot_is_tiled_without_shrinking_the_width():
    """spec：1080×20000 的擷圖。數筆重疊的 picture，每片寬度 1080，有 image_tiled。整張一筆 page_image。"""
    long = Image.new("RGB", (1080, 20000), "white")
    ImageDraw.Draw(long).line((0, 0, 1079, 19999), fill="black", width=5)
    result, recs, blobs = extract(save(long, "PNG"))
    pics, (page,) = of(recs, "picture"), of(recs, "page_image")
    sizes = [image(recs, blobs, i=i).size for i in range(len(pics))]
    assert len(pics) > 1 and all(w == 1080 and h == 1944 for w, h in sizes)  # 片高是寬度的 1.8 倍
    boxes = [loc(p)["region"] for p in pics]
    assert boxes[0][1] == 0 and boxes[-1][3] == 1 and all(b[0] == 0 and b[2] == 1 for b in boxes)
    assert all(a[3] - b[1] >= 0.1 * 1944 / 20000 - 1e-9 for a, b in zip(boxes, boxes[1:]))  # 相鄰的片至少重疊 10%
    assert [loc(p)["anchor"] for p in pics][:2] == [f"tile:1/{len(pics)} y:0-1944", f"tile:2/{len(pics)} y:{round(boxes[1][1] * 20000)}-{round(boxes[1][3] * 20000)}"]
    assert (page["payload"]["width"], page["payload"]["height"]) == (432, 8000)  # 整張縮到 max_side
    assert {c.code for c in result.checks} == {"image_tiled"} and {loc(r)["label"] for r in recs} == {"影像"}
    assert page["payload"]["standalone"] is True
    assert violations(recs, blobs.__getitem__) == []


def test_wide_panorama_is_tiled_along_its_width():
    result, recs, blobs = extract(save(Image.new("RGB", (6000, 500), "white"), "PNG"))
    pics = of(recs, "picture")
    assert len(pics) > 1 and all(image(recs, blobs, i=i).size == (900, 500) for i in range(len(pics)))
    assert loc(pics[0])["anchor"] == f"tile:1/{len(pics)} x:0-900" and "image_tiled" in codes(result)
    assert violations(recs, blobs.__getitem__) == []


def test_tiles_shrunk_by_max_side_are_reported():
    """片長超過 max_side 時片會縮小（上限保留）：留 info image_tiles_downscaled。片沒有縮小時不留。"""
    result, recs, blobs = extract(save(Image.new("RGB", (1000, 4000), "white"), "PNG"), max_side=1500)
    assert image(recs, blobs).size == (833, 1500)
    (note,) = [c for c in result.checks if c.code == "image_tiles_downscaled"]
    assert note.level == "info" and "1000×1800" in note.detail and "1500" in note.detail


# ---- 4.4 standalone ----

def test_picture_schema_accepts_standalone():
    schema = Draft202012Validator(SCHEMAS["core/node.picture@0"])
    assert not list(schema.iter_errors({"origin": "native", "asset": "a", "media_type": "image/png", "standalone": True}))
    assert list(schema.iter_errors({"origin": "native", "standalone": "yes"}))


# ---- 長擷圖的 OCR 在 Densify 只讀一次 ----

ROW = 40  # 每 40 px 一行，第 i 行的字在 40i+6 到 40i+34


def numbered_screenshot():
    """1080×20000 的擷圖，每 40 px 一行有編號的文字。回傳（records, blobs, 每片的範圍 {asset: (起, 迄)}）。"""
    im = Image.new("RGB", (1080, 20000), "white")
    draw = ImageDraw.Draw(im)
    for i in range(20000 // ROW):
        draw.text((20, ROW * i + 14), f"line {i:04d}", fill="black")
    result, recs, blobs = extract(save(im, "PNG"))
    spans = {}
    for p in of(recs, "picture"):
        a, b = map(int, loc(p)["anchor"].split("y:")[1].split("-"))
        spans[p["payload"]["asset"]] = (a, b)
    return recs, blobs, spans


def positional_ocr(spans, blobs, with_box=True):
    """依位置回傳文字的 OCR 替身。整行在片內時讀出整行。被切線切到的行只讀出一部分（編號仍在），位置是看得到的部分。"""
    by_bytes = {blobs[a]: span for a, span in spans.items()}

    def read(image):
        a, b = by_bytes[image]
        out = []
        for i in range(20000 // ROW):
            top, bottom = ROW * i + 6, ROW * i + 34
            lo, hi = max(top, a), min(bottom, b)
            if lo >= hi:
                continue
            whole = (lo, hi) == (top, bottom)
            if not whole and not with_box:
                continue  # 沒有位置資訊的替身只讀整行
            line = {"text": f"第 {i:04d} 行，數值 {i * 3}" if whole else f"第 {i:04d}", "confidence": 0.99}
            out.append(line | ({"bbox": [0.02, (lo - a) / (b - a), 0.4, (hi - a) / (b - a)]} if with_box else {}))
        return out
    return read


def densify_reads(recs, blobs, read):
    """OCR 之後交給 Densify：回傳 Densify 送出的提示詞（一頁一次）。"""
    manifest, module, cfg = plugin("extract_ocr")
    pics = [r for r in recs if kind(r) in ("picture", "page_image")]
    ocr = records(module.run(make_ctx(blobs, ocr=read), pics, [], cfg), manifest, pics)
    manifest, module, cfg = plugin("densify_facts")
    ctx = make_ctx({}, ['{"facts": [], "skipped": []}'])
    module.run(ctx, ocr, [], cfg)
    return "\n".join(c["prompt"] for c in ctx.calls if "你上一次的回覆" not in c["prompt"])  # 假 model 沒有交代元素，所以另有一次重問


@pytest.mark.parametrize("with_box", [True, False])
def test_long_screenshot_ocr_is_read_once_in_order(with_box):
    """重疊區的文字只出現一次，沒有漏掉任何一行，順序正確。OCR 有位置時依位置分給一片，沒有位置時比對相鄰兩片的文字。"""
    recs, blobs, spans = numbered_screenshot()
    assert len(spans) > 1
    prompt = densify_reads(recs, blobs, positional_ocr(spans, blobs, with_box))
    assert [int(n) for n in re.findall(r"第 (\d{4})", prompt)] == list(range(20000 // ROW))


# ---- SVG（design 4.5、10.2，tasks 8.2）----
# 清除規則不需要轉圖工具。轉圖的測試在找不到 resvg_py 或 LibreOffice 時略過。

import base64
import gzip
import http.server
import importlib.util
import os
import threading
from collections import Counter

from kmp import office

HAS_RESVG = importlib.util.find_spec("resvg_py") is not None and not os.environ.get("KMP_NO_TOOLS")
needs_resvg = pytest.mark.skipif(not HAS_RESVG, reason="需要 resvg_py")
needs_office = pytest.mark.skipif(not office.find(), reason="需要 LibreOffice（soffice）")
XMLNS = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
RED_RECT = '<rect x="0" y="0" width="200" height="100" fill="#ff0000"/>'


def svg(body: str, size: str = 'width="200" height="100"', head: str = "") -> bytes:
    return f'<?xml version="1.0" encoding="UTF-8"?>{head}<svg {XMLNS} {size}>{body}</svg>'.encode()


def svg_run(data: bytes, module=None, **cfg):
    """回傳（result, records, blobs）。module：已經 monkeypatch 的 plugin 模組。"""
    manifest, fresh, defaults = plugin("extract_image")
    module = module or fresh
    blobs = {"src": data}
    src = {"id": "src", "type": "core/source@1", "version": {"rev": 1}, "payload": {"filename": "a.svg"}}
    result = module.run(make_ctx(blobs), [src], [], defaults | cfg)
    return result, records(result, manifest, [src]), blobs


def texts(recs):
    return [(r["payload"]["role"], r["payload"]["text"]) for r in of(recs, "text")]


def clean(data: bytes) -> tuple[str, Counter]:
    """回傳（交給轉圖工具的 SVG 文字, 各代碼的數量）。"""
    _, module, defaults = plugin("extract_image")
    root = safety.parse_xml(data, entities=True)
    found = module.clean(root, defaults)
    return module._write(root), found


@pytest.fixture
def server():
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.end_headers()
            self.wfile.write(save(Image.new("RGB", (20, 20), (0, 0, 255)), "PNG"))

        def log_message(self, *args):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_port, hits
    srv.shutdown()
    srv.server_close()


def test_svg_text_is_output_without_any_renderer(monkeypatch):
    """兩種轉圖工具都沒有：不輸出 picture，留 svg_render_failed，文字仍輸出。title 與 desc 是 caption。"""
    monkeypatch.setenv("KMP_NO_TOOLS", "1")
    data = svg('<title>良率趨勢</title><desc>虛構的示意圖</desc><text x="10" y="20">ETCH-01 <tspan>93.5%</tspan></text>'
               '<g><text x="10" y="60"><textPath href="#p">沿線的字</textPath></text></g><path id="p" d="M0 80 L200 80"/>')
    result, recs, blobs = svg_run(data)
    assert texts(recs) == [("caption", "良率趨勢"), ("caption", "虛構的示意圖"), ("body", "ETCH-01 93.5%"), ("body", "沿線的字")]
    assert not of(recs, "picture") and not of(recs, "page_image")
    (container,) = of(recs, "container")
    assert container["payload"] | {} == {"origin": "native", "visibility": "visible", "kind": "page", "width": 200, "height": 100}
    assert {loc(r)["label"] for r in recs} == {"影像"} and {loc(r)["page"] for r in recs} == {1}
    assert "svg_render_failed" in codes(result)
    assert not violations(recs, blobs.__getitem__)


@needs_resvg
def test_svg_is_rendered_by_resvg():
    result, recs, blobs = svg_run(svg(RED_RECT + '<text x="10" y="50">A-01</text>'))
    pic = image(recs, blobs)
    assert pic.size == (200, 100) and pic.convert("RGB").getpixel((150, 80)) == (255, 0, 0)
    assert of(recs, "picture")[0]["payload"]["standalone"] and of(recs, "page_image")
    assert "svg_rendered_by_libreoffice" not in codes(result) and texts(recs) == [("body", "A-01")]
    assert not violations(recs, blobs.__getitem__)


@needs_office
def test_svg_falls_back_to_libreoffice():
    """spec：沒有 resvg 但有 LibreOffice 時，picture 由 LibreOffice 轉出，有 svg_rendered_by_libreoffice。"""
    _, module, _ = plugin("extract_image")
    module._resvg = lambda: None
    result, recs, blobs = svg_run(svg(RED_RECT), module)
    pic = image(recs, blobs).convert("RGB")
    assert max(pic.size) <= 8000 and pic.getpixel((pic.width // 2, pic.height // 2)) == (255, 0, 0)
    assert "svg_rendered_by_libreoffice" in codes(result)


class Spy:
    """假的轉圖工具：記下收到的 SVG，轉出一張紅色的 PNG。"""
    def __init__(self):
        self.seen = []

    def svg_to_bytes(self, svg_string, **options):
        self.seen.append(svg_string)
        return save(Image.new("RGBA", (200, 100), (255, 0, 0, 255)), "PNG")


ATTACK = ('<script>alert("x")</script><foreignObject width="10" height="10"><div xmlns="http://www.w3.org/1999/xhtml">'
          '<iframe src="http://127.0.0.1:9/frame"></iframe></div></foreignObject><rect onclick="steal()" width="5" height="5"/>'
          '<image xlink:href="http://127.0.0.1:9/x.png" width="10" height="10"/>')


def test_renderers_only_see_the_cleaned_svg(monkeypatch):
    """resvg 與 LibreOffice 都只拿到清除後、不含 DOCTYPE 的 SVG。"""
    _, module, _ = plugin("extract_image")
    spy = Spy()
    module._resvg = lambda: spy
    data = svg(ATTACK + RED_RECT, head='<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://127.0.0.1:9/svg11.dtd">')
    result, recs, _ = svg_run(data, module)
    (seen,) = spy.seen
    assert not any(bad in seen for bad in ("DOCTYPE", "script", "foreignObject", "iframe", "onclick", "127.0.0.1"))
    assert {"svg_script_removed", "svg_external_removed"} <= codes(result) and of(recs, "picture")

    module._resvg = lambda: None
    sent = []

    def fake_convert(data, ext, to, **kw):
        sent.append(data.decode())
        safety.reject("conversion_failed", "x")
    monkeypatch.setattr(office, "convert", fake_convert)
    result, recs, _ = svg_run(data, module)
    (seen,) = sent
    assert not any(bad in seen for bad in ("DOCTYPE", "script", "foreignObject", "iframe", "onclick", "127.0.0.1"))
    assert "svg_render_failed" in codes(result) and not of(recs, "picture")


PNG_URI = "data:image/png;base64," + base64.b64encode(save(Image.new("RGB", (4, 4), (0, 255, 0)), "PNG")).decode()
INNER = base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>').decode()


@pytest.mark.parametrize("name, body, gone, code", [
    ("script", '<script>alert("x")</script><rect width="5" height="5"/>', ["script", "alert"], "svg_script_removed"),
    ("foreignObject", '<foreignObject width="9" height="9"><div xmlns="http://www.w3.org/1999/xhtml"><iframe src="javascript:x"/>'
                      '<p>HTML 內文</p></div></foreignObject>', ["foreignObject", "iframe", "HTML 內文", "xhtml"], "svg_script_removed"),
    ("on_attributes", '<g onload="a()"><rect onclick="b()" onmouseover="c()" width="5" height="5"/></g>', ["onload", "onclick", "onmouseover"],
     "svg_script_removed"),
    ("animate", '<a><animate attributeName="href" values="javascript:alert(1)"/><set attributeName="fill" to="red"/>'
                '<animateTransform attributeName="transform" type="rotate"/><rect width="5" height="5"/></a>',
     ["animate", "<set", "set ", "javascript"], "svg_script_removed"),
    ("image_file", '<image href="file:///etc/hosts" width="9" height="9"/>', ["file:", "/etc/hosts"], "svg_external_removed"),
    ("image_abs_path", '<image href="/etc/hosts" width="9" height="9"/><image href="../secret.png"/>', ["/etc/hosts", "secret"],
     "svg_external_removed"),
    ("image_http", '<image xlink:href="http://127.0.0.1:9/x.png" width="9" height="9"/>', ["127.0.0.1"], "svg_external_removed"),
    ("link_javascript", '<a href="javascript:alert(1)"><text>連結</text></a>', ["javascript"], "svg_external_removed"),
    ("css_url_attr", '<rect fill="url(http://127.0.0.1:9/a.svg#g)" style="stroke:url(file:///etc/hosts#g);fill:red" width="5" height="5"/>',
     ["127.0.0.1", "file:"], "svg_external_removed"),
    ("style_import", '<style>@import url(http://127.0.0.1:9/a.css); @import "b.css"; rect { fill: url("file:///etc/x#g") }</style>',
     ["@import", "127.0.0.1", "file:", "b.css"], "svg_external_removed"),
    ("style_escape", r'<style>rect { fill: u\72 l(http://127.0.0.1:9/a#g) }</style><rect style="fill:\75rl(x)" width="5" height="5"/>',
     ["127.0.0.1", "\\"], "svg_external_removed"),
    ("use_external", '<use href="other.svg#x"/><use xlink:href="file:///etc/passwd#x"/>', ["other.svg", "passwd"], "svg_external_removed"),
    ("data_svg", f'<image href="data:image/svg+xml;base64,{INNER}" width="9" height="9"/>'
                 '<image href=" DATA:IMAGE/SVG+XML,%3Csvg%3E" width="9" height="9"/>', [INNER, "svg+xml", "SVG+XML"], "svg_external_removed"),
    ("xinclude", '<xi:include xmlns:xi="http://www.w3.org/2001/XInclude" href="file:///etc/hosts" parse="text"/>', ["include", "/etc/hosts"],
     "svg_external_removed"),
])
def test_svg_attacks_are_removed(name, body, gone, code):
    cleaned, found = clean(svg(body))
    assert not [g for g in gone if g in cleaned], cleaned
    assert found[code] >= 1
    assert "DOCTYPE" not in cleaned


def test_svg_keeps_safe_references():
    """# 開頭的參照、PNG、JPEG、WebP 的 data: 圖片、url(#id) 保留。"""
    body = (f'<defs><linearGradient id="g"/><rect id="r" width="5" height="5"/></defs><use href="#r"/><rect fill="url(#g)" width="5" height="5"/>'
            f'<image href="{PNG_URI}" width="4" height="4"/><style>rect {{ fill: url(#g) }}</style>')
    cleaned, found = clean(svg(body))
    assert 'href="#r"' in cleaned and "url(#g)" in cleaned and PNG_URI in cleaned and not found


def test_svg_data_png_over_max_pixels_is_removed():
    big = "data:image/png;base64," + base64.b64encode(save(Image.new("1", (400, 300)), "PNG")).decode()
    _, module, defaults = plugin("extract_image")
    root = safety.parse_xml(svg(f'<image href="{big}" width="9" height="9"/>'), entities=True)
    found = module.clean(root, defaults | {"max_pixels": 1000})
    cleaned = module._write(root)
    assert big not in cleaned and found["image_too_large"] == 1


def nested_use(levels: int, fan: int) -> bytes:
    """<use> 的 billion laughs：每一層引用上一層 fan 次。展開後 fan ** levels 個元素。"""
    defs = '<rect id="l0" width="1" height="1"/>' + "".join(
        f'<g id="l{i}">' + f'<use href="#l{i - 1}"/>' * fan + "</g>" for i in range(1, levels + 1))
    return svg(f'<defs>{defs}</defs><use href="#l{levels}"/><text x="5" y="20">仍然輸出的字</text>')


def test_svg_use_explosion_is_not_rendered_but_text_is_kept(monkeypatch):
    _, module, _ = plugin("extract_image")
    spy = Spy()
    module._resvg = lambda: spy
    result, recs, _ = svg_run(nested_use(9, 10), module)  # 10 億個元素，原檔不到 2 KB
    assert spy.seen == [] and not of(recs, "picture")
    assert "svg_render_failed" in codes(result) and texts(recs) == [("body", "仍然輸出的字")]
    assert any("100,000" in c.detail for c in result.checks if c.code == "svg_render_failed")
    result, recs, _ = svg_run(nested_use(3, 10), module)  # 1,000 個：照常轉圖
    assert len([s for s in spy.seen if "<use" in s]) == 1 and of(recs, "picture")  # 其他的呼叫是字型的檢查
    assert "svg_render_failed" not in codes(result)


def test_svg_use_cycle_and_deep_nesting_are_not_rendered():
    _, module, _ = plugin("extract_image")
    spy = Spy()
    module._resvg = lambda: spy
    cycle = svg('<g id="a"><use href="#b"/></g><g id="b"><use href="#a"/></g><text>甲</text>')
    deep = svg("<g>" * 5000 + "<text>乙</text>" + "</g>" * 5000)
    for data, word in ((cycle, "甲"), (deep, "乙")):
        result, recs, _ = svg_run(data, module)
        assert "svg_render_failed" in codes(result) and texts(recs) == [("body", word)] and spy.seen == []


@needs_resvg
@pytest.mark.parametrize("size", ['width="1000000000" height="500000000"', 'viewBox="0 0 1e9 5e8"',
                                  'width="100000" height="100000" viewBox="0 0 10 10"'])
def test_huge_svg_is_capped_by_max_side(size):
    """很大的 width、height、viewBox：輸出大小只由 max_side 決定，不會配置巨大的畫布。"""
    result, recs, blobs = svg_run(svg('<rect width="100%" height="100%" fill="#ff0000"/>', size), max_side=400)
    pic = image(recs, blobs)
    assert max(pic.size) == 400 and pic.convert("RGB").getpixel((pic.width // 2, pic.height // 2)) == (255, 0, 0)


@needs_resvg
def test_svg_external_images_are_not_loaded(tmp_path, server):
    """spec：含 script 與指向網址的 image：轉出的影像不含它們，沒有任何連線。
    resvg 預設會讀本機的絕對路徑（研究時實測），所以清除規則必須先移除它：本機的藍色圖片不出現在轉出的影像。"""
    port, hits = server
    local = tmp_path / "secret.png"
    Image.new("RGB", (20, 20), (0, 0, 255)).save(local)
    data = svg(f'<script>alert(1)</script><image href="http://127.0.0.1:{port}/a.png" x="0" y="0" width="100" height="100"/>'
               f'<image href="{local}" x="100" y="0" width="100" height="100"/><image href="{local.as_uri()}" x="0" y="0" width="200" height="100"/>')
    result, recs, blobs = svg_run(data)
    assert hits == [] and {"svg_script_removed", "svg_external_removed"} <= codes(result)
    assert "svg_render_empty" in codes(result) and not of(recs, "picture")  # 什麼都沒畫出來


@needs_resvg
def test_illustrator_svg_with_public_doctype_is_rendered():
    """spec：Illustrator 式的 SVG（PUBLIC DOCTYPE 與短的純文字內部 entity）被解析並轉成影像。"""
    data = ('<?xml version="1.0" encoding="utf-8"?>\n<!-- Generator: synthetic, Illustrator style -->\n'
            '<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd" [\n'
            '\t<!ENTITY ns_svg "http://www.w3.org/2000/svg">\n\t<!ENTITY ns_xlink "http://www.w3.org/1999/xlink">\n]>\n'
            f'<svg version="1.1" xmlns="&ns_svg;" xmlns:xlink="&ns_xlink;" width="200" height="100">{RED_RECT}'
            '<text x="10" y="50">機台 AI-07</text></svg>').encode()
    result, recs, blobs = svg_run(data)
    assert texts(recs) == [("body", "機台 AI-07")] and image(recs, blobs).convert("RGB").getpixel((150, 90)) == (255, 0, 0)


@needs_resvg
def test_missing_font_is_a_warning(monkeypatch):
    """伺服器沒有中文字型時，resvg 畫不出中文字。偵測到時留 warning svg_font_missing，文字另外輸出。"""
    _, module, _ = plugin("extract_image")
    monkeypatch.setattr(module, "RESVG_OPTIONS", module.RESVG_OPTIONS | {"skip_system_fonts": True})  # 模擬沒有任何字型
    result, recs, _ = svg_run(svg(RED_RECT + '<text x="10" y="50" font-size="30">良率</text>'), module)
    assert "svg_font_missing" in codes(result) and texts(recs) == [("body", "良率")] and of(recs, "picture")
    assert "svg_font_missing" not in codes(svg_run(svg(RED_RECT + '<text x="10" y="50">A</text>'))[0])


@needs_resvg
def test_text_is_drawn_when_the_default_fonts_are_not_installed(monkeypatch):
    """stage 9 在伺服器實測：沒有 Times New Roman 與 Arial 時，resvg 不畫任何字，裝了 CJK 字型也一樣。
    這裡把預設字型改成不存在的名稱來模擬。程式要換成有安裝的字型。"""
    _, module, _ = plugin("extract_image")
    monkeypatch.setattr(module, "RESVG_OPTIONS", dict.fromkeys(module.FAMILIES, "No Such Font"))
    rv, word = module._resvg(), ["A"]
    assert module._fonts_missing(word, rv, {}) == ["A"]
    if all(module._fonts_missing(word, rv, dict.fromkeys(module.FAMILIES, f)) for f in module.FALLBACK_FONTS):
        pytest.skip("這個環境沒有清單中的任何字型")
    result, recs, blobs = svg_run(svg('<text x="10" y="80" font-size="80">A</text><text x="90" y="80" font-size="80" font-family="No Such">A</text>'), module)
    im = image(recs, blobs).convert("L")
    assert "svg_font_missing" not in codes(result)
    assert im.crop((0, 0, 85, 100)).getextrema()[0] < 100 and im.crop((90, 0, 200, 100)).getextrema()[0] < 100


@needs_resvg
def test_blank_svg_is_render_empty():
    result, recs, _ = svg_run(svg('<rect width="10" height="10" fill="none"/>'))
    assert "svg_render_empty" in codes(result) and not of(recs, "picture") and of(recs, "container")


def laughs_utf16() -> bytes:
    from .test_safety import LAUGHS, utf16
    return utf16(LAUGHS)


@pytest.mark.parametrize("data, cfg, code", [
    (b"", {}, "empty_file"),
    (gzip.compress(svg(RED_RECT)), {}, "format_mismatch"),
    (save(Image.new("RGB", (5, 5)), "PNG"), {}, "format_mismatch"),
    (svg(RED_RECT), {"max_svg_bytes": 50}, "too_large"),
    (b"<svg><text>broken</svg>", {}, "corrupt_file"),
    (b'<html xmlns="http://www.w3.org/1999/xhtml"><body>x</body></html>', {}, "format_mismatch"),
    (None, {}, "xml_dtd"),
])
def test_svg_rejects(data, cfg, code):
    """spec：UTF-16 的 billion laughs 拒收 xml_dtd。svgz（gzip）拒收 format_mismatch（design 4.5 第 1 點）。"""
    with pytest.raises(safety.Rejected) as info:
        svg_run(laughs_utf16() if data is None else data, **cfg)
    assert type(info.value).__name__ == code and "broken" not in str(info.value)
