"""samples/all-formats：json 以外的 16 種副檔名各一份檔（samples/gen_all_formats.py）。json 在 samples/aas，由 test_extract_aas.py 檢查。讀已產生的檔，不重新產生。不呼叫 model 與 OCR 服務。"""
import io
import json
import zipfile
from types import SimpleNamespace

import pypdfium2 as pdfium
import pytest

from kmp import office
from kmp_platform import pipeline
from samples.pipeline import run as runner

from .test_plugins import kind, make_ctx, plugin, records

ROOT = runner.REPO / "samples" / "all-formats"
TOPICS = {t["facts"][0]["file"]: t for t in json.loads((ROOT / "expected.json").read_text(encoding="utf-8"))["topics"]}
OWNER = {ext: name for name in runner.PLUGINS for m in [pipeline.load_package(runner.REPO / "plugins" / name)[0]]
         if m["stage"] == "extract" and name != "extract_render" for ext in m.get("formats", [])}  # 副檔名 -> 讀出內容的 Extract plugin。render 只轉圖
RASTER = {"png", "jpg", "jpeg", "webp", "tif", "tiff"}  # 文字要經過 OCR 才有
ext_of = lambda name: name.rsplit(".", 1)[1]


def text_layer(engine, data, media_type):
    """代替 OCR 服務的 /document：回傳單頁 PDF 的文字層。"""
    text = pdfium.PdfDocument(data)[0].get_textpage().get_text_range()
    return {"ocr": False, "items": [{"ref": "#/texts/0", "label": "text", "bbox": [0, 0, 1, 1], "text": text}]}


def test_one_file_for_each_supported_format():
    names = [p.name for p in ROOT.iterdir() if p.name not in ("expected.json", ".DS_Store")]
    assert sorted(map(ext_of, names)) == sorted(set(OWNER) - {"json"}) and set(names) == set(TOPICS)
    assert len({n.rsplit(".", 1)[0] for n in names}) == len(names)  # 檔名主體不同
    assert len({t["tool"] for t in TOPICS.values()}) == len(names)  # 每份檔寫不同的機台


@pytest.mark.parametrize("name", TOPICS)
def test_file_is_read_by_its_plugin(name):
    ext = ext_of(name)
    if ext in ("ppt", "xls") and not office.find():
        pytest.skip("需要 LibreOffice")
    manifest, module, cfg = plugin(OWNER[ext])
    ctx = make_ctx({"src": (ROOT / name).read_bytes()})
    ctx.ocr = SimpleNamespace(document=text_layer)
    source = {"id": "src", "type": "core/source@1", "version": {"rev": 1}, "payload": {"filename": name}}
    result = module.run(ctx, [source], [], cfg)  # 拒收時丟出 safety.Rejected
    recs = records(result, manifest, [source])
    assert not [c for c in result.checks if c.level != "info" and c.code != "legacy_recalculated"]
    if ext in RASTER | {"svg"}:
        assert len([r for r in recs if kind(r) == "picture"]) == (2 if ext == "tiff" else 1)
    if ext not in RASTER:
        text = json.dumps([r["payload"] for r in recs], ensure_ascii=False)
        assert TOPICS[name]["tool"] in text
        for fact in TOPICS[name]["facts"]:
            item = fact["text"].split(" 的", 1)[1].rsplit("為 ", 1)[0]
            assert item in text and f"{fact['value']:g}" in text and fact["unit"] in text, fact


def test_xlsm_has_a_vba_project():
    data = (ROOT / next(n for n in TOPICS if n.endswith(".xlsm"))).read_bytes()
    vba = zipfile.ZipFile(io.BytesIO(data)).read("xl/vbaProject.bin")
    assert len(vba) % 512 == 0  # CFB 由 512 位元組的 sector 組成。檔頭多了位元組時 LibreOffice 讀不到專案
    assert vba.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1") and "_VBA_PROJECT".encode("utf-16-le") in vba
