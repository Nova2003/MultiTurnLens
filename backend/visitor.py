"""Session boundary for the optional public entry point."""
import os
from pathlib import Path
from urllib.parse import urlsplit

from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from multiturnlens_core import workspaces


MAX_BODY = 8 * 1024 * 1024


class PublicBodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if not workspaces.origin() or scope["type"] != "http":
            return await self.app(scope, receive, send)
        length = dict(scope["headers"]).get(b"content-length", b"0")
        if not length.isdigit() or len(length) > 16 or int(length) > MAX_BODY:
            return await JSONResponse({"detail": "单次提交最多 8 MB，请分批导入。"}, 413)(scope, receive, send)
        total = 0

        async def limited_receive():
            nonlocal total
            message = await receive()
            total += len(message.get("body", b""))
            if total > MAX_BODY:
                raise HTTPException(413, "单次提交最多 8 MB，请分批导入。")
            return message

        return await self.app(scope, limited_receive, send)


def validate_config():
    url = urlsplit(workspaces.origin())
    if url.scheme != "https" or not url.hostname or url.netloc != url.hostname or url.path or url.query or url.fragment:
        raise RuntimeError("请设置访客工作台的完整 HTTPS 来源地址。")
    path = Path(os.environ.get("MULTITURNLENS_DATA_DIR", ""))
    if not path.is_absolute():
        raise RuntimeError("请为访客工作区指定独立的绝对路径。")
    workspaces.root().mkdir(parents=True, exist_ok=True, mode=0o700)


async def dispatch(request, call_next):
    origin = workspaces.origin()
    host = request.url.hostname
    if host not in (urlsplit(origin).hostname, "localhost", "127.0.0.1"):
        return JSONResponse({"detail": "访问域名不正确"}, 403)
    if request.method not in ("GET", "HEAD") and request.headers.get("origin") != origin:
        return JSONResponse({"detail": "请从本站页面提交操作"}, 403)
    path = request.url.path
    if path == "/healthz":
        return JSONResponse({"service": "multiturnlens-visitor", "origin": origin})
    if not (path.startswith("/api/") or path in ("/", "/index.html")):
        return await call_next(request)
    token = request.cookies.get(workspaces.COOKIE)
    folder = workspaces.lookup(token)
    new_token = None
    if folder is None:
        if path.startswith("/api/"):
            return JSONResponse({"detail": "请刷新首页建立访客工作区，并允许本站保存 Cookie。"}, 401)
        if request.method == "GET":
            try:
                new_token = workspaces.new_visitor()
            except ValueError as exc:
                return JSONResponse({"detail": str(exc)}, 503)
            folder = workspaces.lookup(new_token)
    scope = workspaces.current.set(folder)
    try:
        if path.startswith("/api/"):
            await run_in_threadpool(workspaces.prepare)
        response = await call_next(request)
    finally:
        workspaces.current.reset(scope)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    if new_token:
        response.set_cookie(workspaces.COOKIE, new_token, max_age=365 * 86400,
                            secure=True, httponly=True, samesite="strict", path="/")
    return response
