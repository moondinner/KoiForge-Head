"""One fresh project interpreter per job. Run validated dependencies directly."""
import json
import os
from pathlib import Path
import re
import sys
import time
import traceback
from uuid import uuid4

import catalog
from head_context import MissingInput, Result
import native_media
from flows import check_value, defaults, validate
from scheduler import execute


def send(**event):
    print(json.dumps(event, ensure_ascii=False, allow_nan=False), file=channel, flush=True)


def report(value):
    if hasattr(value, "shape"):
        return f"{type(value).__name__} · {tuple(value.shape)}"
    if isinstance(value, (list, dict, tuple)):
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)[:24000]
    return str(value)[:24000]


class Host:
    def __init__(self, cfg):
        self.root = Path(cfg["project"])
        self.temp = Path(cfg["temp"])
        catalog.configure(self.root)
        self.specs, self.handlers, self.warnings = catalog.load(cfg["names"], cfg["images"])
        self.owners = cfg.get("owners")
        if self.owners is not None:
            for kind, package in self.owners.items():
                if self.specs.get(kind, {}).get("package") != package:
                    raise ValueError(f"{kind} 节点来源变化或加载失败，请刷新节点库")
            self.specs.update(cfg["deferred"])
        self.results = {}
        self.areas = {"input": self.root / "input", "output": self.root / "output", "temp": self.temp}

    def media(self, source):
        path = Path(source).resolve(strict=True)
        for area, base in self.areas.items():
            if path.is_relative_to(base) and path.is_file():
                if path.suffix.lower() in {".png", ".jpg", ".webp", ".jpeg", ".glb", ".gif", ".bmp"}:
                    return dict(area=area, name=path.relative_to(base).as_posix(),
                                kind="model" if path.suffix.lower() == ".glb" else "image")
        raise ValueError("预览资源必须来自当前项目")

    def model(self, file):
        if isinstance(file, str):
            return self.media(file)
        if file.format.lower() != "glb":
            raise ValueError("当前支持预览 GLB 模型")
        if file.is_disk_backed:
            return self.media(file.get_source())
        path = self.temp / (uuid4().hex + ".glb")
        file.save_to(str(path))
        return self.media(path)

    def invoke(self, node, inputs):
        kind = node["type"]
        spec = self.specs[kind]
        args = {**defaults(spec), **node["data"]}
        outputs, views = {}, []
        for key, (source, slot) in inputs.items():
            value = self.results[source][slot]
            if isinstance(value, MissingInput):
                if getattr(value, "message", None):
                    raise ValueError(value.message)
                self.results[node["id"]] = dict.fromkeys(spec["outputs"], value)
                return [], True
            if kind in self.handlers:
                source_type = self.specs[self.kinds[source]]["outputs"][slot]["type"]
                value = native_media.copy_input(value, source_type)
            args[key] = value
        for key, value in args.items():
            pin = spec["inputs"][key]
            if "default" in pin:
                check_value(key, pin, value)
        if kind in ("int", "float", "bool", "string"):
            result = (args["value"],)
        elif kind == "branch":
            self.results[node["id"]] = {"bool": bool(args["condition"])}
            return [dict(kind="text", text="是" if args["condition"] else "否")], False
        elif kind == "PreviewAny":
            result = ()
            views.append(dict(kind="text", text=report(args["source"])))
        elif kind == "Preview3D":
            result = ()
            views.append(self.model(args["model_file"]))
        elif kind == "LoadImage":
            path = self.areas["input"] / args["image"]
            item = self.media(path)
            if item["area"] != "input":
                raise ValueError("输入图片不在本项目")
            views.append(item)
            result = native_media.load(path, args["image"])
        elif kind in ("PreviewImage", "SaveImage"):
            preview = kind == "PreviewImage"
            prefix = "preview-" + uuid4().hex if preview else args["filename_prefix"]
            if not re.fullmatch(r"[\w .-]{1,90}", prefix):
                raise ValueError("请输入文件名前缀，不能包含目录")
            folder = self.temp if preview else self.areas["output"]
            paths = native_media.save(args["images"], folder, prefix, preview)
            views.extend(self.media(path) for path in paths[:32])
            result = (args["images"],)
        else:
            result = self.handlers[kind](**args)
            if isinstance(result, Result):
                if result.preview is not None:
                    paths = native_media.save(result.preview, self.temp, uuid4().hex, True)
                    views.extend(self.media(path) for path in paths[:32])
                if result.text:
                    views.append(dict(kind="text", text=report(result.text)))
                result = result.values
        if not isinstance(result, (tuple, list)) or len(result) != len(spec["outputs"]):
            raise ValueError(f"{kind} 返回的端口数与节点声明不一致")
        for index, val in enumerate(result):
            slot = str(index)
            outputs[slot] = val
            port = spec["outputs"][slot]
            if port["type"] == "STRING" and isinstance(val, str) and val.strip():
                views.append(dict(kind="text", text=report(val)))
            if port["type"] == "FILE_3D_GLB" and not isinstance(val, MissingInput):
                views.append(self.model(val))
        self.results[node["id"]] = outputs
        return views, False

    def run(self, cfg):
        bp, target = cfg["blueprint"], cfg.get("target")
        roots, reachable = validate(bp, self.specs, run=True, target=target)
        nodes = {n["id"]: n for n in bp["nodes"]}
        self.kinds = {key: n["type"] for key, n in nodes.items()}
        if self.owners is not None and any(self.kinds[i] not in self.owners for i in reachable):
            raise ValueError("节点依赖发生变化，请刷新节点库")
        send(event="plan", total=sum(nodes[i]["type"] != "start" for i in reachable))
        execute(self, nodes, bp["links"], roots, target, send)


if __name__ == "__main__":
    # Redirect the descriptor too, so subprocesses and native modules cannot corrupt the protocol.
    channel = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    try:
        config = json.load(sys.stdin)
        host = Host(config)
        if "blueprint" in config:
            host.run(config)
        else:
            send(event="catalog", nodes=host.specs, warnings=host.warnings)
    except Exception as error:
        traceback.print_exc()
        send(event="error", message=str(error)[:3000] or type(error).__name__)
        sys.exit(1)
