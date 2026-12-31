"""Create blank Head workflows without copying a user project."""
import json
import os
from pathlib import Path
import sys
from uuid import uuid4


def graph(name, types, edges):
    nodes = [dict(id=k, type=t, title=t, x=i*440, y=100, data={}) for i, (k,t) in enumerate(types.items())]
    links = [{"id": str(i), "from": dict(node=a, key=out), "to": dict(node=b, key=port)}
             for i, (a, out, b, port) in enumerate(edges)]
    return dict(format="koiforge/head@1", id=uuid4().hex, name=name, nodes=nodes, links=links, frames=[], vars={})


def templates(m0):
    from apps.launcher.backend import character_pilot as pilot, material_flow as mf, head_studio as h
    if m0:
        for i, part in enumerate(pilot.PARTS[:3]):
            name = f"01 分模块准备/{i:02d} {part}"
            bp = mf._clean(graph(name, *mf._structure(i)), i, name)
            pins = {node["id"]: node["data"] for node in bp["nodes"]}
            pins["source" if i else "1"].update(mode="离线制作与复用", batch="", max_requests=0)
            pins["save"]["模块"] = part
            if i == 2:
                pins["input"]["模块"] = pilot.PARTS[1]
            yield name + ".json", bp
        return
    for native, name in ((True, h.NATIVE), (False, h.head_source.BLUEPRINT)):
        types = {k:v for k,v in h.TYPES.items() if k in h._keep("full", native)}
        wires = {(a,b,p) for a,b,p in h.WIRES if a in types and b in types}
        if native:
            types.update({"3":"KF2Fit", "4":"KF2Texture"})
            wires.remove(("2","3","original"))
            wires.update({("2","3","ready"), ("3","4","fit")})
        bp = graph(name[:-5], types, [(a,"0",b,p) for a,b,p in sorted(wires)])
        pins = {node["id"]: node["data"] for node in bp["nodes"]}
        pins["9"]["target"] = h.STAGES["full"]
        pins["4"].update(quality="relaxed", iris_mode="自动")
        pins["6"]["art_mode"] = "自动"
        if not native:
            pins["3"].update(strength=1.5, jaw_guard=12.)
        h.scoped_graph(bp, "full", {"1": dict(selection="test", role_name="test")}, native)
        yield name, bp


def prepare(root, projects):
    from apps.launcher.backend import character_pilot as pilot
    engine = root / "runtime"
    exe = root / "python/python.exe"
    from blender_path import blender_path
    paths = {"KOI_HEAD_PYTHON": root / "native/python.exe", "BLENDER_EXE": blender_path(root)}
    if exe != Path(sys.executable) or not all(p.is_file() for p in paths.values()):
        raise ValueError("请使用便携目录内的启动脚本并核对运行组件")
    from portable_resources import configure
    configure(root)
    # Blender falls back to the desktop profile if the override directories do not exist.
    profile = pilot.store.safe(Path(os.environ["KOIFORGE_HEAD_HOME"]), ".koiforge", "blender")
    os.environ["BLENDER_USER_RESOURCES"] = str(profile)
    for name in ("config", "scripts", "extensions", "datafiles"):
        directory = pilot.store.safe(profile, name)
        directory.mkdir(parents=True, exist_ok=True)
        os.environ["BLENDER_USER_" + name.upper()] = str(directory)
    for key in ("PYTHONPATH", "PYTHONHOME", "NODE_OPTIONS", "ARK_API_KEY", "VIRTUAL_ENV"):
        os.environ.pop(key, None)
    os.environ.update({k:str(v) for k,v in paths.items()}, PATH=str(root)+os.pathsep+os.environ["PATH"],
                      PYTHONNOUSERSITE="1")
    for folder in map(Path, projects.values()):
        if not (folder / "project.toml").exists():
            with (folder / "project.toml").open("x", encoding="utf8") as f:
                f.write("name = " + json.dumps(folder.name, ensure_ascii=False))
        for name, bp in templates(folder.name == pilot.PROJECT):
            path = pilot.store.safe(folder, "blueprints", *name.split("/"))
            path.parent.mkdir(exist_ok=True)
            if not path.exists():
                with path.open("x", encoding="utf8") as f:
                    json.dump(bp, f, ensure_ascii=False)
    return dict(python=str(exe), runtime=str(engine), configured=True)
