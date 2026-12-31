"""Head tasks and a non-destructive ComfyUI 0.4 reader."""
import hashlib
import json
import math
import re
from uuid import uuid4

FORMAT = "koiforge/head@1"
LEGACY = "koiforge/openagi@1"
MAX_BYTES = 8 * 1024 * 1024
ID = re.compile(r"[\w-]{1,96}")
RESERVED = {"__proto__", "prototype", "constructor"}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def decode(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError("工作流文件超过 8 MiB")
    obj = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(obj, dict) or not isinstance(obj.get("nodes"), list) or not isinstance(obj.get("links"), list):
        raise ValueError("仅支持头壳蓝图和 ComfyUI 0.4 工作流")
    return obj


def defaults(spec):
    return {name: pin["default"] for name, pin in spec["inputs"].items() if "default" in pin}


def convert(raw, name, catalog):
    obj = decode(raw)
    if obj.get("format") in (FORMAT, LEGACY):
        obj["format"] = FORMAT
        validate(obj, catalog)
        return obj
    bp = {"format": FORMAT, "id": uuid4().hex, "name": name.rsplit(".", 1)[0],
          "nodes": [], "links": [], "frames": [], "vars": [],
          "source": {"file": name, "sha256": digest(raw)}}
    old_nodes = {}
    try:
        for old in obj["nodes"]:
            kind = old["type"]
            if kind not in catalog:
                raise ValueError(f"未启用 {kind}，请检查项目节点选择")
            if old.get("mode", 0) != 0:
                raise ValueError("暂不支持静音或旁路节点，请先移除这些节点")
            spec = catalog[kind]
            data = defaults(spec)
            vals = old.get("widgets_values", [])
            if len(vals) > len(data) and not (kind == "LoadImage" and vals[1:] == ["image"]):
                raise ValueError(f"{kind} 的参数数量与已安装的版本不一致")
            if not isinstance(vals, list):
                raise ValueError("请使用 ComfyUI 0.4 工作流")
            data.update(zip(data, vals))
            x, y = old["pos"]
            old_nodes[old["id"]] = old
            width = min(390, max(194, old.get("size", [300])[0]))
            bp["nodes"].append({"type": kind, "id": str(old["id"]), "x": x, "y": y, "width": width,
                                "title": old.get("title") or spec["title"], "data": data})
        for uid, a, slot, b, to, _ in obj["links"]:
            if min(slot, to) < 0:
                raise ValueError("不支持的连线端口")
            dest = old_nodes[b]["inputs"][to]["name"]
            bp["links"].append({"id": str(uid), "from": {"node": str(a), "key": str(slot)},
                                "to": {"node": str(b), "key": dest}})
        for frame in obj.get("groups", []):
            x, y, w, h = frame["bounding"]
            bp["frames"].append(dict(id=uuid4().hex, x=x, y=y, w=w, h=h, title=frame["title"]))
    except (KeyError, IndexError, TypeError, AttributeError) as error:
        raise ValueError("无法识别的节点或连线，请使用 ComfyUI 0.4 工作流") from error
    validate(bp, catalog)
    space_rows(bp, catalog)
    return bp


def space_rows(bp, catalog):
    """Keep source columns and row order, reserving enough space for inline controls and previews."""
    boxes = []
    for n in sorted(bp["nodes"], key=lambda item: item["y"]):
        kind = n["type"]
        spec = catalog[kind]
        params = len(n["data"])
        rows = max(len(spec["outputs"]), len(spec["inputs"]) - params)
        height = 48 + (18 + 26 * rows if rows else 0)
        if params:
            height += 24 + 35 * min(params, 3) + (31 if params > 3 else 0)
        if kind == "KFFootwear":
            height += 50
        if kind in ("LoadImage", "PreviewImage", "SaveImage", "Preview3D", "PreviewAny"):
            height += 180 if kind not in ("Preview3D", "PreviewAny") else 120
        x, right = n["x"], n["x"] + n["width"]
        for left, edge, bottom in boxes:
            if left < right and x < edge:
                n["y"] = max(n["y"], bottom + 38)
        boxes.append((x, right, n["y"] + height))


def _identifier(s):
    return isinstance(s, str) and ID.fullmatch(s) and s not in RESERVED


def _number(x):
    return type(x) in (int, float) and -1e7 < x < 1e7


def check_value(name, pin, value):
    kind = pin["type"]
    if "choices" in pin:
        if value not in pin["choices"]:
            raise ValueError(f"{name} 的选项已失效，请重新选择")
    elif kind == "STRING":
        if not isinstance(value, str):
            raise ValueError(f"{name} 需要文本")
    elif kind == "BOOLEAN":
        if type(value) is not bool:
            raise ValueError(f"{name} 需要布尔值")
    elif kind in ("INT", "FLOAT"):
        if type(value) not in (int, float) or (kind == "INT" and type(value) is not int):
            raise ValueError(f"{name} 需要数值")
        if ((type(value) is float and not math.isfinite(value)) or value < pin.get("min", -math.inf)
                or value > pin.get("max", math.inf)):
            raise ValueError(f"{name} 超出范围")


def validate(bp, catalog, *, run=False, target=None):
    """Check topology even when saving a draft. Required values apply to the requested run only."""
    if not isinstance(bp, dict) or bp.get("format") not in (FORMAT, LEGACY) or not _identifier(bp.get("id")):
        raise ValueError("无效的头壳蓝图")
    nodes, links, frames = (bp.get(k) for k in ("nodes", "links", "frames"))
    if (not isinstance(nodes, list) or len(nodes) > 512 or not isinstance(links, list) or len(links) > 4096
            or not isinstance(frames, list) or len(frames) > 256 or not isinstance(bp.get("name"), str)):
        raise ValueError("蓝图格式不正确或超出节点上限")
    for f in frames:
        if (not isinstance(f, dict) or not isinstance(f.get("title"), str)
                or not all(_number(f.get(k)) for k in ("x", "y", "w", "h"))):
            raise ValueError("无效的分组")
    by_id = {}
    for n in nodes:
        if not isinstance(n, dict) or not _identifier(n.get("id")) or n["id"] in by_id:
            raise ValueError("无效或重复的节点 ID")
        kind = n.get("type")
        if not isinstance(kind, str) or kind not in catalog:
            raise ValueError(f"找不到节点 {kind}，请在项目详情中启用相应的节点包")
        if (not _number(n.get("x")) or not _number(n.get("y")) or not isinstance(n.get("title"), str)
                or not _number(n.get("width", 300)) or not 180 <= n.get("width", 300) <= 720):
            raise ValueError("节点坐标或名称无效")
        if not isinstance(n.get("data"), dict) or n["data"].keys() - defaults(catalog[kind]).keys():
            raise ValueError(f"{kind} 参数不匹配，请刷新节点列表")
        pins = n.get("pins", [])
        if not isinstance(pins, list) or any(not isinstance(k, str) or k not in catalog[kind]["inputs"]
                                            for k in pins):
            raise ValueError(f"{kind} 参数端口无效")
        by_id[n["id"]] = n

    ids, connected, outbound = set(), set(), set()
    parents = {i: [] for i in by_id}
    execs = {i: [] for i in by_id}
    for link in links:
        if not isinstance(link, dict) or not _identifier(link.get("id")) or link["id"] in ids:
            raise ValueError("连线编号无效或重复")
        ids.add(link["id"])
        try:
            src, dst = link["from"], link["to"]
            a, b = src["node"], dst["node"]
            source, dest = by_id[a]["type"], by_id[b]["type"]
            out, key = src["key"], dst["key"]
            if key == "exec":
                if (out not in ({"true", "false"} if source == "branch" else {"exec"}) or dest == "start"):
                    raise ValueError("执行端口不匹配")
                execs[a].append(b)
                continue
            if (b, key) in connected:
                raise ValueError("同一个输入只能有一条数据线")
            up = catalog[source]["outputs"][out]["type"]
            down = catalog[dest]["inputs"][key]["type"]
            if up != down and "*" not in (up, down):
                raise ValueError(f"类型不匹配，{up} 无法连接到 {down}")
            if dest == "LoadImage":
                raise ValueError("请在加载图像节点内选择项目图片")
            connected.add((b, key))
            outbound.add(a)
            parents[b].append(a)
        except (KeyError, TypeError) as exc:
            raise ValueError("连线指向不存在的节点或端口") from exc

    seen, visiting = set(), set()

    def visit(i, edges):
        if i in visiting:
            raise ValueError(f"检测到循环连接，请检查 {by_id[i]['title']}")
        if i not in seen:
            visiting.add(i)
            for dep in edges[i]:
                visit(dep, edges)
            visiting.remove(i)
            seen.add(i)

    if target is not None and (not isinstance(target, str) or target not in by_id):
        raise ValueError("找不到指定节点")
    starts = [i for i, n in by_id.items() if n["type"] == "start"]
    sinks = [i for i, n in by_id.items() if catalog[n["type"]]["sink"]]
    for graph in (parents, execs):
        seen.clear()
        for i in by_id:
            visit(i, graph)
    if not run:
        return
    seen.clear()
    if target:
        roots = [target]
    elif starts:
        for i in starts:
            visit(i, execs)
        roots = list(seen)
        if len(roots) == len(starts):
            raise ValueError("请从任务开始节点连出执行线")
        seen.clear()
    else:
        if any(execs.values()):
            raise ValueError("执行线需要先添加任务开始节点")
        roots = sinks or [i for i in by_id if i not in outbound]
    if not roots:
        raise ValueError("请先添加节点")
    for i in roots:
        visit(i, parents)
    for i in seen:
        n = by_id[i]
        for k, pin in catalog[n["type"]]["inputs"].items():
            if (i, k) in connected:
                continue
            label = f"{n['title']} · {k}"
            if "default" in pin:
                check_value(label, pin, n["data"].get(k, pin["default"]))
            elif pin["required"]:
                raise ValueError(label + " 需要连线")
    return roots, seen


def run_scope(bp, specs, names, target=None):
    """Keep the full graph for validation, but import only reachable packages."""
    _, seen = validate(bp, specs, run=True, target=target)
    kinds = {n["type"] for n in bp["nodes"] if n["id"] in seen}
    owners = {kind: specs[kind]["package"] for kind in kinds}
    packages = set(owners.values())
    deferred = {n["type"]: specs[n["type"]] for n in bp["nodes"]
                if n["type"] not in kinds and specs[n["type"]]["package"] != "KoiForge"}
    return dict(names=[name for name in names if name in packages], owners=owners, deferred=deferred)
