"""Scoped M0 → K0 workbench operations. Shared blueprints are read only."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import re
import subprocess
from threading import Thread
import time
from typing import Literal
from urllib.parse import urlencode
from uuid import uuid4

from fastapi import HTTPException, Response

from apps.head.tasks import flows
from apps.head.tasks.service import Draft
from . import character_pilot as pilot, head_folder, head_source, head_views

store = pilot.store
BASE = "/api/role-studio/head"
STAGES = {"read": "读取头壳素材", "fit": "原生灰模", "full": "完整头部"}
TYPES = {
    "1": "KF2Source", "2": "KF2Check", "16": "KFEarlessCheck", "3": "KFRegionFit",
    "17": "KFRegionColor", "4": "KFRegionTexture", "5": "KF2EarDraft", "6": "KF2Ears",
    "7": "KF2LidDraft", "8": "KF2Lids", "9": "KF2Output",
}
# Every incoming data edge to a production node is accounted for. In particular,
# never let an old manifest wire override the selection on KF2Source.
WIRES = {
    ("1", "2", "source"), ("2", "16", "original"), ("16", "3", "ready"),
    ("2", "3", "original"), ("3", "17", "fit"), ("2", "17", "original"),
    ("17", "4", "fit"), ("4", "5", "texture"), ("5", "6", "ear_draft"),
    ("6", "7", "ears"), ("7", "8", "lid_draft"), ("3", "9", "fit"),
    ("4", "9", "texture"), ("6", "9", "ears"), ("8", "9", "lids"),
}
NATIVE = "01 KKM 原生头部/K0 原生头部 · 从素材到贴图.json"
KEEP = {"read": {"1"}, "fit": {"1", "2", "16", "3", "9"}, "full": set(TYPES)}


def _template(chosen):
    # K0.3 derives its earless copy from the selected mask and verifies the pair.
    # comboSettings is provenance for the M0 generator, not a routing switch.
    return head_source.BLUEPRINT


def _route(chosen):
    return "K0.3 实测下颌 · 上睫毛贴合"


def _keep(mode, native):
    return KEEP[mode] - ({"16", "17"} if native else set())


class Start(pilot.Edit):
    mode: Literal["read", "fit", "full"]
    token: str


class OpenResult(pilot.Edit):
    run: str


def _name(lib, release, mode):
    return f"{lib.role} · {lib.look['name']}/{_route(lib.selected)} {STAGES[mode]} · {release['id']}.json"


def _patch(lib, release, mode):
    if mode == "full" and not release["compatibility"]["complete"]:
        raise ValueError("请先采用与光头分区配套的五官素材")
    folder = release["compatibility"]["folder"]
    patch = {"1": dict(selection=f"M0 · {lib.role} · {folder}", role_name=lib.role, cache="复用已验证阶段")}
    if mode != "read":
        patch["9"] = dict(target=STAGES[mode])
    return patch


def validate_graph(bp, mode, patch, native=False):
    try:
        keep = _keep(mode, native)
        nodes = {n["id"]: n for n in bp["nodes"]}
        if len(nodes) != len(bp["nodes"]) or set(nodes) != keep:
            raise ValueError("头壳草稿节点已变化，请重新从角色页打开")
        types = {**TYPES, "3": "KF2Fit", "4": "KF2Texture"} if native else TYPES
        if any(nodes[i]["type"] != types[i] for i in keep):
            raise ValueError("请核对 K0 的头壳节点类型")
        expected = {(a, "0", b, port) for a, b, port in WIRES if a in keep and b in keep}
        if native and mode != "read":
            expected.discard(("2", "0", "3", "original"))
            expected.add(("2", "0", "3", "ready"))
            if mode == "full":
                expected.add(("3", "0", "4", "fit"))
        actual = {(l["from"]["node"], l["from"]["key"], l["to"]["node"], l["to"]["key"])
                  for l in bp["links"]}
        if expected != actual or len(actual) != len(bp["links"]):
            raise ValueError("头壳连线已变化，请移除外接素材或重新打开角色草稿")
        source = nodes["1"]["data"]
        if (source.get("selection") != patch["1"]["selection"] or source.get("role_name") != patch["1"]["role_name"]
                or source.keys() - patch["1"].keys()):
            raise ValueError("头壳输入已变化，请回到工作台选择对应素材")
        if mode != "read" and nodes["9"]["data"].get("target") != STAGES[mode]:
            raise ValueError("输出阶段已变化，请从工作台重新选择制作目标")
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("无法核对 K0 草稿") from exc


def scoped_graph(bp, mode, patch, native=False):
    # Resolve dependencies only for the requested head stage.
    # Remove texture branches entirely for fit-only work.
    keep = _keep(mode, native)
    graph = dict(bp, frames=[], vars={},
                 nodes=[dict(n, data={**n["data"], **patch.get(n["id"], {})})
                        for n in bp["nodes"] if n["id"] in keep],
                 links=[l for l in bp["links"] if l["to"]["node"] in keep and
                        (l["from"]["node"] in keep or l["to"]["node"] != "9"
                         or mode != "fit" or l["to"]["key"] not in ("texture", "ears", "lids"))])
    validate_graph(graph, mode, patch, native)
    return graph


def workflow(lib, ctx):
    match = re.fullmatch(r"K0-(fit|full)-([0-9a-f]{16})", ctx.part)
    key, _ = head_source.head_project(lib)
    if not match or key != ctx.project:
        raise ValueError("头壳项目或发布版本不符")
    mode, rid = match.groups()
    chosen = head_source.selected(lib)
    native = _template(chosen) == NATIVE
    release = head_source.find_release(lib, chosen, rid)
    if not release:
        raise ValueError("头壳发布已失效，请回到角色工作台重新核对")
    patch = _patch(lib, release, mode)
    subtitle = f"{STAGES[mode]} · {patch['1']['selection']}"
    if isinstance(ctx, pilot.Preflight):
        validate_graph(ctx.blueprint, mode, patch, native)
        return dict(summary=f"{lib.role} · {lib.look['name']}\n{subtitle}\n本机制作，不调用在线生成。")
    return dict(file=_template(chosen), role=lib.role, look=lib.look["name"], patch=patch,
                subtitle=subtitle, keep=sorted(_keep(mode, native)), name=_name(lib, release, mode))


def merge_graph(lib, chosen):
    pins = {part: chosen[part]["version"] if part in chosen else "跳过" for part in pilot.PARTS[1:]}
    data = dict(角色=lib.role, 造型=lib.look["name"], 原图版本=chosen["原图"]["version"], **pins)
    node = dict(id="merge", type="KFM0Merge", title="发布头壳素材", x=0, y=0, data=data)
    return dict(format=flows.FORMAT, id=uuid4().hex, name="头壳素材汇总", nodes=[node],
                links=[], frames=[], vars={})


def _token(lib, key, chosen, project):
    path = store.safe(project, "blueprints", *_template(chosen).split("/"))
    return store.fingerprint([lib.identity, lib.revision, key, store.sha(path),
                              {k: v["digest"] for k, v in chosen.items()}])


def _task_key(workspace, identity, look, revision):
    return workspace, identity, look, revision


def _receipt_path(lib, rid, run):
    if not re.fullmatch("[0-9a-f]{32}", run):
        raise ValueError("头壳任务编号无效")
    return store.safe(lib.project.parents[1], ".koiforge", "head-studio", lib.identity, rid, run + ".json")


def _load_receipt(lib, release, project, run):
    from .head_result import verify
    file = _receipt_path(lib, release["id"], run)
    data = store.read(file)
    if (not isinstance(data, dict) or data.pop("digest", None) != store.fingerprint(data)
            or data.get("release") != release["digest"] or data.get("id") != lib.identity
            or data.get("look") != lib.look["name"] or data.get("run") != run
            or data.get("mode") not in ("fit", "full") or not {"manifest", "sha256", "created"} <= data.keys()):
        raise ValueError("头壳任务记录与当前发布不符")
    result = verify(project, lib.role, release, data["mode"], data["manifest"])
    if result["sha256"] != data["sha256"]:
        raise ValueError("头壳模型已变化")
    return dict(result, run=run, mode=data["mode"], created=data["created"])


def _results(lib, release, project):
    from .head_result import previews
    directory = _receipt_path(lib, release["id"], "0"*32).parent
    results, errors, modes = [], [], set()
    for path in sorted(directory.glob("*.json"), key=lambda p: p.stat().st_mtime_ns, reverse=True):
        try:
            record = _load_receipt(lib, release, project, path.stem)
            if record["mode"] not in modes:
                query = dict(id=lib.identity, look=lib.look["name"], revision=lib.revision, run=path.stem)
                record["previews"] = [
                    dict(label=label, source=image.name, bytes=image.stat().st_size, hash=digest,
                         preview=BASE + "/preview?" + urlencode(dict(query, view=view, digest=digest)))
                    for view, label, image, digest in previews(record, record["mode"])
                ]
                results.append(record)
                modes.add(record["mode"])
            if len(modes) == 2:
                break
        except (OSError, ValueError, KeyError, TypeError) as exc:
            errors.append("历史头壳结果需复核 · " + str(exc))
    return results, errors[:1]


def _finished(job, node):
    event = next((e for e in job.events if e.get("event") == "finish" and e["id"] == node), None)
    if not event or event.get("blocked"):
        raise ValueError("运行没有返回所需的节点结果")
    return [v["text"] for v in event["views"] if v.get("kind") == "text"]


def _failure(text):
    # Worker messages may end with a traceback and an absolute log path.
    # Keep the actionable cause, never silently retry with another role or mask.
    for line in reversed(text.splitlines()):
        if "分区含多余的大块区域" in line or "缺少完整分区" in line:
            return line.split("ValueError: ")[-1] + "。请检查分区色块，保留原版，修正后另存新版本并复核五官。", "01"
        if "两张分区的配准不一致" in line:
            return "原始分区与去耳分区的配准不一致，请检查光头与分区是否对齐。", "01"
    cause = next((s.split("ValueError: ")[1] for s in reversed(text.splitlines()) if "ValueError: " in s), "")
    return cause or text[-600:] or "请核对工作区与节点环境", None


def _run(lab, task, key, project, draft):
    with lab.lock:
        if task["cancel"] or lab.studio.root(key) != project:
            raise ValueError("项目已切换或任务已取消")
        run = lab.studio.run(key, draft)["id"]
        job = lab.studio.job(key, run)
        task.update(project=key, run=run)
    pos = 0
    while job.state == "running":
        for event in job.events[pos:]:
            pos += 1
            if event["event"] == "start":
                task.update(label=event["title"])
        time.sleep(.25)
    if task["cancel"]:
        raise ValueError("已停止任务")
    if job.state != "done":
        reason = job.events[-1].get("message") or "任务已停止"
        raise ValueError(reason[-600:])
    return job


def _record(lib, release, project, job, mode):
    from .head_result import verify
    # KF2Output returns summary, blend, receipt, parameters and summary.
    paths = [s for s in _finished(job, "9") if s.endswith(".json") and Path(s).parent.name == "deliveries"]
    if len(paths) != 1:
        raise ValueError("未收到本次头壳交付清单")
    result = verify(project, lib.role, release, mode, paths[0])
    record = dict(id=lib.identity, look=lib.look["name"], revision=lib.revision,
                  run=job.id, mode=mode, release=release["digest"],
                  manifest=result["manifest"], sha256=result["sha256"],
                  created=datetime.now(timezone.utc).isoformat())
    dest = _receipt_path(lib, release["id"], job.id)
    dest.parent.mkdir(parents=True, exist_ok=True)
    store.write(dest, dict(record, digest=store.fingerprint(record)))
    return result


def _resolve(lib):
    chosen = head_source.selected(lib)
    key, project = head_source.head_project(lib)
    return chosen, key, project, _token(lib, key, chosen, project)


def _same_plan(lab, original, expected):
    with lab.lock:
        if lab.home != original.project.parents[1]:
            raise ValueError("工作区已切换，已停止后续步骤")
        current = pilot.Library(lab.home, original.look["name"], original.identity, original.revision)
        if _resolve(current)[3] != expected:
            raise ValueError("头部素材或蓝图已变化，请刷新后重试")
        return current


def _execute(lab, task, lib, plan, mode):
    chosen, key, project, token = plan
    try:
        release = head_source.find_release(lib, chosen)
        if not release:
            task.update(label="09 · 正在发布所选头部素材")
            profile = lab.studio.index(lib.key)["profile"]
            lib = _same_plan(lab, lib, token)
            merge = merge_graph(lib, chosen)
            label = f"{lib.role} · {lib.look['name']}/09 发布头部素材.json"
            job = _run(lab, task, lib.key, lib.project, Draft(
                profile=profile, blueprint=merge, target="merge", name=label))
            output = Path(_finished(job, "merge")[0])
            release = head_source.find_release(lib, chosen)
            if (not release or output != lib.project / "output" / "character-materials" /
                    lib.role / release["compatibility"]["folder"] / "manifest.json"):
                raise ValueError("09 返回的兼容版本与当前发布不符")
        task.update(label="正在刷新 K0 素材列表", release=release["id"])
        profile = lab.studio.index(key, refresh=True)["profile"]
        bp = lab.studio.load(key, profile, _template(chosen))["blueprint"]
        lib = _same_plan(lab, lib, token)
        verified = head_source.find_release(lib, chosen, release["id"])
        if verified != release:
            raise ValueError("运行前发布记录已变化")
        patch = _patch(lib, release, mode)
        graph = scoped_graph(bp, mode, patch, _template(chosen) == NATIVE)
        task.update(label="正在读取固定的头部素材")
        job = _run(lab, task, key, project, Draft(
            profile=profile, blueprint=graph, target="1" if mode == "read" else "9",
            name=_name(lib, release, mode)))
        if lib.role + " · " + release["compatibility"]["folder"] not in _finished(job, "1"):
            raise ValueError("K0 回读的角色或版本不一致")
        with lab.lock:
            if task["cancel"]:
                raise ValueError("已停止任务")
            if mode == "read":
                task.update(state="done", label="已确认头壳流程读取的是当前角色和素材版本，未制作模型。")
                return
            result = _record(lib, release, project, job, mode)
        label = "已核对本次头壳模型和交付记录"
        if mode == "full":
            task.update(label="正在用最终彩模渲染全头预览")
            try:
                head_views.ensure(result, lab.settings())
            except (OSError, ValueError, subprocess.SubprocessError):
                label = "模型已保存，全头预览未完成，可在结果中重新生成。"
            if getattr(lib, "head_only", False) and not task["cancel"]:
                from apps.head.backend.k05.deliver import deliver
                deliver(lab.home.parent, task, result, job.id)
                label = "ZIPMOD 和配套人物卡已通过 KK 回读，点击打开卡包目录。"
        with lab.lock:
            if task["cancel"]:
                task.update(state="cancelled", label="已停止任务，已完成的模型已保留")
            else:
                task.update(state="done", label=label)
    except Exception as exc:
        message, part = _failure(str(getattr(exc, "detail", exc)))
        with lab.lock:
            if task["cancel"]:
                task.update(state="cancelled", label="已停止任务")
            else:
                task.update(state="error", label=message, part=part)


def _url(lib, key, release, mode):
    return "/studio/?" + urlencode(dict(project=key, pilot=lib.identity, look=lib.look["name"],
                                         revision=lib.revision, part=f"K0-{mode}-{release['id']}"))


def _describe(lib):
    pins = {k: lib.parts.get(k) for k in pilot.PARTS[:3]}
    result = dict(parts=pins, results=[], warnings=[], ready=False)
    try:
        chosen, key, project, token = _resolve(lib)
        release = head_source.find_release(lib, chosen)
        result.update(ready=True, full="五官" in chosen, token=token, route=_route(chosen))
        if release:
            result.update(release=release["id"], version=release["compatibility"]["folder"],
                          fitUrl=_url(lib, key, release, "fit"),
                          fullUrl=_url(lib, key, release, "full") if "五官" in chosen else None)
            result["results"], result["warnings"] = _results(lib, release, project)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result.update(ready=False, reason=str(exc))
    return result


def reveal_result(file: Path, *, head=False):
    try:
        state = head_folder.open_model(file) if head else head_folder.open_result(file)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, "未能打开资源管理器，请复制目录路径后粘贴到地址栏。") from exc
    return {"state": state}


def install(lab, tasks=None):
    # Job control belongs to the same launcher as KoiForge Head. Durable results live
    # with the workspace and are read back against the currently pinned release.
    if tasks is None:
        tasks = {}

    @lab.app.get(BASE)
    def describe(id: str, look: str, revision: str):
        with lab.lock:
            task = tasks.get(_task_key(lab.home, id, look, revision))
            lib = pilot.Library(lab.home, look, id, revision)
            data = _describe(lib)
            if getattr(lib, "head_only", False):
                from apps.head.backend.k05.deliver import package
                for result in data["results"]:
                    path = package(lab.home.parent, result["run"])
                    if path.is_file() and path.with_name("verified.json").is_file():
                        result["package"] = str(path)
            return dict(data, task=task.copy() if task else None)

    @lab.app.post(BASE + "/start")
    def start(req: Start):
        with lab.lock:
            k = _task_key(lab.home, req.id, req.look, req.revision)
            current = tasks.get(k)
            if current and current["state"] == "running":
                return current.copy()
            if any(task["state"] == "running" for task in tasks.values()) or lab.studio.busy() or lab.active():
                raise HTTPException(409, "已有任务或兼容服务在运行，请稍后重试")
            lib = pilot.Library(lab.home, req.look, req.id, req.revision)
            plan = _resolve(lib)
            if req.token != plan[3]:
                raise HTTPException(409, "头部输入或蓝图已变化，请刷新")
            if req.mode == "full" and "五官" not in plan[0]:
                raise ValueError("完整头部还需要五官素材")
            if len(tasks) >= 32:
                tasks.pop(next(iter(tasks)))
            task = tasks[k] = dict(state="running", label="正在核对头部素材", cancel=False, mode=req.mode,
                                   task=uuid4().hex)
            Thread(target=_execute, args=(lab, task, lib, plan, req.mode), daemon=True).start()
            return task.copy()

    @lab.app.get(BASE + "/task")
    def status(id: str, look: str, revision: str):
        with lab.lock:
            task = tasks.get(_task_key(lab.home, id, look, revision))
            return task.copy() if task else None

    @lab.app.post(BASE + "/cancel")
    def cancel(req: pilot.Edit, task: str):
        with lab.lock:
            current = tasks.get(_task_key(lab.home, req.id, req.look, req.revision))
            if not current or task != current["task"] or current["state"] != "running":
                raise HTTPException(409, "任务已结束或已切换")
            current.update(cancel=True, label="正在停止")
            job = lab.studio.jobs.get(current.get("run"))
            if job and job.state == "running":
                job.cancel()
            return current.copy()

    def current_result(req):
        with lab.lock:
            lib = pilot.Library(lab.home, req.look, req.id, req.revision)
            chosen, _, project, _ = _resolve(lib)
            release = head_source.find_release(lib, chosen)
            if not release:
                raise ValueError("当前造型暂无对应的头壳发布")
            return _load_receipt(lib, release, project, req.run)

    @lab.app.get(BASE + "/preview")
    def preview(id: str, look: str, revision: str, run: str, view: str, digest: str):
        from .head_result import previews
        result = current_result(OpenResult(id=id, look=look, revision=revision, run=run))
        for key, _, image, expected in previews(result, result["mode"]):
            if view == key and digest == expected:
                content = image.read_bytes()
                if sha256(content).hexdigest() == expected and content.startswith(b"\x89PNG\r\n\x1a\n"):
                    return Response(content, media_type="image/png", headers={"Cache-Control": "private, no-store"})
        raise HTTPException(409, "头壳预览不存在或已变化，请重新核对")

    @lab.app.post(BASE + "/package")
    def package_folder(req: OpenResult):
        from apps.head.backend.k05.deliver import package
        result = current_result(req)
        path = package(lab.home.parent, result["run"])
        if not path.is_file() or not path.with_name("verified.json").is_file():
            raise HTTPException(404, "本次卡包尚未生成")
        meta = store.read(path.with_name("verified.json"))
        if meta.get("model") != result["sha256"] or meta.get("sha") != store.sha(path):
            raise HTTPException(409, "卡包或模型已变化")
        subprocess.Popen(["explorer.exe", str(path.parent)])
        return {"state": "opened"}

    @lab.app.post(BASE + "/folder")
    def folder(req: OpenResult):
        result = current_result(req)
        return reveal_result(Path(result["model"]), head=True)

    @lab.app.post(BASE + "/views")
    def render_views(req: OpenResult):
        result = current_result(req)
        if result["mode"] != "full":
            raise HTTPException(400, "请先选择完整头部")
        try:
            head_views.ensure(result, lab.settings())
        except (OSError, subprocess.SubprocessError) as exc:
            raise HTTPException(503, "全头预览渲染失败，请核对 Blender 与本机可用空间。") from exc
        return True
