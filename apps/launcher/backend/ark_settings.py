"""Local-only credentials for Studio. No model calls and no key-returning route."""
import json

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from integrations.head import studio_ark
from . import material_flow


BASE = "/api/role-studio/ark"
HEADERS = {"Cache-Control": "private, no-store"}
LIMIT = 8192


async def _body(request):
    # Avoid FastAPI's default validation response, which can echo the submitted input.
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "请使用工作台的方舟设置提交。", headers=HEADERS)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > LIMIT:
            raise HTTPException(413, "提交的方舟配置过长。", headers=HEADERS)
        data.extend(chunk)
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        raise HTTPException(400, "方舟配置格式无效。", headers=HEADERS) from None


def install(lab):
    if not getattr(lab, "formal", None):
        return

    def apply(action=None, *args):
        try:
            with lab.lock:
                if action:
                    action(*args)
                configured = bool(studio_ark.read())
        except (ValueError, OSError):
            raise HTTPException(503, "无法读写方舟配置，请检查 Windows 凭据管理器或重新保存密钥。",
                                headers=HEADERS) from None
        return JSONResponse(dict(configured=configured, endpoint=studio_ark.ENDPOINT,
                                 model=material_flow.MODEL), headers=HEADERS)

    @lab.app.get(BASE)
    def status():
        return apply()

    @lab.app.post(BASE + "/save")
    async def save(request: Request):
        values = await _body(request)
        if not isinstance(values, dict) or values.keys() != {"key"} or not studio_ark.valid(values["key"]):
            raise HTTPException(400, "请填写完整的方舟 API Key，不含空格、地址或 Bearer 前缀。", headers=HEADERS)
        return await run_in_threadpool(apply, studio_ark.save, values["key"])

    @lab.app.post(BASE + "/clear")
    async def clear(request: Request):
        if await _body(request) != {}:
            raise HTTPException(400, "请使用方舟设置中的清除操作。", headers=HEADERS)
        return await run_in_threadpool(apply, studio_ark.clear)
