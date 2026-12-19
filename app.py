import argparse
import asyncio
import json
import logging
import secrets
import time
import webbrowser
from pathlib import Path
from weakref import WeakValueDictionary

from aiohttp import ClientSession, DummyCookieJar, web

from bank import Cache, Problem, Question, Settings
from model import solve

ROOT = Path(__file__).resolve().parent


def wrapper(origin, token):
    return [{"name": "题栈 · 本地题库", "homepage": origin + "/", "url": origin + "/search",
             "method": "post", "type": "GM_xmlhttpRequest", "contentType": "json",
             "responseType": "json", "headers": {"Content-Type": "application/json", "X-OCS-Token": token},
             "data": {"title": "${title}", "options": "${options}", "type": "${type}"},
             "handler": "return r => r.code === 1 ? [r.question, r.answer] : [r.msg, undefined]"}]


async def read_object(req):
    if req.content_type != "application/json":
        raise Problem("请发送 application/json")
    try:
        obj = json.loads((await req.read()).decode())
        json.dumps(obj, ensure_ascii=False, allow_nan=False).encode()
        if isinstance(obj, dict):
            return obj
    except (ValueError, RecursionError):
        pass
    raise Problem("需要 UTF-8 JSON 对象")


class Server:
    def __init__(self, directory):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.settings = Settings(directory / "settings.json")
        self.cache = Cache(directory / "cache.sqlite3")
        self.slots = asyncio.Semaphore(4)
        self.locks = WeakValueDictionary()
        self.recent = []

    async def clients(self, app):
        async with ClientSession(cookie_jar=DummyCookieJar()) as self.session:
            yield

    @web.middleware
    async def guard(self, req, handler):
        port = req.transport.get_extra_info("sockname")[1]
        if req.host != f"127.0.0.1:{port}" and not (port == 80 and req.host == "127.0.0.1"):
            raise web.HTTPForbidden()
        origin = "http://" + req.host
        if req.path == "/search":
            if not secrets.compare_digest(req.headers.get("X-OCS-Token", "").encode(),
                                          self.settings.cfg["token"].encode()):
                raise web.HTTPForbidden(text="OCS 令牌无效，请重新复制配置")
        else:
            if req.headers.get("Origin", origin) != origin:
                raise web.HTTPForbidden()
            if req.path.startswith("/api/") and req.headers.get("X-Local-UI") != "1":
                raise web.HTTPForbidden()
        try:
            response = await handler(req)
        except Problem as ex:
            response = web.json_response({"code": 0, "msg": str(ex)}, status=200 if req.path == "/search" else 400)
        response.headers.update({"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",
                                 "Referrer-Policy": "no-referrer"})
        return response

    async def config(self, req):
        if req.method == "PUT":
            self.settings.save(await read_object(req))
        return web.json_response(dict(settings=self.settings.public(), origin="http://" + req.host,
                                      recent=self.recent, total=self.cache.count()))

    async def ocs(self, req):
        return web.json_response(wrapper("http://" + req.host, self.settings.cfg["token"]))

    async def cache_api(self, req):
        if req.method == "GET":
            page = req.query.get("page", "1")
            if not page.isdecimal() or not 1 <= len(page) <= 7 or int(page) < 1:
                raise Problem("页码无效")
            return web.json_response(self.cache.listing(req.query.get("q", "")[:300], int(page)))
        if req.method == "DELETE":
            self.cache.remove(int(req.match_info["id"]))
        else:
            fields = await read_object(req)
            q = Question.parse(fields)
            self.cache.put(q, q.answer(fields.get("answer")), "手动")
        return web.json_response({"ok": True})

    async def answer(self, cfg, q):
        if cfg["mode"] != "model":
            hit = self.cache.lookup(q)
            if hit is not None:
                return hit, "cache", []
            if cfg["mode"] == "offline":
                raise Problem("仅查缓存，未收录此题")
        async with self.slots:
            answer, trace = await solve(self.session, cfg, q)
            self.cache.put(q, answer, cfg["model"])
            return answer, "model", trace

    async def search(self, req):
        q = Question.parse(await read_object(req))
        cfg = self.settings.cfg
        start = time.monotonic()
        entry = {"time": time.strftime("%H:%M:%S"), "title": q.title[:100], "source": "error"}
        # Serialize matching cache lookups and recheck SQLite after waiting.
        lock = self.locks.setdefault(q.key, asyncio.Lock()) if cfg["mode"] == "cache" else asyncio.Lock()
        try:
            async with asyncio.timeout(cfg["timeout"]):
                async with lock:
                    answer, source, trace = await self.answer(cfg, q)
            entry.update(source=source, tools=trace)
            return web.json_response({"code": 1, "question": q.title, "answer": answer,
                                      "source": source, "tools": trace})
        except TimeoutError:
            entry["msg"] = "答题超时，请检查模型响应速度或调整超时设置"
            raise Problem(entry["msg"])
        except Problem as e:
            entry["msg"] = str(e)
            raise
        except Exception as e:
            logging.error("答题异常 %s", type(e).__name__)
            entry["msg"] = "本地服务异常，请检查数据库或服务设置"
            raise Problem(entry["msg"]) from None
        finally:
            entry["ms"] = round((time.monotonic()-start)*1000)
            self.recent.insert(0, entry)
            del self.recent[10:]

    async def static(self, req):
        return web.FileResponse(ROOT / "web" / (req.path[1:] or "index.html"))

    async def stop(self, req):
        await read_object(req)
        def shutdown():
            raise web.GracefulExit()
        asyncio.get_running_loop().call_later(0.3, shutdown)
        return web.json_response({"ok": True})

    def app(self):
        app = web.Application(middlewares=[self.guard], client_max_size=128*1024)
        app.cleanup_ctx.append(self.clients)
        for path in ("/", "/app.js", "/app.css", "/logo.svg"):
            app.router.add_get(path, self.static)
        app.router.add_get("/api/config", self.config)
        app.router.add_put("/api/config", self.config)
        app.router.add_get("/api/ocs", self.ocs)
        app.router.add_get("/api/cache", self.cache_api)
        app.router.add_post("/api/cache", self.cache_api)
        app.router.add_delete(r"/api/cache/{id:\d{1,18}}", self.cache_api)
        app.router.add_post("/api/test", self.search)
        app.router.add_post("/api/stop", self.stop)
        app.router.add_post("/search", self.search)
        return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="题栈 · 本地 OCS 题库")
    parser.add_argument("--port", type=int, help="临时覆盖端口，不改写设置")
    parser.add_argument("--open", action="store_true", help="启动后打开管理页")
    args = parser.parse_args()
    server = Server(ROOT / "data")
    port = server.settings.cfg["port"] if args.port is None else args.port
    if not 1 <= port <= 65535:
        parser.error("端口应在 1 到 65535 之间")
    url = f"http://127.0.0.1:{port}/"

    def ready(_):
        print(f"题栈已启动  {url}  按 Ctrl+C 停止", flush=True)
        if args.open:
            webbrowser.open(url)

    try:
        web.run_app(server.app(), host="127.0.0.1", port=port, print=ready, access_log=None)
    except OSError as e:
        raise SystemExit(f"无法绑定 {url}，请改用 python app.py --port 17861。{e}")
