"""不用平台，在自己的電腦先看 plugin 交出什麼。用法：python try_local.py [graph.json]"""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from my_graph import run  # noqa: E402

data = Path(sys.argv[1] if len(sys.argv) > 1 else HERE / "graph.json").read_bytes()
source = {"id": "v_test", "version": {"rev": 1}, "payload": {"filename": "graph.json"}}
out = run(NS(blob=NS(read=lambda _: data)), [source], [], {}).outputs
nodes = {d.payload["key"] for d in out if d.type == "core/graph.node@0"}
for d in out:
    print(d.type, d.payload)
assert out, "沒有輸出"
for d in out:
    for end in ("from", "to") if d.type == "core/graph.edge@0" else ():
        assert d.payload[end] in nodes, f"線的一端沒有點：{d.payload[end]}"
print(f"{len(out)} 筆，線的兩端都有點")
