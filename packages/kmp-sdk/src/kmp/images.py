"""點陣影像的正規化，給 Extract 的 plugin 共用（design 4.4）：core.extract.image 與 core.extract.sheet（sheet 內的圖片）。

這個模組依賴 Pillow。SDK 的其他模組只用標準函式庫，所以 import 這個模組的 plugin 要自己宣告 pillow（pyproject.toml）。
tests/test_dependency_rules.py 只允許這個檔 import PIL。

- `open_image`：開檔、不解碼。只開四種格式。函式庫的例外改成只含代碼的 Rejected。
- `to_rgb`：已解碼的 frame 轉成 8-bit RGB：套用 EXIF 方向，ICC 轉成 sRGB，16-bit 與浮點依值域拉伸，透明依內容選底色。
- `png`：存成 PNG，不帶 EXIF、XMP、ICC 與文字 chunk。`fit`：長邊縮到 side 以內。
"""
import io

from PIL import Image, ImageCms, ImageOps, ImageStat

from kmp import safety

FORMATS = ["PNG", "JPEG", "WEBP", "TIFF"]
DEEP = ("I", "I;16", "I;16B", "I;16L", "I;16N", "F")  # 16-bit、12-bit（存在 16-bit 裡）、32-bit 整數與浮點
SRGB = ImageCms.createProfile("sRGB")


def png(im: Image.Image) -> bytes:
    im.info = {}  # PNG 的存檔會沿用 info 的 ICC 與透明色：清掉，只寫像素
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def fit(im: Image.Image, side: int) -> Image.Image:
    if max(im.size) <= side:
        return im
    im = im.copy()
    im.thumbnail((side, side), Image.Resampling.LANCZOS)
    return im


def open_image(data: bytes, max_pixels: int) -> Image.Image:
    """開檔，不解碼。函式庫的例外改成只含代碼的 Rejected。"""
    if not data:
        safety.reject("empty_file", "檔案是空的。請確認檔案內容後重新上傳。")
    safety.check_size(data)
    try:
        return Image.open(io.BytesIO(data), formats=FORMATS)
    except Image.DecompressionBombError:  # Pillow 在預設上限的兩倍以上就拒絕開檔
        safety.reject("image_too_large", f"本影像超過 {2 * Image.MAX_IMAGE_PIXELS:,} 像素，上限 {max_pixels:,} 像素。請縮小影像後重新上傳。")
    except Exception:
        if (found := safety.sniff(data)) not in (None, "png", "jpeg", "webp"):
            safety.reject("format_mismatch", f"內容不是 png、jpeg、webp、tiff，偵測到的格式：{found}。請確認副檔名後重新上傳。")
        safety.reject("corrupt_file", "影像打不開。請確認檔案完整，或重新匯出後上傳。")


def to_rgb(im: Image.Image, note) -> Image.Image:
    """已解碼的一個 frame 轉成 8-bit RGB（design 4.4 的情況表）。note(level, code, detail) 記下處理過的情況。"""
    try:
        im = ImageOps.exif_transpose(im)
    except Exception:  # EXIF 損壞：不轉方向，影像照常處理
        note("info", "exif_orientation_ignored", "EXIF 讀不出來，沒有套用方向")
    icc = im.info.get("icc_profile")
    try:
        if im.mode in DEEP:  # convert 會截斷成全白或全黑：依實際的最小與最大值線性拉伸
            im = im if im.mode in ("I", "F") else im.convert("I")
            lo, hi = im.getextrema()
            # ponytail: 浮點的 NaN 與無限大沒有處理，getextrema 的結果可能不可用。升級：先以 numpy 去掉非有限值，但 numpy 不是 plugin 的 dependency
            im = im.point(lambda v: (v - lo) * (255 / ((hi - lo) or 1))).convert("L")
            note("info", "image_rescaled", f"值域 {lo:g}–{hi:g} 拉伸到 0–255")
        alpha = im.mode in ("RGBA", "LA", "PA", "RGBa", "La") or "transparency" in im.info
        if alpha or im.mode not in ("RGB", "L", "CMYK"):  # 調色盤、1-bit、YCbCr 等先轉成 RGB，有透明時 RGBA
            im = im.convert("RGBA" if alpha else "RGB")
    except ValueError:
        safety.reject("image_mode_unsupported", f"影像的色彩模式 {im.mode} 無法轉成 RGB。請另存成 RGB 的 PNG 或 JPEG 後重新上傳。")
    if icc:
        try:
            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            im = ImageCms.profileToProfile(im, src, SRGB, outputMode="RGBA" if im.mode == "RGBA" else "RGB")
        except Exception:  # 讀不懂或和色彩模式不合的 ICC：不轉換，CMYK 以 Pillow 的公式轉
            note("info", "icc_ignored", "ICC profile 讀不出來，沒有轉換色彩")
    if im.mode == "RGBA":
        a = im.getchannel("A")
        if a.getextrema()[0] < 255:
            solid = a.point(lambda v: 255 if v > 127 else 0)
            bright = solid.histogram()[255] and ImageStat.Stat(im.convert("L"), solid).mean[0] > 127
            flat = Image.new("RGB", im.size, (0, 0, 0) if bright else (255, 255, 255))
            flat.paste(im, mask=a)
            note("info", "image_flattened", f"透明的部分疊在{'黑' if bright else '白'}底上")
            return flat
    return im.convert("RGB")


def opaque(im: Image.Image) -> float:
    """不透明像素的比例（alpha 大於 127）。"""
    a = im.convert("RGBA").getchannel("A")
    return a.point(lambda v: 255 if v > 127 else 0).histogram()[255] / (im.width * im.height)
