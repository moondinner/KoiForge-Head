"""Local character pilot. The selection is mutable, snapshots and releases are immutable."""
import importlib.util
import os
import re
import shutil
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

# Import the same stdlib-only readers as the worker, without loading ComfyUI.
def _shared(name):
    path = Path(__file__).resolve().parents[3] / "integrations/head/koiforge_m0_upload" / (name + ".py")
    spec = importlib.util.spec_from_file_location("m0_" + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


store = _shared("asset_store")
rules = _shared("pilot")
PARTS = store.PARTS
HEAD_PARTS = PARTS[:3]
HEAD_CODES = ("00", "01", "02")
ROLE = "示例角色"
PROJECT = "M0 角色子素材制作与准备"
DEFAULT = "默认造型"
BASE = "/api/character-pilot"
DISPLAY_LABELS = {
    **rules.LABELS, "comboSettings": "融合参数", "eyeStrip": "眼部裁片",
    "earDraft": "侧耳草稿", "lidDraftL": "左下眼睑草稿", "lidDraftR": "右下眼睑草稿",
    "hairFile": "发型模型", "topBlend": "上装模型", "skirtBlend": "下装模型",
    "garment.guide": "服装参考参数", "shoe.crop": "鞋子裁切范围", "sock.crop": "袜子裁切范围",
}
for prefix, title in (("bodyQuad", "身体"), ("hair", "头发"), ("top", "上装"), ("bottom", "下装")):
    for side, direction in (("front", "正面"), ("back", "背面"), ("left", "左侧"), ("right", "右侧")):
        if prefix == "bodyQuad":
            DISPLAY_LABELS[f"{prefix}.{side}"] = title + direction
        else:
            DISPLAY_LABELS[f"{prefix}.quad.{side}"] = title + "灰模 · " + direction
            DISPLAY_LABELS[f"{prefix}.color.{side}"] = title + "彩色 · " + direction
USES = ((), ("原图",), ("原图", "光头分区"), ("原图",), ("原图",),
        ("原图", "身体"), ("原图", "身体"), ("原图",))
CAPS = (0, 2, 4, 1, 2, 2, 2, 0)
UPLOADS = (("正面头像", "全身 T-Pose"), ("成品光头", "五官分区", "V2 参考图"),
           ("单虹膜", "双眼校准", "侧耳", "左下眼睑", "右下眼睑", "闭眼图"), ("全身四视图",),
           ("灰模四视图", "彩色四视图"), ("灰模四视图", "彩色四视图"), ("灰模四视图", "彩色四视图"), ("鞋子", "袜子"))


class Edit(BaseModel):
    id: str
    look: str
    revision: str


class Select(Edit):
    part: str
    version: str


class Clone(Edit):
    name: str


class Open(BaseModel):
    id: str
    part: str = ""
    version: str = ""
    delivery: str = ""


class Context(BaseModel):
    project: str
    pilot: str
    look: str
    part: str
    revision: str


class Preflight(Context):
    blueprint: dict


def releases(home, identity, workspace=None):
    root = store.release_root(home, identity, workspace)
    for folder in root.glob("*"):
        if re.fullmatch("[0-9a-f]{16}", folder.name):
            data = store.read(store.safe(root, folder.name, "release.json"))
            signed = {k: v for k, v in data.items() if k not in ("created", "id", "digest")}
            digest = store.fingerprint(signed)
            if (digest != data.get("digest") or digest[:16] != folder.name or data.get("id") != folder.name
                    or data.get("character_id") != identity):
                raise ValueError("发布清单已变化 " + folder.name)
            yield {key: data[key] for key in ("created", "id", "parts", "look")}


def looks(home, identity):
    result = {DEFAULT: dict(id="default", name=DEFAULT, character_id=identity, parts={}, serial=0)}
    root = store.safe(home, "materials", "looks")
    for folder in root.glob("*"):
        if folder.name != "default" and not re.fullmatch("[a-f0-9]{32}", folder.name):
            continue
        path = store.safe(root, folder.name, "selection.json")
        if not path.is_file():
            raise ValueError("造型选择表缺失，请检查 " + str(path))
        data = store.read(path)
        name = data["name"]
        if (data.get("character_id") != identity or data.get("id") != folder.name
                or (folder.name == "default") != (name == DEFAULT) or (name != DEFAULT and name in result)
                or not isinstance(data.get("parts"), dict) or any(
                    k not in PARTS or not isinstance(v, str) or not store.VERSION.fullmatch(v)
                    for k, v in data["parts"].items())):
            raise ValueError("造型身份或版本记录无效")
        portrait = data.get("head_parts", {})
        if not isinstance(portrait, dict) or any(
                k not in HEAD_PARTS or not isinstance(v, str) or not re.fullmatch(r"h[0-9]{3,}", v)
                for k, v in portrait.items()):
            raise ValueError("头像版造型记录无效")
        result[name] = data
    return result


def active_parts(look, head_only):
    """Preserve Studio's complete selection when Head uses a portrait-only look."""
    if head_only and "head_parts" in look:
        return {**{k: v for k, v in look["parts"].items() if k not in HEAD_PARTS}, **look["head_parts"]}
    return look["parts"]


def save_look(home, data):
    root = store.safe(home, "materials", "looks")
    root.mkdir(parents=True, exist_ok=True)
    folder = store.safe(root, data["id"])
    target = store.safe(folder, "selection.json")
    with TemporaryDirectory(dir=root) as temp:
        stage = Path(temp) / "look"
        stage.mkdir()
        src = stage / "selection.json"
        store.write(src, dict(data, serial=data.get("serial", 0) + 1, schema="m0-selection/1"))
        if folder.exists():
            src.replace(target)
        else:
            stage.rename(folder)


@contextmanager
def _edit_look(lib):
    """Serialize the final revision check and atomic rename across both applications."""
    lock = store.safe(lib.home, ".look-write")
    try:
        lock.mkdir()
    except FileExistsError:
        raise HTTPException(409, "角色造型正在保存，请刷新后重试") from None
    try:
        latest = looks(lib.home, lib.identity)
        if (store.character(lib.home)["id"] != lib.identity
                or store.fingerprint(latest.get(lib.look["name"])) != lib.revision):
            raise HTTPException(409, "造型选择已更新，请刷新后重试")
        yield latest
    finally:
        lock.rmdir()


def registry(workspace):
    """Check identities separately so one invalid folder cannot hide the others."""
    roles, issues, repeated = {}, [], set()
    try:
        root = store.character_root(workspace)
        if not root.exists():
            return roles, issues
        if store.read(store.safe(workspace, ".koiforge", "workspace.json")).get("version") != 2:
            raise ValueError()
        folders = sorted(root.iterdir())
    except (OSError, ValueError):
        return {}, ["无法读取角色库，请核对工作区版本和角色目录。"]
    for folder in folders:
        try:
            manifest = store.safe(root, folder.name, "character.json")
            if not manifest.is_file():
                continue
            meta = store.read(manifest)
            identity = meta.get("id")
            if (folder.name != meta.get("name") or not isinstance(identity, str)
                    or not re.fullmatch("[0-9a-f]{32}", identity)
                    or not isinstance(meta.get("materials"), list)):
                raise ValueError()
            if identity in roles or identity in repeated:
                repeated.add(identity)
                roles.pop(identity, None)
                issues.append(f"「{folder.name}」与其他角色 ID 重复，已隐藏相关角色。")
                continue
            roles[identity] = meta
        except (OSError, ValueError):
            issues.append(f"无法读取「{folder.name}」，请核对角色目录与登记。")
    return roles, issues


def locate(workspace, identity=None, *, roles=None):
    # A missing ID is the original /?view=characters compatibility entry.
    if roles is None:
        roles, _ = registry(workspace)
    if identity is None:
        identity = next((key for key, m in roles.items() if m["name"] == ROLE), None)
        if not identity:
            raise HTTPException(404, "当前工作区尚未登记示例角色试点")
    record = roles.get(identity)
    if not record or not isinstance(record.get("pilot"), dict):
        raise HTTPException(409, "角色未启用素材管理或工作区已切换，请刷新")
    project = store.safe(workspace, "projects", PROJECT)
    home = store.pilot_home(project, record["name"])
    if not home:
        raise HTTPException(409, "角色已变化，请刷新")
    meta = store.character(home)
    if identity != meta["id"]:
        raise HTTPException(409, "角色或工作区已切换，请刷新")
    return project, home, meta


class Library:
    def __init__(self, workspace, look=DEFAULT, identity=None, revision=None):
        self.project, self.home, meta = locate(workspace, identity)
        self.key = meta["pilot"]["project_id"]
        self.identity = meta["id"]
        self.role = meta["name"]
        self.looks = looks(self.home, self.identity)
        if look not in self.looks:
            raise HTTPException(409, "当前造型已变化，请刷新")
        self.look = self.looks[look]
        self.head_only = store.head_workspace(workspace)
        self.parts = active_parts(self.look, self.head_only)
        self.revision = store.fingerprint(self.look)
        if revision is not None and revision != self.revision:
            raise HTTPException(409, "造型选择已更新，请返回角色资产页刷新后重试")
        # Preserve all pins in self.parts when writing the shared selection,
        # without opening unrelated module files in the head application.
        self.entries = {name: {} for name in (HEAD_PARTS if self.head_only else PARTS)}
        self.broken = {}
        for name, entries in self.entries.items():
            pattern = store.HEAD_VERSION if self.head_only else store.VERSION
            paths = (p for p in store.version_root(self.home, name).glob("*") if pattern.fullmatch(p.name))
            for path in sorted(paths, key=lambda p: int(p.name[1:]), reverse=True):
                try:
                    entries[path.name] = store.load(self.home, name, path.name)
                except (OSError, ValueError, KeyError, TypeError) as e:
                    self.broken[name, path.name] = f"{name} {path.name} 校验失败，请检查文件（{e}）"
            if self.head_only:
                self.entries[name] = dict(sorted(entries.items(), key=lambda row: row[1]["created"], reverse=True))
        self.selected = {k: self.entries[k][v] for k, v in self.parts.items() if v in self.entries.get(k, {})}
        self.history = sorted(releases(self.home, self.identity, workspace), key=lambda item: item["created"], reverse=True)

    def verify(self):
        for name, version in self.parts.items():
            if name not in self.selected:
                raise ValueError(f"{name} {version} 已损坏或缺失，请改选版本")
        rules.check(self.selected)

    def blocked(self, n):
        if not n:
            return ""
        if n == 2 and "光头分区" not in self.selected:
            return "请先完成并采用 01 的成品光头与五官分区"
        if "原图" not in self.selected:
            return "请先在 00 采用正面头像" if self.head_only else "请先在 00 采用头像与全身图"
        upstream = self.selected.get("光头分区" if n == 2 else "身体")
        if n in (2, 5, 6) and upstream:
            return rules.missing(upstream) or rules.conflict(upstream, self.selected)
        if n in (5, 6) and "身体" in self.parts and not upstream:
            return "已采用的身体版本不可读"
        return ""

    def release_block(self):
        if "原图" not in self.parts or len(self.parts) < 2:
            return "请先采用原图和至少一个完整模块"
        try:
            self.verify()
        except ValueError as error:
            return str(error)
        return ""

    def resume(self):
        if "原图" in self.selected:
            for info in self.entries["光头分区"].values():
                if not rules.conflict(info, self.selected):
                    return info["version"] if rules.missing(info) else "关闭"
        return "关闭"

    def version(self, item):
        name, number = item["part"], item["version"]
        files = []
        for slot in item["outputs"]:
            f = item["files"][slot]
            query = urlencode(dict(id=self.identity, part=name, version=number, slot=slot, digest=f["sha256"]))
            preview = BASE + "/image?" + query if Path(f["source"]).suffix.lower() in (
                ".png", ".jpg", ".jpeg", ".webp") else None
            source = "付费生成 · 已核对回执" if f.get("recipe_ids") else f["method"]
            files.append(dict(slot=slot, label=DISPLAY_LABELS.get(slot, slot), source=source, bytes=f["size"],
                              hash=f["sha256"], preview=preview))
        missing = rules.missing(item)
        reason = missing or rules.conflict(item, self.selected)
        status = "制作中" if missing else "待复核" if reason else "可采用"
        notes = list(dict.fromkeys(item["notes"]))
        uses = [key + " " + value for key, value in item["module_refs"].items()]
        if name in ("上装", "下装") and "身体" not in item["module_refs"]:
            uses.append("本地标点")
        used = [f"{k} {v}" for k, versions in self.entries.items() for v, other in versions.items()
                if other["module_refs"].get(name) == number]
        used += [f"造型 · {k}" for k, data in self.looks.items()
                 if active_parts(data, self.head_only).get(name) == number]
        used += ["发布 · " + row["id"] for row in self.history if row["parts"].get(name) == number]
        return dict(version=number, status=status, eligible=not reason, reason=reason, files=files,
                    path=str(store.version_root(self.home, name) / number), notes=notes, uses=uses, usedBy=used)

    def url(self, code):
        return "/studio/?" + urlencode(dict(project=self.key, pilot=self.identity, look=self.look["name"],
                                           part=code, revision=self.revision))

    def module(self, n, name):
        options = [self.version(info) for info in self.entries[name].values()]
        adopted = self.parts.get(name)
        active = next((v for v in options if v["version"] == adopted), None)
        blocked = self.blocked(n)
        status = "等待上游" if blocked else "未制作"
        hint = blocked or "可上传已有素材，运行时只补缺项"
        if n in (5, 6) and not blocked and "身体" not in self.parts:
            hint = "没有采用身体，将在本地估算标点，结果须复核"
        if options:
            v = active or options[0]
            status = ("已采用" if v["eligible"] else "待复核") if active else v["status"]
            hint = v["reason"] or ("当前造型使用 " + adopted if active else "请查看素材，确认后采用此版本")
            if blocked and not active:
                hint += "。" + blocked
        if adopted and not active:
            status, hint = "异常", "已采用版本不可用，请核对文件或改选版本"
        if not options and any(k == name for k, _ in self.broken):
            status, hint = "异常", "版本文件校验失败，请查看待处理事项"
        code = f"{n:02d}"
        action = "继续制作" if n == 1 and self.resume() != "关闭" else "打开工作流"
        uses = []
        for key in USES[n]:
            if key in self.parts:
                uses.append(key + " " + self.parts[key])
            else:
                uses.append("本地标点" if key == "身体" else key + "（待采用）")
        used = [PARTS[i] for i, deps in enumerate(USES) if name in deps and PARTS[i] in self.entries]
        return dict(code=code, name=name, adopted=adopted, status=status, hint=hint, action=action,
                    url=None if blocked else self.url(code), versions=options, uses=uses, usedBy=used,
                    requests=0 if blocked else self.remaining(self.budget(n)))

    def correction(self):
        head = self.selected.get("光头分区")
        if not head:
            return None
        for name, look in self.looks.items():
            hint = look.get("correction")
            if not isinstance(hint, dict) or hint.get("source") != head["digest"]:
                continue
            parts = active_parts(look, self.head_only)
            target = self.entries["光头分区"].get(parts.get("光头分区"))
            features = self.entries["五官"].get(parts.get("五官"))
            if (target and features and target["digest"] == hint.get("target")
                    and features["digest"] == hint.get("features")
                    and parts.get("原图") == self.parts.get("原图") and isinstance(hint.get("note"), str)):
                return dict(look=name, note=hint["note"])
        return None

    def payload(self, *, head_only=False):
        head_only = head_only or self.head_only
        modules = [self.module(i, name) for i, name in enumerate(HEAD_PARTS if head_only else PARTS)]
        issues = list(self.broken.values())
        issues += [m["name"] + " · " + m["hint"] for m in modules if m["status"] in
                   ("异常", "待复核", "制作中", "可采用") or m["code"] == "02" and m["status"] == "等待上游"]
        objects = [f for entries in self.entries.values() for info in entries.values() for f in info["files"].values()]
        hashes = {f["sha256"]: f["size"] for f in objects}
        total = sum(hashes.values())
        blocked = "制作头壳时自动发布头部素材" if head_only else self.release_block()
        return dict(id=self.identity, role=self.role, look=self.look["name"], looks=list(self.looks),
                      revision=self.revision, modules=modules, issues=issues, correction=self.correction(),
                      files=len(hashes), bytes=total,
                    sharedBytes=sum(f["size"] for f in objects) - total, folder=str(self.home),
                    releases=self.history, releaseUrl=None if blocked else self.url("09"),
                    releaseReason=blocked or ("仅打包所选模块，缺光头分区，K0 暂不能拟合" if "光头分区" not in self.parts
                                               else "发布将固定已采用版本，未选模块会跳过"))

    def budget(self, n):
        offline = dict(mode="离线制作与复用", batch="", max_requests=0)
        if (self.role != ROLE or not CAPS[n] or self.look["name"] != DEFAULT
                or self.parts.get("原图") != "v001"):
            return offline
        # Only restore the original pilot's own configured batch. Never inherit another look's budget.
        path = store.safe(self.project, "blueprints", "01 分模块准备", f"{n:02d} {PARTS[n]}.json")
        if path.is_file():
            data = next((node["data"] for node in store.read(path)["nodes"] if node["id"] == "source"), {})
            if (data.get("角色") == self.role and data.get("mode") == "付费补齐缺图"
                    and data.get("batch", "").startswith(self.role + "-")
                    and 0 < data.get("max_requests", 0) <= CAPS[n]):
                return {k: data[k] for k in offline}
        return offline

    def remaining(self, settings):
        cap = settings["max_requests"]
        if not cap:
            return 0
        batch = store.fingerprint([self.role, settings["batch"].strip()])
        root = store.safe(self.project, "output", "character-materials", "_requests", batch)
        return sum(not store.safe(root, f"{i}.request").exists() for i in range(cap))

    def original_images(self):
        info = (self.selected.get("原图") if "原图" in self.parts
                else next(iter(self.entries["原图"].values()), None))
        # The shared template may contain another character's filenames.
        result = dict.fromkeys(UPLOADS[0], "")
        if info:
            root = store.safe(self.project, "input")
            for file in root.glob("*"):
                if file.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
                    continue
                src = store.safe(root, file.name)
                for key in (("face",) if self.head_only else ("face", "body")):
                    item = info["files"][key]
                    if src.is_file() and src.stat().st_size == item["size"] and store.sha(src) == item["sha256"]:
                        result[rules.LABELS[key]] = src.name
                if all(result[label] for label in self.upload_labels(0)):
                    break
        return result

    def upload_labels(self, n):
        return UPLOADS[0][:1] if self.head_only and n == 0 else UPLOADS[n]

    def workflow(self, ctx):
        if ctx.project != self.key or not re.fullmatch("0[0-79]", ctx.part):
            raise ValueError("无效的角色工作流")
        n = int(ctx.part)
        blocked = self.release_block() if n == 9 else self.blocked(n)
        if blocked:
            raise HTTPException(409, blocked)
        name = "汇总打包" if n == 9 else PARTS[n]
        subtitle = ""
        patch = {}
        if n == 9:
            pins = {k: self.parts.get(k, "跳过") for k in PARTS[1:]}
            patch["merge"] = dict(角色=self.role, 原图版本=self.parts["原图"], 造型=self.look["name"], **pins)
            patch["extra"] = dict(角色="跟随发布角色", 项目文件="不另选文件", 更多文件="", 包含角色手动放入目录=False)
            subtitle = "、".join(f"{k} {v}" for k, v in self.parts.items())
        elif n == 0:
            patch["1"] = dict(character="使用新角色双图", new_name=self.role, include_history=False,
                              **self.budget(n), **self.original_images())
            subtitle = "核对正面头像后另存新版本" if self.head_only else "核对双图后另存新版本"
        else:
            patch["source"] = dict(角色=self.role, 原图版本=self.parts["原图"], **self.budget(n))
            subtitle = "原图 " + self.parts["原图"]
            if n == 1:
                resume = self.resume()
                patch["2"] = {"续作版本": resume}
                if resume != "关闭":
                    subtitle += " · 续作 " + resume
            if n in (2, 5, 6):
                key = "光头分区" if n == 2 else "身体"
                version = self.parts.get(key, "本地标点")
                patch["input"] = dict(模块=key, 版本=version)
                subtitle += f" · {key} {version}"
        if n != 9:
            patch["save"] = {"模块": name}
        return dict(file=f"01 分模块准备/{ctx.part} {name}.json", role=self.role, look=self.look["name"],
                    subtitle=subtitle, patch=patch)

    def preflight(self, ctx):
        plan = self.workflow(ctx)
        n = int(ctx.part)
        nodes = {node["id"]: node["data"] for node in ctx.blueprint.get("nodes", [])}
        for node, data in plan["patch"].items():
            if node not in nodes:
                raise ValueError("角色工作流缺少必要节点 " + node)
            if node == "extra":
                if nodes[node].get("角色") not in (data["角色"], self.role):
                    raise ValueError("手动素材与发布角色不匹配")
                continue
            for k, v in data.items():
                if k in ("mode", "batch", "max_requests", *UPLOADS[0]):
                    continue
                if nodes[node].get(k) != v:
                    raise ValueError(k + "已更改，请返回角色页选择对应上游版本")
        lines = [f"{self.role} · {self.look['name']} · {ctx.part}", plan["subtitle"]]
        if n == 9:
            lines.append("将发布所选固定版本并打包，跳过未采用模块。不会调用模型。")
            return dict(summary="\n".join(lines), missing=[], paid=0, reused=[])
        work = nodes.get(str(n + 1), {})
        labels = self.upload_labels(n)
        uploads = [label for label in labels if work.get(label)
                   or (label == "V2 参考图" and nodes.get("21", {}).get(label))]
        if n == 0 and self.head_only and (not uploads or work.get("全身 T-Pose")):
            raise ValueError("请只选择正面头像")
        if n == 0 and not self.head_only and len(uploads) != 2:
            raise ValueError("请选择头像和全身 T-Pose 双图")
        if uploads:
            lines.append("直接使用 " + "、".join(uploads))
        reused, remaining = [], 0
        pending = [label for label in labels if label not in uploads]
        if n == 1:
            files = self.entries["光头分区"].get(self.resume(), {}).get("files", {})
            if "五官分区" in uploads and "成品光头" not in uploads and "baldBase" in files and "bald" not in files:
                raise ValueError("基础光头只能用于融合。请一并上传成品光头，或移除单独上传的分区图后续作。")
            if "成品光头" in uploads or "五官分区" in uploads or "bald" in files or "mask" in files:
                pending = [rules.LABELS[k] for k in ("bald", "mask") if rules.LABELS[k] not in uploads
                           and (k not in files or k == "mask" and "成品光头" in uploads)]
                reused = [rules.LABELS[k] for k in ("bald", "mask")
                          if rules.LABELS[k] not in uploads and rules.LABELS[k] not in pending]
                if reused:
                    lines.append("复用已有" + "、".join(reused))
            else:
                steps = [k for k in ("baldBase", "maskBase", "baldV2") if rules.LABELS[k] not in uploads]
                reused = [rules.LABELS[k] for k in steps if k in files]
                if reused:
                    lines.append("复用已有" + "、".join(reused))
                pending = [rules.LABELS[k] for k in steps if k not in files]
        elif n == 2:
            pending = [k for k in pending if k not in ("单虹膜", "双眼校准", "闭眼图")]
            if not {"单虹膜", "双眼校准"}.intersection(uploads):
                pending.append(work.get("iris_type", "单虹膜"))
            if work.get("prepare_closed") and "闭眼图" not in uploads:
                pending.append("闭眼图")
        elif n in (4, 5, 6) and not work.get("include", True):
            pending = []
        if pending:
            lines.append(("本地裁切 " if n == 7 else "待补 ") + "、".join(pending))
        settings = nodes["source" if n else "1"]
        if settings.get("mode") == "付费补齐缺图":
            cap = settings.get("max_requests")
            batch = settings.get("batch", "").strip()
            if not batch or not isinstance(cap, int) or not 1 <= cap <= 24 or not CAPS[n]:
                raise ValueError("请核对当前模块的付费批次和请求上限")
            remaining = min(len(pending), self.remaining(settings))
            lines.append(f"仅补缺项 · 批次 {batch} · 本次最多 {remaining} 次付费请求（批次上限 {cap} 次）")
        else:
            lines.append("离线制作与复用 · 0 次付费请求")
        return dict(summary="\n".join(lines), missing=pending, paid=remaining, reused=reused)

    def export(self):
        self.verify()
        if not self.parts:
            raise ValueError("请先采用要导出的版本")
        root = delivery_root(self.home)
        root.mkdir(parents=True, exist_ok=True)
        num = max((int(p.name[1:]) for p in root.glob("v*") if store.VERSION.fullmatch(p.name)), default=0)
        dest = store.safe(root, f"v{num+1:03d}")
        with TemporaryDirectory(dir=root) as temp:
            stage = Path(temp) / "package"
            (stage / "assets").mkdir(parents=True)
            files = {}
            for info in self.selected.values():
                for key, item in info["files"].items():
                    if key in files:
                        continue
                    src = Path(item["source"])
                    target = stage / "assets" / (key + src.suffix.lower())
                    shutil.copyfile(src, target)
                    if store.sha(target) != item["sha256"]:
                        raise ValueError("导出校验失败 " + key)
                    files[key] = dict(file=target.relative_to(stage).as_posix(), sha256=item["sha256"],
                                      parents=item["parents"], method=item["method"])
            versions = {k: dict(id=v["version_id"], digest=v["digest"]) for k, v in self.selected.items()}
            info = dict(schema="m0-delivery/1", id=uuid4().hex, name=self.role + " · " + self.look["name"],
                        role=self.role, character_id=self.identity, look=self.look["name"], parts=self.parts,
                        versions=versions, omitted=[k for k in PARTS if k not in self.parts],
                        created=datetime.now(timezone.utc).isoformat(), files=files)
            store.write(stage / "manifest.json", dict(info, digest=store.fingerprint(info)))
            package = [dict(path=p.relative_to(stage).as_posix(), size=p.stat().st_size, sha256=store.sha(p))
                       for p in sorted(stage.rglob("*")) if p.is_file()]
            store.write(stage / "package.json", dict(role=self.role, m0=None, files=package))
            stage.rename(dest)
        return dict(delivery=dest.name, path=str(dest))


def delivery_root(home):
    return store.safe(home.parents[1], "exports", home.name, "角色子素材")


def install(lab, *, head_only=False):
    from . import head_studio, material_studio
    tasks = {}
    lab.app.state.role_tasks = tasks
    material_studio.install(lab, tasks, head_only=head_only)
    head_studio.install(lab, tasks)
    if not head_only:
        from . import body_studio, parts_studio, studio_delivery
        body_studio.install(lab, tasks)
        parts_studio.install(lab, tasks)
        studio_delivery.install(lab, tasks)
    app = lab.app

    def check_module(part):
        if head_only and part not in HEAD_PARTS:
            raise HTTPException(403, "头壳程序仅提供原图、光头分区和五官素材")

    def check_workflow(part):
        if head_only and part not in HEAD_CODES and not part.startswith("K0-"):
            raise HTTPException(403, "头壳程序不提供此工作流")

    @app.get(BASE)
    def overview(look: str = DEFAULT, id: str | None = None):
        with lab.lock:
            return Library(lab.home, look, id).payload(head_only=head_only)

    @app.get(BASE + "/image")
    def image(id: str, part: str, version: str, slot: str, digest: str):
        check_module(part)
        with lab.lock:
            _, home, _ = locate(lab.home, id)
            data = store.load(home, part, version)
            if slot not in data["outputs"]:
                raise HTTPException(404, "未登记的素材")
            item = data["files"][slot]
            path = Path(item["source"])
            if item["sha256"] != digest or path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
                raise HTTPException(404, "无可用预览")
            return FileResponse(path, headers={"X-Content-Type-Options": "nosniff"})

    @app.post(BASE + "/open")
    def open_folder(req: Open):
        if head_only and req.delivery:
            raise HTTPException(403, "头壳程序不提供角色素材包")
        if req.part:
            check_module(req.part)
        with lab.lock:
            _, home, _ = locate(lab.home, req.id)
            dest = home
            if req.delivery:
                if not store.VERSION.fullmatch(req.delivery):
                    raise ValueError("导出版本无效")
                dest = store.safe(delivery_root(home), req.delivery)
                info = store.read(store.safe(dest, "manifest.json"))
                if (info.get("character_id") != req.id or info.get("role") != home.name
                        or info.get("schema") != "m0-delivery/1"):
                    raise ValueError("导出记录与当前角色不匹配")
            elif req.part or req.version:
                store.load(home, req.part, req.version)
                dest = store.safe(store.version_root(home, req.part), req.version)
            os.startfile(str(dest))
            return True

    @app.post(BASE + "/select")
    def select(req: Select):
        check_module(req.part)
        with lab.lock:
            lib = Library(lab.home, req.look, req.id, req.revision)
            if req.part not in PARTS:
                raise ValueError("模块不存在")
            parts = lib.parts.copy()
            if req.version:
                entry = lib.entries[req.part].get(req.version)
                if not entry:
                    raise ValueError("版本不可用，请刷新")
                problem = rules.missing(entry) or rules.conflict(entry, lib.selected)
                if problem:
                    raise HTTPException(409, problem)
                parts[req.part] = req.version
            else:
                parts.pop(req.part, None)
            look = lib.look.copy()
            if lib.head_only and (req.version.startswith("h") or (not req.version and "head_parts" in look)):
                # The old app reads only 'parts'. Never write a portrait pin there.
                look["head_parts"] = {k: v for k, v in parts.items() if v.startswith("h")}
            elif lib.head_only and "head_parts" in look:
                # Choosing an existing paired original restores the Studio selection.
                look.pop("head_parts")
                look["parts"] = {**look["parts"], req.part: req.version}
            else:
                look["parts"] = parts
            with _edit_look(lib):
                save_look(lib.home, look)
            return Library(lab.home, req.look, req.id).payload(head_only=head_only)

    @app.post(BASE + "/look")
    def clone(req: Clone):
        with lab.lock:
            lib = Library(lab.home, req.look, req.id, req.revision)
            name = req.name.strip()
            with _edit_look(lib) as latest:
                if not re.fullmatch(r"[\w（）() -]{1,36}", name) or name in latest:
                    raise ValueError("请使用未占用的造型名称，限 36 个中文、字母、数字、括号、空格或短横线")
                clone = dict(id=uuid4().hex, name=name, character_id=req.id, parts=lib.look["parts"])
                if lib.head_only and "head_parts" in lib.look:
                    clone["head_parts"] = lib.look["head_parts"]
                save_look(lib.home, clone)
            return Library(lab.home, name, req.id).payload(head_only=head_only)

    @app.get(BASE + "/workflow")
    def workflow(project: str, pilot: str, look: str, part: str, revision: str):
        check_workflow(part)
        with lab.lock:
            ctx = Context(project=project, pilot=pilot, look=look, part=part, revision=revision)
            lib = Library(lab.home, look, pilot, revision)
            if part.startswith("PS-"):
                return parts_studio.workflow(lib, ctx)
            if part.startswith("V9-"):
                return body_studio.workflow(lib, ctx)
            return head_studio.workflow(lib, ctx) if part.startswith("K0-") else lib.workflow(ctx)

    @app.post(BASE + "/preflight")
    def preflight(req: Preflight):
        check_workflow(req.part)
        with lab.lock:
            lib = Library(lab.home, req.look, req.pilot, req.revision)
            if req.part.startswith("PS-"):
                return parts_studio.workflow(lib, req)
            if req.part.startswith("V9-"):
                return body_studio.workflow(lib, req)
            return head_studio.workflow(lib, req) if req.part.startswith("K0-") else lib.preflight(req)

    if head_only:
        return

    @app.post(BASE + "/export")
    def export(req: Edit):
        with lab.lock:
            return Library(lab.home, req.look, req.id, req.revision).export()
