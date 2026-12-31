"""Head application. Own its HTTP process, project index, job scheduler and workspace."""
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import threading

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from apps.launcher.backend import character_pilot as pilot, experiments, role_studio, workspace
from apps.head.tasks.service import Draft, TaskService
from .handoff import install as install_handoff


class HeadEngine(TaskService):
    """Do not let an edited M0 draft write non-head modules in the common library."""
    M0 = {"KFM0Pair", "KFM0Head", "KFM0Source", "KFM0Upstream", "KFM0ModuleSave",
          "KFM0V2", "KFM0Fusion", "KFM0Labels", "KFM0Detail", "KFM0Merge",
          "LoadImage", "PreviewImage", "PreviewAny"}

    def index(self, key: str, refresh: bool = False):
        data = super().index(key, refresh)
        if self.root(key).name == pilot.PROJECT:
            data["nodes"] = {k: v for k, v in data["nodes"].items() if k in self.M0}
        return data

    def run(self, key: str, draft: Draft):
        if self.root(key).name == pilot.PROJECT:
            for node in draft.blueprint.get("nodes", []):
                kind, data = node["type"], node.get("data", {})
                if kind not in self.M0 or (
                    kind in ("KFM0ModuleSave", "KFM0Upstream") and data.get("模块") not in pilot.PARTS[:3]
                ) or (kind == "KFM0Merge" and any(data.get(p) != "跳过" for p in pilot.PARTS[3:])):
                    raise HTTPException(400, "头壳程序仅支持原图、光头分区和五官")
        return super().run(key, draft)


class Head:
    exp = experiments
    ws = workspace

    def __init__(self, repo, config, url):
        self.home = Path(config["workspace"])
        self.repo = repo
        self.formal = config
        self.lock = threading.RLock()
        self.package_lock = threading.Lock()
        self.pending = 0
        self.stopping = False
        self.read()

        @asynccontextmanager
        async def lifespan(app):
            try:
                yield
            finally:
                self.studio.close()

        app = self.app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, lifespan=lifespan)

        @app.middleware("http")
        async def local(request: Request, call_next):
            if str(request.base_url).rstrip("/") != url or (request.method != "GET" and (
                    request.headers.get("origin") != url or request.headers.get("x-koiforge") != "lab")):
                return JSONResponse({"detail": "仅允许本机头壳工作台访问"}, 403)
            if self.stopping:
                return JSONResponse({"detail": "头壳工作台正在退出"}, 503)
            if not config.get("configured", True) and (
                request.url.path.startswith(("/api/studio/", "/api/role-studio/ark"))
                or request.method != "GET" and request.url.path not in (
                    "/api/role-studio/create", "/api/character-pilot/select", "/api/head/stop")
            ):
                return JSONResponse({"detail": "本地素材库模式未接入制作引擎"}, 503)
            if request.url.path in ("/api/character-pilot/export", "/api/material-studio/mesh"):
                return JSONResponse({"detail": "此操作不属于头壳工作台"}, 404)
            write = request.method != "GET" and request.url.path != "/api/head/stop"
            self.pending += write
            try:
                response = await call_next(request)
                response.headers["X-KoiForge-Head"] = repo.name
                if request.url.path in ("/", "/index.html") or request.url.path.startswith("/api/"):
                    response.headers["Cache-Control"] = "private, no-store"
                return response
            finally:
                self.pending -= write

        @app.exception_handler(ValueError)
        @app.exception_handler(OSError)
        async def invalid(request, exc):
            return JSONResponse({"detail": str(exc)}, 400)

        @app.get("/api/library")
        def library():
            return dict(edition="head", release=repo.name, home=str(self.home), active=None, configured=config.get("configured", True),
                        projects=[dict(id=k, name=Path(p).name) for k, p in self.read().items()])

        @app.post("/api/{key}/blueprints")
        def blueprints(key: str):
            os.startfile(pilot.store.safe(self.directory(key), "blueprints"))
            return True

        @app.post("/api/{key}/output")
        def output(key: str):
            os.startfile(pilot.store.safe(self.directory(key), "output"))
            return True

        self.studio = HeadEngine(self)
        pilot.install(self, head_only=True)
        role_studio.install(self)
        install_handoff(self)

    def mount(self):
        self.app.mount("/", StaticFiles(directory=self.repo / "apps/head/frontend/dist", html=True))

    def read(self):
        projects = workspace.read_index(workspace.index_path(self.home))
        if len(projects) != 2 or projects != self.formal["projects"]:
            raise ValueError("头壳工作区的项目登记已变化")
        for key, raw in projects.items():
            path = Path(raw)
            if (path != self.home / "projects" / path.name or path.resolve(strict=True) != path or
                    pilot.store.registered_project(self.home, path) != key):
                raise ValueError("头壳项目目录与独立工作区不符")
            for sub in ("blueprints", "output", "input", "user"):
                pilot.store.safe(path, sub)
        return projects

    def directory(self, key):
        projects = self.read()
        if key not in projects:
            raise HTTPException(404, "不属于头壳工作台的项目")
        return Path(projects[key])

    def settings(self):
        return {name: self.formal[name] for name in ("runtime", "python")}

    def node_selection(self, path):
        names = json.loads(pilot.store.safe(path, ".koiforge-nodes.json").read_bytes())
        if isinstance(names, list) and path.name == pilot.PROJECT:
            # The original M0 profile includes the main application's delivery nodes.
            names = [n for n in names if n != "koiforge_m0_pack"]
        if not isinstance(names, list) or not names or any(n not in self.formal["nodes"] for n in names):
            raise ValueError("头壳工作台节点登记不符")
        return names

    def installed_nodes(self, cfg):
        return [n for n in self.formal["nodes"] if (Path(cfg["runtime"]) / "custom_nodes" / n / "__init__.py").is_file()]

    def active(self):
        return False

    def busy(self):
        with self.lock:
            return bool(self.pending or self.studio.busy() or any(
                t.get("state") == "running" for t in self.app.state.role_tasks.values()))
