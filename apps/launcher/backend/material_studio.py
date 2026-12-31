"""M0 operations for the role workbench. Only validated project graphs run in KoiForge Head."""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Thread
import time
from typing import Literal
from urllib.parse import urlencode
from uuid import uuid4

from fastapi import Depends, HTTPException, Request
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import Field, StrictBool
from starlette.concurrency import run_in_threadpool

from apps.head.tasks import flows
from apps.head.tasks.service import Draft
from integrations.head.studio_ark import BODY_QUAD_SIZE, check_output_size
from . import character_pilot as pilot, material_flow
from .parts_common import copy_input

store = pilot.store
BASE = "/api/material-studio"
LIMIT = 16 * 1024 * 1024
TOKEN = re.compile(r"[a-f0-9]{64}-[\w -]{1,50}\.(png|jpg|webp)")


class Scope(pilot.Edit):
    part: str = Field(pattern="^0[0-79]$")

    def key(self, workspace):
        return ("M0", workspace, self.id, self.look, self.revision, self.part)


class Plan(Scope):
    intent: Literal["legacy", "local", "generate", "regenerate"] = "legacy"
    uploads: dict[str, str] = Field(default_factory=dict, max_length=6)
    online: StrictBool = False
    cap: int = Field(default=0, ge=0, le=24, strict=True)
    batch: str = Field(default="", max_length=96)
    manual: StrictBool = False


class Start(Plan):
    token: str
    confirmed: int = Field(default=0, ge=0, le=24, strict=True)


class Action(Scope):
    task: str


def _scope(id: str, look: str, revision: str, part: str):
    if not re.fullmatch("0[0-79]", part):
        raise ValueError("素材模块不存在")
    return Scope(id=id, look=look, revision=revision, part=part)


def _check(workspace, ctx):
    project, home, meta = pilot.locate(workspace, ctx.id)
    look = pilot.looks(home, ctx.id).get(ctx.look)
    if not look or store.fingerprint(look) != ctx.revision:
        raise HTTPException(409, "造型选择已改变，请刷新角色工作台")
    return project, home


def _input(project, ctx, label, token):
    if ctx.part == "09" or label not in pilot.UPLOADS[int(ctx.part)] or not TOKEN.fullmatch(token):
        raise ValueError("无效的素材槽或上传记录")
    scope = store.fingerprint([ctx.id, ctx.look, ctx.revision, ctx.part, label])[:20]
    return store.safe(project, "input", f"m0-{scope}-{token}")


def _verify_input(path, token):
    if not path.is_file() or path.stat().st_size > LIMIT or store.sha(path) != token[:64]:
        raise HTTPException(409, "上传素材已变化，请重新上传或移除")
    return path


def image_extension(part, label, raw):
    """Validate and fully decode an upload before persisting any user bytes."""
    if not raw or len(raw) > LIMIT:
        raise ValueError("请上传非空且不超过 16 MiB 的图片")
    try:
        with Image.open(BytesIO(raw)) as im:
            ext = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}.get(im.format)
            if not ext or im.width * im.height > 40_000_000 or getattr(im, "is_animated", False):
                raise ValueError("请上传 4000 万像素以内的静态 PNG、JPEG 或 WebP")
            if part == "00" and min(im.size) < 320:
                raise ValueError("原图短边至少为 320 像素")
            if part == "02" and label == "侧耳" and (im.width != im.height or im.width < 480):
                raise ValueError("侧耳请上传至少 480 像素的方图")
            im.verify()
        with Image.open(BytesIO(raw)) as im:
            im.load()
    except (OSError, SyntaxError, EOFError, Image.DecompressionBombError):
        raise ValueError("无法完整读取图片，请检查原文件") from None
    return ext


def _stage(project, ctx, label, name, raw):
    ext = image_extension(ctx.part, label, raw)
    stem = re.sub(r"[^\w -]", "_", Path(name).stem).strip()[:22] or "image"
    token = f"{sha256(raw).hexdigest()}-{stem}.{ext}"
    path = _input(project, ctx, label, token)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with TemporaryDirectory(dir=path.parent) as tmp:
            temp = Path(tmp) / "upload"
            temp.write_bytes(raw)
            temp.rename(path)
    _verify_input(path, token)
    query = urlencode(dict(id=ctx.id, look=ctx.look, revision=ctx.revision, part=ctx.part, label=label, token=token))
    return dict(name=Path(name).name, token=token, preview=BASE + "/image?" + query)


def _manual(home):
    return store.safe(home, "materials", "手动放入")


def _attachments(folder):
    """Bind the exact manual tree presented during preflight, including nested files."""
    def scan(root):
        for entry in sorted(root.iterdir()):
            path = store.safe(root, entry.name)
            if path.is_dir():
                yield from scan(path)
            elif path.is_file():
                yield path.relative_to(folder).as_posix(), store.sha(path)
            else:
                raise ValueError("附件目录中存在不可用文件，请先核对")
    return dict(scan(folder)) if folder.is_dir() else {}


def _pair(lib):
    return (lib.selected.get("原图") if "原图" in lib.parts
            else next(iter(lib.entries["原图"].values()), None))


def _initial(lib):
    """Keep a lone reference visible and reusable until the first pair is saved."""
    from . import role_studio
    meta = store.character(lib.home)
    key = meta["pilot"].get("initial_slot")
    if lib.head_only and key != "face":
        return {}
    if key not in ("face", "body") or lib.entries["原图"] or "原图" in lib.parts:
        return {}
    label = pilot.DISPLAY_LABELS[key]
    for item in meta["materials"]:
        if Path(item["path"]).stem != key:
            continue
        path = role_studio._file(lib.project.parents[1], meta, item)
        if path.stat().st_size > LIMIT or store.sha(path) != item["sha256"]:
            raise ValueError("建档参考图已变化，请核对角色原件")
        query = urlencode(dict(id=lib.identity, path=item["path"], digest=item["sha256"]))
        return {label: (path, role_studio.BASE + "/image?" + query)}
    raise ValueError("找不到建档参考图，请核对角色原件")


def _available(lib, n):
    """Only the chosen, compatible module can supply a reusable slot."""
    if not 1 <= n <= 7 or lib.blocked(n):
        return {}
    item = lib.selected.get(pilot.PARTS[n])
    if not item or pilot.rules.conflict(item, lib.selected) or pilot.rules.missing(item):
        return {}
    available = {}
    for f in lib.version(item)["files"]:
        label = "全身四视图" if f["slot"] == "bodyQuad" else f["label"]
        if label not in pilot.UPLOADS[n] or not f["preview"]:
            continue
        saved = dict(token="saved-" + f["hash"], name=item["part"] + " " + item["version"], preview=f["preview"])
        available[label] = saved, item["files"][f["slot"]]
    return available


def _batch_defaults(lib, n, budget):
    if n == 9 or not pilot.CAPS[n]:
        return "", 0
    if budget["batch"].strip():
        return budget["batch"], budget["max_requests"]
    # Selection revisions and task retries must not create fresh spending limits.
    pair = lib.selected.get("原图", {}).get("pair")
    tag = store.fingerprint([lib.identity, lib.look["id"], n, pair])[:10]
    batch = f'{lib.role[:36]}-{pilot.PARTS[n]}-{lib.look["name"][:36]}-{tag}'
    key = store.fingerprint([lib.role, batch])
    policy = store.safe(lib.project, "output", "character-materials", "_requests", key, "budget.json")
    if pair and policy.is_file():
        saved = store.read(policy)
        cap = saved.get("cap")
        if (saved.get("pair") == pair and saved.get("model") == material_flow.MODEL
                and type(cap) is int and 1 <= cap <= 24):
            return batch, cap
    return batch, 1


def _attempt_marker(lib, n):
    # A saved module advances the marker. An older adopted version must not hide a failed remake.
    part = pilot.PARTS[n]
    version = next(iter(lib.entries[part].values()), {}).get("digest")
    key = store.fingerprint([lib.identity, lib.look["id"], n, lib.selected["原图"]["pair"], version])
    return "attempt-" + key + ".json"


def _describe(lib, ctx):
    n = int(ctx.part)
    blocked = lib.release_block() if n == 9 else lib.blocked(n)
    if blocked:
        subtitle = ""
    else:
        subtitle = lib.workflow(pilot.Context(project=lib.key, pilot=ctx.id, look=ctx.look,
                                              revision=ctx.revision, part=ctx.part))["subtitle"]
    slots = []
    if n != 9:
        pair = _pair(lib) if n == 0 else None
        initial = _initial(lib) if n == 0 and not pair else {}
        images = {f["label"]: f["preview"] for f in lib.version(pair)["files"]} if pair else {}
        available = _available(lib, n)
        for label in lib.upload_labels(n):
            source = "待补"
            if pair:
                source = "沿用原图 " + pair["version"]
            elif label in initial:
                source = "已保存 · 待采用" if lib.head_only else "已保存 · 待配对"
                images[label] = initial[label][1]
            elif n == 7:
                source = "未上传时本地裁切"
            elif n == 2 and label == "闭眼图":
                source = "可选"
            elif n == 2 and label in ("单虹膜", "双眼校准"):
                source = "二选一"
            elif n == 1 and label == "V2 参考图":
                source = "仅融合时使用"
            slot = dict(label=label, source=source, preview=images.get(label))
            if label in available:
                slot["saved"] = available[label][0]
            slots.append(slot)
    if n == 1 and lib.resume() != "关闭":
        files = lib.entries["光头分区"][lib.resume()]["files"]
        names = [pilot.rules.LABELS[k] for k in ("baldBase", "maskBase", "baldV2", "bald", "mask") if k in files]
        if names:
            subtitle += " · 可复用" + "、".join(names)
    budget = lib.budget(n) if n != 9 else {}
    batch, cap = _batch_defaults(lib, n, budget)
    remaining = lib.remaining(dict(batch=batch, max_requests=cap))
    interrupted = False
    if not blocked and batch:
        root = store.safe(lib.project, "output", "character-materials", "_requests")
        marker = _attempt_marker(lib, n)
        interrupted = any(store.safe(root, p.name, marker).is_file() for p in root.glob("[0-9a-f]" * 64))
    return dict(slots=slots, subtitle=subtitle, blocked=blocked, online=budget.get("mode") == "付费补齐缺图",
                canPay=bool(batch), batch=batch, cap=cap,
                remaining=remaining, attempted=remaining < cap, interrupted=interrupted,
                manualFolder=str(_manual(lib.home)) if n == 9 else "")


def _inputs(lib, req):
    result = {}
    available = _available(lib, int(req.part))
    for label, token in req.uploads.items():
        if token.startswith("saved-"):
            if label not in available or token != available[label][0]["token"]:
                raise HTTPException(409, "复用的图片已变化，请重新选择 " + label)
            item = available[label][1]
            name = "m0-" + token + Path(item["source"]).suffix.lower()
            result[label] = copy_input(lib.project, item["source"], name, item["sha256"]).name
            continue
        path = _input(lib.project, req, label, token)
        result[label] = _verify_input(path, token).name
    if req.part == "00":
        pair = _pair(lib)
        if not pair:
            for label, (src, _) in _initial(lib).items():
                if label not in result:
                    staged = _stage(lib.project, req, label, src.name, src.read_bytes())
                    result[label] = _input(lib.project, req, label, staged["token"]).name
        defaults = lib.original_images()
        if pair:
            for slot, label in zip(("face", "body"), lib.upload_labels(0)):
                if label in result or defaults.get(label):
                    continue
                # The character copy remains usable if the old input directory has changed.
                src = Path(pair["files"][slot]["source"])
                if src.stat().st_size > LIMIT:
                    raise ValueError("原图超过 16 MiB，请重新上传")
                staged = _stage(lib.project, req, label, src.name, src.read_bytes())
                result[label] = _input(lib.project, req, label, staged["token"]).name
    return result


def _body_preflight(lib, req, result, specs):
    """Match the single M0 Body request before allowing a paid run or cache reuse."""
    if req.part != "03" or not req.online or not result["missing"]:
        return
    batch = req.batch.strip()
    root = store.safe(lib.project, "output", "character-materials")
    session = store.safe(root, "_requests", store.fingerprint([lib.role, batch]))
    if not session.exists():
        return
    # The workbench uses the cleaned blueprint and the installed node's default prompt.
    prompt = specs["KFM0Body"]["inputs"]["views_prompt"].get("default")
    if not prompt:
        raise ValueError("无法核对身体四视图的生成设置，请刷新节点后重新预检")
    source = lib.selected["原图"]
    recipe = dict(slot="bodyQuad", model=material_flow.MODEL, inputs={"body": source["files"]["body"]["sha256"]},
                  prompt=prompt, size=BODY_QUAD_SIZE)
    # Older successful sheets remain valid local inputs. Never request the legacy resolution.
    recipes = {store.fingerprint(r): r for r in (recipe, dict(recipe, size="2304x3072"))}
    summary = (f"{lib.role} · {req.look} · 03 身体\n原图 {source['version']} · 批次 {batch}\n")
    for digest, candidate in recipes.items():
        receipt = store.safe(session, digest + ".json")
        if not receipt.is_file():
            continue
        record = store.read(receipt)
        key = record.get("sha256")
        if record.get("recipe") != candidate or not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key):
            raise ValueError("身体四视图缓存记录不一致，请核对原批次或上传全身四视图")
        image = store.safe(root, "_objects", key + ".png")
        if not image.is_file() or store.sha(image) != key:
            raise ValueError("身体四视图缓存丢失或已变化，请核对原批次或上传全身四视图")
        nodes = {node["id"]: node["data"] for node in result["blueprint"]["nodes"]}
        nodes["4"]["全身四视图"] = copy_input(lib.project, image, "m0-cache-" + key + ".png", key).name
        nodes["source"].update(mode="离线制作与复用", batch="", max_requests=0)
        result.update(summary=summary + "复用全身四视图缓存 · 0 次付费请求", reused=["全身四视图"],
                      missing=[], paid=0, bodyCache=key)
        return
    for i in range(req.cap):
        ticket = store.safe(session, f"{i}.request")
        if not ticket.exists():
            return  # The worker stops at the first available ticket.
        if store.read(ticket).get("digest") in recipes:
            reason = "本批次已尝试生成这张四视图，未找到对应结果。同一批次不会重复请求。"
            break
    else:
        reason = "本批次请求次数已用完，未找到匹配的四视图缓存。"
    result.update(summary=summary + "缺少身体四视图 · 0 次付费请求", paid=0, blocked=reason)


def _auto_generation(lib, req, result, specs):
    """Choose a new ceiling from the actual missing slots. Never reserve a request during planning."""
    n = int(req.part)
    if req.intent not in ("generate", "regenerate") or not 1 <= n <= 6 or not result["missing"]:
        return
    source = lib.selected["原图"]
    root = store.safe(lib.project, "output", "character-materials")

    def session(name):
        return store.safe(root, "_requests", store.fingerprint([lib.role, name]))

    # Identical inputs can resume an interrupted run. Different looks, upstream versions,
    # uploads and installed prompts must never borrow a spending limit or a cached slot.
    nodes = result["blueprint"]["nodes"]
    values = {node["id"]: node["data"] for node in nodes}
    defaults = {node["type"]: flows.defaults(specs[node["type"]]) for node in nodes
                if node["type"].startswith("KFM0") and node["type"] in specs}
    key = store.fingerprint([lib.identity, lib.look["id"], n, source["pair"], values, defaults,
                             {k: lib.selected[k]["digest"] for k in pilot.USES[n] if k in lib.selected}])
    prefix = "studio-" + key + "-"
    index = 1
    while session(prefix + str(index)).exists():
        index += 1
    batch = prefix + str(index)
    previous = prefix + str(index - 1) if index > 1 else _batch_defaults(lib, n, lib.budget(n))[0]
    folder = session(previous)
    history = store.safe(folder, "budget.json")
    carry = {}
    pending = list(result["missing"])
    retry = False
    if req.intent == "generate" and history.is_file():
        old = store.read(history)
        cap = old.get("cap")
        if (old.get("pair") == source["pair"] and old.get("model") == material_flow.MODEL
                and type(cap) is int and 1 <= cap <= 24):
            remaining = lib.remaining(dict(batch=previous, max_requests=cap))
            retry = remaining < cap
            if n == 3:
                prior = req.model_copy(update=dict(online=True, batch=previous, cap=cap))
                check = dict(result)
                _body_preflight(lib, prior, check, specs)
                if check.get("bodyCache"):
                    result.update(check)
                    return
            elif index > 1:
                # Only sessions from this exact set of inputs can discount a request.
                # Older custom blueprints did not bind every input to their session.
                carry = material_flow.cached_receipts(root, folder, n, pending)
                missing = [label for label in pending if label not in carry]
                if missing or not remaining:
                    result["reused"].extend(label for label in pending if label in carry)
                    pending = missing
                if not pending:
                    # All ticket positions are occupied. Even a cache miss cannot submit a request.
                    values["source"].update(mode="付费补齐缺图", batch=previous, max_requests=cap)
                    result.update(missing=[], paid=0, cache=carry)
                    return
    values["source"].update(mode="付费补齐缺图", batch=batch, max_requests=len(pending))
    result.update(missing=pending, paid=len(pending), retry=retry, cache=carry, marker=_attempt_marker(lib, n))


def _reserve_generation(lib, result):
    """Atomically reserve the confirmed attempt. Carry receipts only, never old request tickets."""
    source = next(node["data"] for node in result["blueprint"]["nodes"] if node["id"] == "source")
    key = store.fingerprint([lib.role, source["batch"]])
    base = store.safe(lib.project, "output", "character-materials", "_requests")
    folder = store.safe(base, key)
    base.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=base) as tmp:
        stage = Path(tmp) / "attempt"
        stage.mkdir()
        store.write(stage / result["marker"], {"part": result["blueprint"]["id"]})
        store.write(stage / "budget.json", dict(pair=lib.selected["原图"]["pair"],
                                                model=source["model"], cap=source["max_requests"]))
        for record in result["cache"].values():
            store.write(stage / (store.fingerprint(record["recipe"]) + ".json"), record)
        if folder.exists():
            raise HTTPException(409, "本次生成已提交，请刷新后查看任务")
        stage.rename(folder)


def _prepare(lab, lib, req, profile):
    if req.intent != "legacy" and (req.online or req.cap or req.batch):
        raise ValueError("请使用工作台的生成按钮重新提交")
    plan = lib.workflow(pilot.Context(project=lib.key, pilot=req.id, look=req.look,
                                      revision=req.revision, part=req.part))
    if lab.studio.root(lib.key) != lib.project:
        raise ValueError("M0 项目目录已改变，请刷新")
    doc = lab.studio.load(lib.key, profile, plan["file"])
    if not doc.get("revision"):
        raise ValueError("未找到对应的 M0 原生蓝图")
    if req.manual and req.part != "09":
        raise ValueError("只有 09 可以加入附件")
    attachments = _attachments(_manual(lib.home)) if req.manual else {}
    if req.manual and not attachments:
        raise ValueError("手动放入目录为空，请先添加文件或取消勾选")
    result = material_flow.build(lib, req.part, doc["blueprint"], _inputs(lib, req), online=req.online,
                                 batch=req.batch, cap=req.cap, manual=req.manual)
    reused = [label for label, token in req.uploads.items() if token.startswith("saved-")]
    if reused:
        result["reused"].extend(reused)
        result["summary"] += "\n沿用本造型已采用版 " + "、".join(reused)
    _, names, specs = lab.studio.schema(lib.project, profile)
    _body_preflight(lib, req, result, specs)
    _auto_generation(lib, req, result, specs)
    if req.part == "03" and result["paid"]:
        check_output_size(material_flow.MODEL, BODY_QUAD_SIZE)
        result["bodySize"] = BODY_QUAD_SIZE
    flows.run_scope(result["blueprint"], specs, names)
    if attachments:
        result["summary"] += f"\n另收取手动附件 {len(attachments)} 个：" + "、".join(list(attachments)[:5])
    manifest = {part: v["digest"] for part, v in lib.selected.items()}
    stamps = {k: next(iter(rows.values()), {}).get("digest") for k, rows in lib.entries.items()}
    digest = store.fingerprint(dict(request=req.model_dump(exclude={"token", "confirmed"}), roles=manifest,
                                    versions=stamps, profile=profile, template=doc["revision"],
                                    result=result, attachments=attachments))
    return result, digest, attachments


def _output(job, node):
    texts = [v["text"] for event in job.events if event.get("event") == "finish" and event.get("id") == node
             and not event.get("blocked") for v in event.get("views", []) if v.get("kind") == "text"]
    if not texts or not texts[0].strip():
        raise ValueError("未收到素材保存结果，请刷新并核对版本")
    return Path(texts[0].splitlines()[0])


def _result(lib, code, job, attachments):
    if code != "09":
        part = pilot.PARTS[int(code)]
        path = _output(job, "save")
        pattern = store.HEAD_VERSION if getattr(lib, "head_only", False) else store.VERSION
        if (not pattern.fullmatch(path.name) or path.parent != store.version_root(lib.home, part)
                or path.name in lib.entries[part]):
            raise ValueError("模块没有返回新的角色版本，请刷新后核对")
        data = store.load(lib.home, part, path.name)
        missing = pilot.rules.missing(data)
        remark = missing or pilot.rules.conflict(data, lib.selected) or "请核对后采用"
        if code == "01" and not missing:
            eye = next((s for s in reversed(data.get("notes", []))
                        if s.startswith(("眼区已校正，", "眼区需复核，"))), "")
            if eye:
                remark = eye if eye.startswith("眼区需复核") else eye + remark
        return dict(version=path.name, path=str(path), incomplete=bool(missing),
                    message=f"{part} {path.name} 已保存，{remark}")
    folder = _output(job, "pack")
    if not store.VERSION.fullmatch(folder.name) or folder.parent != pilot.delivery_root(lib.home):
        raise ValueError("导出目录与本角色不符")
    folder = store.safe(folder.parent, folder.name)
    package = store.read(store.safe(folder, "package.json"))
    manifest = store.read(store.safe(folder, "manifest.json"))
    if (package.get("role") != lib.role or manifest.get("role") != lib.role
            or not package.get("m0") or package["m0"] != manifest["version"][:16]
            or not any(r["parts"] == lib.parts and r["look"] == lib.look["name"]
                       for r in pilot.releases(lib.home, lib.identity))):
        raise ValueError("导出清单与当前选择不符，请核对发布记录")
    expected = {k: item["sha256"] for part in lib.selected.values() for k, item in part["files"].items()}
    if {k: f["sha256"] for k, f in manifest["files"].items()} != expected:
        raise ValueError("发布文件与所选版本不一致，请核对汇总清单")
    manual = {}
    for f in package["files"]:
        path = store.safe(folder, *f["path"].split("/"))
        if store.sha(path) != f["sha256"]:
            raise ValueError("导出文件校验失败 " + path.name)
        if f["path"].startswith("manual/"):
            manual[f["path"][7:]] = f["sha256"]
    if manual != attachments:
        raise ValueError("打包过程中附件已变动，请核对导出结果")
    return dict(path=str(folder), message="已发布并打包到 " + folder.name)


def _watch(lab, task, job, lib, code, attachments):
    """Observe the same job used by the professional editor. No worker retries."""
    try:
        total, done, pos = 1, 0, 0
        while job.state == "running":
            for event in job.events[pos:]:
                pos += 1
                if event["event"] == "plan":
                    total = max(1, event["total"])
                if event["event"] == "start":
                    task["message"] = "正在运行 " + event["title"]
                if event["event"] == "finish":
                    done += 1
                    task["progress"] = min(95, int(done * 95 / total))
            time.sleep(.2)
        if job.state == "cancelled":
            task.update(message="任务已停止，已发出的请求仍可能计费，重试前请核对记录。", state="cancelled")
            return
        if job.state != "done":
            text = job.events[-1].get("message", "") if job.events else ""
            cause = next((v.split("ValueError: ")[-1] for v in reversed(text.splitlines())
                          if "ValueError: " in v), text[-420:])
            raise ValueError(cause or "制作失败，请核对素材和运行环境")
        task["message"] = "正在校验保存结果"
        task.update(**_result(lib, code, job, attachments), state="done", progress=100)
    except Exception as exc:
        task.update(state="failed", message=str(exc)[:600] or "读取制作结果失败，请刷新检查")


def install(lab, tasks, *, head_only=False):
    # Tickets bind a human-reviewed plan to a workspace, file digests, graph and budget.
    tickets = {}
    app = lab.app

    def check(ctx):
        if head_only and ctx.part not in pilot.HEAD_CODES:
            raise HTTPException(403, "头壳程序仅提供原图、光头分区和五官素材")

    def scoped(ctx: Scope = Depends(_scope)):
        check(ctx)
        return ctx

    @app.get(BASE)
    def describe(ctx: Scope = Depends(scoped)):
        with lab.lock:
            workspace = lab.home
            task = tasks.get(ctx.key(workspace))
        lib = pilot.Library(workspace, ctx.look, ctx.id, ctx.revision)
        return dict(**_describe(lib, ctx), task=task.copy() if task else None)

    async def mesh(request: Request, version: str, ctx: Scope = Depends(_scope)):
        from . import studio_mesh
        if ctx.part not in ("04", "05", "06"):
            raise HTTPException(400, "此模块不接受 GLB 模型")
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > studio_mesh.LIMIT:
                raise HTTPException(413, "单个模型不能超过 128 MiB")
            data.extend(chunk)

        def save():
            studio_mesh.validate(data)
            with lab.lock:
                if any(t["state"] == "running" for t in tasks.values()):
                    raise HTTPException(409, "请等待当前制作结束后再上传模型")
                lib = pilot.Library(lab.home, ctx.look, ctx.id, ctx.revision)
                return studio_mesh.attach(lib, pilot.PARTS[int(ctx.part)], version, data)
        return await run_in_threadpool(save)

    if not head_only:
        app.post(BASE + "/mesh")(mesh)

    @app.post(BASE + "/upload")
    async def upload(request: Request, label: str, name: str, ctx: Scope = Depends(scoped)):
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > LIMIT:
                raise HTTPException(413, "单张图片不能超过 16 MiB")
            data.extend(chunk)

        def save():
            with lab.lock:
                project, _ = _check(lab.home, ctx)
                return _stage(project, ctx, label, name, data)
        return await run_in_threadpool(save)

    @app.get(BASE + "/image")
    def preview(label: str, token: str, ctx: Scope = Depends(scoped)):
        with lab.lock:
            project, _ = _check(lab.home, ctx)
            path = _verify_input(_input(project, ctx, label, token), token)
            return FileResponse(path, headers={"X-Content-Type-Options": "nosniff"})

    @app.post(BASE + "/plan")
    def plan(req: Plan):
        check(req)
        with lab.lock:
            workspace = lab.home
            project, _ = _check(workspace, req)
            key = store.registered_project(workspace, project)
        profile = lab.studio.index(key)["profile"]
        with lab.lock:
            if workspace != lab.home:
                raise HTTPException(409, "工作区已切换，请重新预检")
            lib = pilot.Library(workspace, req.look, req.id, req.revision)
            result, digest, _ = _prepare(lab, lib, req, profile)
            details = {k: result[k] for k in ("paid", "reused", "missing")}
            if req.intent == "legacy":
                details["summary"] = result["summary"]
            else:
                details["retry"] = result.get("retry", False)
            if result.get("blocked"):
                return dict(blocked=result["blocked"], **details)
            token = uuid4().hex
            if len(tickets) >= 64:
                tickets.pop(next(iter(tickets)))
            tickets[token] = (req.key(workspace), profile, digest, time.monotonic() + 600)
            return dict(token=token, **details)

    @app.post(BASE + "/start")
    def start(req: Start):
        check(req)
        with lab.lock:
            k = req.key(lab.home)
            ticket = tickets.get(req.token)
            if not ticket or ticket[0] != k or ticket[3] < time.monotonic():
                raise HTTPException(409, "本次操作已失效，请重新点击制作按钮")
            if any(t["state"] == "running" for t in tasks.values()) or lab.studio.busy() or lab.active():
                raise HTTPException(409, "已有任务或兼容服务在运行，请稍后重试")
            _, profile, expected, _ = tickets.pop(req.token)
            lib = pilot.Library(lab.home, req.look, req.id, req.revision)
            result, digest, attachments = _prepare(lab, lib, req, profile)
            if result.get("blocked"):
                raise HTTPException(409, result["blocked"] + "请重新预检。")
            if digest != expected:
                raise HTTPException(409, "素材或生成条件已变化，请重新点击制作按钮")
            if result["paid"] != req.confirmed:
                raise HTTPException(409, "本次付费次数未确认或已变化，请重新确认")
            if req.intent != "legacy" and result["paid"]:
                _reserve_generation(lib, result)
            title = "汇总打包" if req.part == "09" else pilot.PARTS[int(req.part)]
            name = f"{lib.role} · {req.look}/{req.part} {title}.json"
            draft = Draft(name=name, profile=profile, blueprint=result["blueprint"])
            run = lab.studio.run(lib.key, draft)["id"]
            job = lab.studio.job(lib.key, run)
            if len(tasks) >= 32 and k not in tasks:
                tasks.pop(next(iter(tasks)))
            task = tasks[k] = dict(id=run, state="running", message="正在启动 " + title, progress=0)
            Thread(target=_watch, args=(lab, task, job, lib, req.part, attachments), daemon=True).start()
            return task.copy()

    @app.get(BASE + "/status")
    def status(ctx: Scope = Depends(scoped)):
        with lab.lock:
            task = tasks.get(ctx.key(lab.home))
            return dict(task=task.copy() if task else None)

    @app.post(BASE + "/cancel")
    def cancel(req: Action):
        check(req)
        with lab.lock:
            task = tasks.get(req.key(lab.home))
            if not task or task["id"] != req.task or task["state"] != "running":
                raise HTTPException(409, "任务已结束或已切换")
            project, _, _ = pilot.locate(lab.home, req.id)
            key = store.registered_project(lab.home, project)
            lab.studio.cancel(key, task["id"])
            return task.copy()

    @app.post(BASE + "/open")
    def folder(req: Action):
        check(req)
        with lab.lock:
            _, home = _check(lab.home, req)
            if req.task:
                task = tasks.get(req.key(lab.home))
                if not task or task["id"] != req.task or task["state"] != "done":
                    raise HTTPException(409, "保存结果已更新，请刷新")
                base = (pilot.delivery_root(home) if req.part == "09"
                        else store.version_root(home, pilot.PARTS[int(req.part)]))
                path = Path(task["path"])
                pattern = store.HEAD_VERSION if head_only else store.VERSION
                if not pattern.fullmatch(path.name) or path != store.safe(base, path.name) or not path.is_dir():
                    raise ValueError("结果目录已变化")
            elif req.part == "09":
                path = _manual(home)
                path.mkdir(parents=True, exist_ok=True)
            else:
                raise ValueError("请先保存模块版本")
            os.startfile(str(path))
            return True
