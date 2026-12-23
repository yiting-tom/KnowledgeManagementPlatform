"""XML attack payloads against stdlib ElementTree (expat) and lxml. Synthetic only; no network."""
import sys, time, tracemalloc, xml.etree.ElementTree as ET, pyexpat
print("expat", pyexpat.EXPAT_VERSION, pyexpat.version_info)

LAUGHS = """<?xml version="1.0"?>
<!DOCTYPE svg [
<!ENTITY a "aaaaaaaaaa">
<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">
<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">
<!ENTITY d "&c;&c;&c;&c;&c;&c;&c;&c;&c;&c;">
<!ENTITY e "&d;&d;&d;&d;&d;&d;&d;&d;&d;&d;">
<!ENTITY f "&e;&e;&e;&e;&e;&e;&e;&e;&e;&e;">
<!ENTITY g "&f;&f;&f;&f;&f;&f;&f;&f;&f;&f;">
<!ENTITY h "&g;&g;&g;&g;&g;&g;&g;&g;&g;&g;">
]>
<svg xmlns="http://www.w3.org/2000/svg"><text>&h;</text></svg>"""
QUAD = '<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY x "' + "A" * 50000 + '">]><svg xmlns="http://www.w3.org/2000/svg"><text>' + "&x;" * 5000 + "</text></svg>"
XXE = """<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY ext SYSTEM "file:///etc/hosts">]>
<svg xmlns="http://www.w3.org/2000/svg"><text>&ext;</text></svg>"""
XXE_PARAM = """<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY % p SYSTEM "http://127.0.0.1:9/x.dtd"> %p;]>
<svg xmlns="http://www.w3.org/2000/svg"><text>hi</text></svg>"""
DTD_EXT = """<?xml version="1.0"?><!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">
<svg xmlns="http://www.w3.org/2000/svg"><text>ok</text></svg>"""
XINCLUDE = """<svg xmlns="http://www.w3.org/2000/svg" xmlns:xi="http://www.w3.org/2001/XInclude"><xi:include href="file:///etc/hosts" parse="text"/></svg>"""


def run(name, fn, data):
    tracemalloc.start(); t = time.time()
    try:
        r = fn(data)
        res = f"OK text_len={len(r) if r is not None else None}"
    except Exception as e:
        res = f"{type(e).__name__}: {str(e)[:80]}"
    dt = time.time() - t; peak = tracemalloc.get_traced_memory()[1]; tracemalloc.stop()
    print(f"  {name:10s} {res} | {dt:.2f}s peak={peak/1e6:.1f}MB")


def et(data):
    root = ET.fromstring(data)
    return "".join(root.itertext())


print("stdlib ElementTree:")
for n, d in [("laughs", LAUGHS), ("quadratic", QUAD), ("xxe", XXE), ("xxe_param", XXE_PARAM), ("dtd_ext", DTD_EXT), ("xinclude", XINCLUDE)]:
    run(n, et, d)

try:
    from lxml import etree
    print("lxml", etree.LXML_VERSION, "libxml2", etree.LIBXML_VERSION)

    def lx_default(data):
        return "".join(etree.fromstring(data.encode()).itertext())

    def lx_safe(data):
        p = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
        return "".join(etree.fromstring(data.encode(), p).itertext())
    print("lxml default parser:")
    for n, d in [("laughs", LAUGHS), ("quadratic", QUAD), ("xxe", XXE), ("xxe_param", XXE_PARAM), ("dtd_ext", DTD_EXT)]:
        run(n, lx_default, d)
    print("lxml resolve_entities=False no_network load_dtd=False:")
    for n, d in [("laughs", LAUGHS), ("quadratic", QUAD), ("xxe", XXE), ("xxe_param", XXE_PARAM)]:
        run(n, lx_safe, d)
except ImportError:
    print("lxml missing")

# Pre-scan rule from design A6: reject if b'<!DOCTYPE' or b'<!ENTITY' appears. Check encodings that hide it.
def prescan(b: bytes) -> bool:
    return b"<!DOCTYPE" in b or b"<!ENTITY" in b
u16 = LAUGHS.replace('<?xml version="1.0"?>', '<?xml version="1.0" encoding="UTF-16"?>').encode("utf-16")
print("prescan utf-8 laughs:", prescan(LAUGHS.encode()), " prescan utf-16 laughs:", prescan(u16))
run("et_utf16", lambda d: "".join(ET.fromstring(d).itertext()), u16)
lower = LAUGHS.replace("<!DOCTYPE", "<!doctype")
run("lowercase doctype (ET)", et, lower)
