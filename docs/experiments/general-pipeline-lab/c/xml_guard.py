"""Stdlib-only guard: reject DTD/entity declarations via pyexpat handlers (defusedxml approach), build ET tree."""
import sys, xml.etree.ElementTree as ET
from xml.parsers import expat
sys.path.insert(0, sys.argv[1]); import xml_lab as L

class Forbidden(ValueError): pass

def safe_fromstring(data):
    tb = ET.TreeBuilder()
    p = expat.ParserCreate(namespace_separator="}")
    def no(*a): raise Forbidden("dtd_or_entity")
    p.StartDoctypeDeclHandler = no
    p.EntityDeclHandler = no
    p.UnparsedEntityDeclHandler = no
    p.ExternalEntityRefHandler = no
    p.StartElementHandler = lambda tag, attrs: tb.start("{" + tag if "}" in tag else tag, attrs)
    p.EndElementHandler = lambda tag: tb.end("{" + tag if "}" in tag else tag)
    p.CharacterDataHandler = tb.data
    p.Parse(data, True); return tb.close()

print("\n=== guarded stdlib parser (pyexpat + TreeBuilder) ===")
ok = '<svg xmlns="http://www.w3.org/2000/svg"><text>hi</text></svg>'
for n, d in [("laughs", L.LAUGHS), ("quad", L.QUAD), ("xxe", L.XXE), ("xxe_param", L.XXE_PARAM), ("dtd_ext", L.DTD_EXT), ("utf16", L.u16), ("plain", ok)]:
    try: r = safe_fromstring(d); print(f"  {n:9s} parsed root={r.tag} text={''.join(r.itertext())!r}")
    except Exception as e: print(f"  {n:9s} {type(e).__name__}: {e}")
