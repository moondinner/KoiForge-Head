"""Same-origin FastAPI routes for the local project library."""
import atexit
from io import BytesIO
import json
from pathlib import Path
import re
import shutil
import tempfile
import tomllib
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.responses import Response
from PIL import Image
from pydantic import BaseModel

from . import flows, jobs, storage


class Draft(BaseModel):
    blueprint: dict
    name: str
    revision: str | None = None
    target: str | None = None
    profile: str


class TaskService:
    def __init__(self, lab):
        self.lab = lab
        self.exp = lab.exp
        self.schemas = {}
        self.pending = set()
        self.jobs = {}
        router = APIRouter(prefix="/api/studio/{key}")
        for route, handler in {"index": self.index, "load": self.load, "save": self.save, "import": self.convert,
                               "upload": self.upload, "run": self.run, "cancel": self.cancel}.items():
            router.add_api_route("/" + route, handler, methods=["POST"])
        for route, handler in {"input": self.image, "status": self.status, "asset": self.asset,
                               "log": self.log}.items():
            router.add_api_route("/" + route, handler, methods=["GET"])
        lab.app.include_router(router)
        atexit.register(self.close)

    def close(self):
        for job in list(self.jobs.values()):
            job.cancel()

    def running(self, root=None):
        return any(j.state == "running" and (root is None or j.root == root.resolve())
                   for j in self.jobs.values())

    def busy(self, root=None):
        return self.running(root) or (bool(self.pending) if root is None else root.resolve() in self.pending)

    def root(self, key):
        path = self.lab.directory(key).resolve()
        if not self.exp.inside(path, "project.toml").is_file():
            raise HTTPException(404, "项目已移动，请返回项目库刷新")
        return path

    def context(self, root):
        cfg = self.lab.settings()
        if not (Path(cfg.get("python", "")).is_file() and (Path(cfg.get("runtime", "")) / "custom_nodes/koiforge_kkm/pipeline.py").is_file()):
            raise ValueError("请检查便携版内的 Python 与节点运行目录是否完整")
        names = self.lab.node_selection(root)
        missing = set(names) - set(self.lab.installed_nodes(cfg))
        if missing:
            raise ValueError("缺少节点包，请在项目详情核对 " + "、".join(sorted(missing)))
        for sub in ("user", "input", "output"):
            self.exp.inside(root, sub).mkdir(exist_ok=True)
        profile = flows.digest(json.dumps([str(root), cfg["python"], cfg["runtime"], names]).encode())
        return cfg, names, profile

    def schema(self, root, profile):
        cfg, names, current = self.context(root)
        if profile != current or current not in self.schemas:
            raise HTTPException(409, "项目或节点选择已更改，请先导出草稿并刷新工作台")
        return cfg, names, self.schemas[current]["nodes"]

    def index(self, key: str, refresh: bool = False):
        with self.lab.lock:
            root = self.root(key)
            cfg, names, profile = self.context(root)
            info = tomllib.loads((root / "project.toml").read_text("utf8"))
            images = storage.images(root, self.exp)
            scan = refresh or profile not in self.schemas
            if scan:
                if self.lab.package_lock.locked() or root in self.pending:
                    raise HTTPException(409, "该项目正在扫描节点或管理节点包，请稍后重试")
                self.pending.add(root)
        if scan:
            try:
                with tempfile.TemporaryDirectory(prefix="KoiForge-schema-") as temp:
                    result = jobs.catalogue(cfg, dict(project=str(root), temp=temp, names=names, images=images))
                with self.lab.lock:
                    self.schemas[profile] = result
            finally:
                with self.lab.lock:
                    self.pending.discard(root)
        with self.lab.lock:
            result = self.schemas[profile]
            pin = result["nodes"]["LoadImage"]["inputs"]["image"]
            pin.update(choices=images, default=images[0] if images else "")
            latest = next((j for j in reversed(self.jobs.values()) if j.root == root), None)
            return dict(name=info["name"], files=storage.files(root, self.exp), profile=profile,
                        job=latest.snapshot() if latest else None, **result)

    def load(self, key: str, profile: str, name: str, original: bool = False):
        with self.lab.lock:
            root = self.root(key)
            return storage.read(root, self.exp, name, self.schema(root, profile)[2], original)

    def convert(self, key: str, profile: str, name: str, data: dict):
        with self.lab.lock:
            storage.check_name(name)
            schema = self.schema(self.root(key), profile)[2]
            return flows.convert(json.dumps(data, ensure_ascii=False, allow_nan=False).encode(), name, schema)

    def save(self, key: str, draft: Draft):
        with self.lab.lock:
            root = self.root(key)
            specs = self.schema(root, draft.profile)[2]
            result = storage.save(root, self.exp, draft.name, draft.blueprint, specs, draft.revision)
            return dict(files=storage.files(root, self.exp), **result)

    def image(self, key: str, name: str):
        root = self.root(key)
        file = self.exp.inside(root, "input/" + name)
        if file.suffix.lower() not in storage.IMAGES or not file.is_file():
            raise HTTPException(404, "未找到项目图片")
        return FileResponse(file, headers={"X-Content-Type-Options": "nosniff"})

    async def upload(self, key: str, request: Request, name: str, profile: str):
        data = bytearray()
        async for part in request.stream():
            if len(part) + len(data) > 64 * 1024 * 1024:
                raise HTTPException(413, "图片不能超过 64 MiB")
            data.extend(part)
        try:
            with Image.open(BytesIO(data)) as im:
                ext = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp", "GIF": ".gif", "BMP": ".bmp"}.get(im.format)
                if not ext or im.width * im.height > 80_000_000:
                    raise ValueError("不支持的图片格式或尺寸")
                im.verify()
        except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
            raise HTTPException(400, "请选择有效的图片") from exc
        with self.lab.lock:
            root = self.root(key)
            spec = self.schema(root, profile)[2]
            stem = re.sub(r"[^\w .-]", "_", Path(name).stem).strip(" .")[:90] or "input"
            dest = self.exp.inside(root, "input/" + stem + ext)
            if dest.exists() or dest.is_reserved():
                dest = dest.with_name(stem + "-" + uuid4().hex[:8] + ext)
            with dest.open("xb") as handle:
                handle.write(data)
            pin = spec["LoadImage"]["inputs"]["image"]
            pin["choices"] = storage.images(root, self.exp)
            pin["default"] = pin["default"] or dest.name
            return dict(name=dest.name, images=pin["choices"])

    def run(self, key: str, draft: Draft):
        with self.lab.lock:
            root = self.root(key)
            if self.busy() or self.lab.package_lock.locked():
                raise HTTPException(409, "有工作流正在运行或节点包正在加载，请稍后重试")
            if self.lab.active():
                raise HTTPException(409, "请先停止当前任务，避免同时写入项目")
            cfg, names, specs = self.schema(root, draft.profile)
            bp = draft.blueprint
            if len(json.dumps(bp, ensure_ascii=False, allow_nan=False).encode()) > flows.MAX_BYTES:
                raise ValueError("工作流超过 8 MiB")
            scope = flows.run_scope(bp, specs, names, draft.target)
            temp = self.lab.ws.session_directory(root)
            if temp == root / "temp":
                temp.mkdir(exist_ok=True)
                temp = Path(tempfile.mkdtemp(dir=temp, prefix="head-task-"))
            images = storage.images(root, self.exp) if "LoadImage" in scope["owners"] else []
            params = dict(project=str(root), temp=str(temp), **scope, images=images,
                          blueprint=bp, target=draft.target)
            job = jobs.Job(root, draft.name, cfg, params)
            self.jobs[job.id] = job
            if len(self.jobs) > 16:
                self.jobs.pop(next(iter(self.jobs)))
            return {"id": job.id}

    def job(self, key, run):
        job = self.jobs.get(run)
        if not job or job.root != self.root(key):
            raise HTTPException(404, "找不到本项目的运行记录")
        return job

    def status(self, key: str, run: str, offset: int = 0):
        return self.job(key, run).snapshot(offset)

    def cancel(self, key: str, run: str):
        with self.lab.lock:
            self.job(key, run).cancel()
        return True

    def asset(self, key: str, run: str, area: str, name: str):
        file = self.job(key, run).asset(area, name, self.exp.inside)
        if not file.is_file():
            raise HTTPException(404, "预览文件已移动")
        return FileResponse(file, headers={"X-Content-Type-Options": "nosniff"})

    def log(self, key: str, run: str):
        file = self.job(key, run).log
        with file.open("rb") as stream:
            stream.seek(max(0, file.stat().st_size - 24000))
            return {"tail": stream.read().decode("utf-8", errors="replace")}

