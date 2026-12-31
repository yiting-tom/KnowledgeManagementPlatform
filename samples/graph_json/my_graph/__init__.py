import json
from kmp.plugin import Draft, StageResult


def run(ctx, inputs, prev, cfg):
    out = []
    for src in inputs:  # 一筆是一份 JSON 檔
        data = ctx.blob.read(src["id"])
        graph = json.loads(data)
        key = {
            n["id"]: f"{n['type']}:{n['name']}"
            for n in graph["nodes"]}

        def support(where):  # 依據：檔案裡的哪個位置。page 必填
            return [{
                "id": src["id"],
                "rev": src["version"]["rev"],
                "locator": {"page": 1,
                            "kind": "document",
                            "label": where}}]

        for n in graph["nodes"]:
            out.append(Draft("core/graph.node@0", {
                "key": key[n["id"]],
                "kind": n["type"],
                "props": {"name": n["name"],
                          **n["properties"]},
            }, support(f"nodes/{n['id']}")))

        for i, e in enumerate(graph["edges"]):
            out.append(Draft("core/graph.edge@0", {
                "from": key[e["source"]],
                "to": key[e["target"]],
                "kind": e["relation"],
                "props": {},
            }, support(f"edges/{i}")))
    return StageResult(outputs=out)
