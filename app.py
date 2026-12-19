import argparse
import asyncio
import base64
import json
import logging
import secrets
import sqlite3
import sys
import time
import webbrowser
from datetime import timedelta
from pathlib import Path
from weakref import WeakValueDictionary

from aiohttp import ClientSession, DummyCookieJar, web

from bank import Cache, Problem, Question, Settings
from billing import Bill, Ledger
from model import balance, check_model, list_models, solve
from libraries import EXPORTS

ROOT = Path(__file__).resolve().parent


def wrapper(origin, token, vision=False):
    fields = {"title": "${title}", "options": "${options}", "type": "${type}"}
    if vision:
        fields.update(images={"handler": "return e => Array.isArray(e.images) ? e.images : []"},
                      title={"handler": "return e => e.suggestion_title || e.title || ''"},
                      options={"handler": "return e => e.suggestion_options || e.options || ''"})
    return [{"name": "题栈 · 本地题库", "homepage": origin + "/", "url": origin + "/search",
             "method": "post", "type": "GM_xmlhttpRequest", "contentType": "json",
             "responseType": "json", "headers": {"Content-Type": "application/json", "X-OCS-Token": token},
             "data": fields,
             "handler": "return r => r.code === 1 ? [r.question, r.answer] : [r.msg, undefined]"}]


def parse_images(fields, enabled):
    images = fields.get("images", [])
    if not isinstance(images, list) or len(images) > 8:
        raise Problem("题目最多支持 8 张图片")
    if images and not enabled:
        raise Problem("图片题未启用，请检查服务设置和 OCS 配置")
    result = []
    for image in images:
        if not isinstance(image, str) or not image.startswith("data:image/") or ";base64," not in image:
            raise Problem("只接收内嵌的 Base64 图片")
        encoded = image.split(";base64,", 1)[1]
        try:
            data = base64.b64decode(encoded, validate=True)
        except ValueError:
            raise Problem("图片编码无效")
        if len(data) > 4*1024*1024:
            raise Problem("每张图不能超过 4 MiB")
        # Some OCS versions label all images PNG regardless of the actual bytes.
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            mime = "png"
        elif data.startswith(b"\xff\xd8\xff"):
            mime = "jpeg"
        elif data.startswith((b"GIF87a", b"GIF89a")):
            mime = "gif"
        elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
            mime = "webp"
        else:
            raise Problem("仅支持 PNG、JPEG、WebP 和 GIF")
        result.append(f"data:image/{mime};base64,{encoded}")
    return result


async def read_object(req):
    if req.content_type != "application/json":
        raise Problem("请发送 application/json")
    try:
        raw = await req.read()
        if len(raw) > 128*1024 and req.path not in ("/api/test", "/search"):
            raise Problem("请求过大")
        obj = json.loads(raw.decode())
        json.dumps(obj, ensure_ascii=False, allow_nan=False).encode()
        if isinstance(obj, dict):
            return obj
    except web.HTTPRequestEntityTooLarge:
        raise Problem("请求过大，含图片编码不能超过 12 MiB")
    except (ValueError, RecursionError):
        pass
    raise Problem("需要 UTF-8 JSON 对象")


class Server:
    def __init__(self, directory):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.settings = Settings(directory / "settings.json")
        self.cache = Cache(directory / "cache.sqlite3")
        self.ledger = Ledger(self.cache)
        self.billing_errors = 0
        self.slots = asyncio.Semaphore(4)
        self.locks = WeakValueDictionary()
        self.recent = []
        self.details = []
        self.paused = False
        self.restarting = False
        self.tray = None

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
            # OCS probes the configured URL with HEAD (or GET), without wrapper headers.
            if req.method not in ("HEAD", "GET") and not secrets.compare_digest(
                    req.headers.get("X-OCS-Token", "").encode(), self.settings.cfg["token"].encode()):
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
            if not self.settings.cfg["dashboard"]:
                self.details.clear()
        return web.json_response(dict(settings=self.settings.public(), origin="http://" + req.host,
                                      recent=self.recent, total=self.cache.count(), paused=self.paused,
                                      tray=bool(self.tray and self.tray.window)))

    async def dashboard(self, req):
        if req.method == "DELETE":
            self.details.clear()
        return web.json_response({"items": self.details, "enabled": self.settings.cfg["dashboard"]})

    async def costs(self, req):
        try:
            days = int(req.query.get("days", "7"))
            page = int(req.query.get("page", "1"))
        except ValueError:
            raise Problem("无效的费用统计参数") from None
        report = await asyncio.to_thread(self.ledger.report, days, page)
        return web.json_response(dict(report, write_errors=self.billing_errors))

    async def account(self, req):
        ident = req.query.get("profile", self.settings.active)
        if ident not in self.settings.profiles:
            raise Problem("模型配置已变更，请刷新页面")
        return web.json_response(await balance(self.session, self.settings.profiles[ident]))

    async def provider(self, req):
        cfg = self.settings.profile(await read_object(req))
        if req.path == "/api/models":
            return web.json_response({"models": await list_models(self.session, cfg)})
        return web.json_response(await check_model(self.session, cfg))

    async def libraries(self, req):
        return web.json_response(EXPORTS)

    async def ocs(self, req):
        cfg = self.settings.cfg
        return web.json_response(wrapper("http://" + req.host, cfg["token"], cfg["vision"]))

    async def cache_api(self, req):
        if req.method == "GET":
            page = req.query.get("page", "1")
            if not page.isdecimal() or not 1 <= len(page) <= 7 or int(page) < 1:
                raise Problem("页码无效")
            return web.json_response(self.cache.listing(req.query.get("q", "")[:300], int(page)))
        if req.method == "PATCH":
            fields = await read_object(req)
            self.cache.correct(int(req.match_info["id"]), fields.get("answer"))
        elif req.method == "DELETE":
            self.cache.remove(int(req.match_info["id"]))
        else:
            fields = await read_object(req)
            q = Question.parse(fields)
            self.cache.put(q, q.answer(fields.get("answer")), "手动")
        return web.json_response({"ok": True})

    async def answer(self, cfg, review_cfg, q, images, record, bill):
        if cfg["mode"] != "model":
            hit, match, bill.answer_id = self.cache.lookup(q, cfg["shuffle"])
            if hit is not None:
                return hit, "cache", [], {"match": match}
            if cfg["mode"] == "offline":
                raise Problem("仅查缓存，未收录此题")
        async with self.slots:
            answer, trace = await solve(self.session, cfg, q, images, record)
            meta = {}
            author = cfg["model"]
            if review_cfg:
                reviewer = review_cfg["model"]
                try:
                    final, _ = await solve(self.session, review_cfg, q, images, record, draft=answer)
                except Problem as e:
                    raise Problem(f"二次复核失败，未更新缓存。{e}") from None
                same = answer == final
                if q.type == "multiple" and not same:
                    same = set(answer.split("#")) == set(final.split("#"))
                meta["review"] = "confirmed" if same else "corrected"
                answer = answer if same else final
                author += " · 复核 " + reviewer
            bill.answer_id = self.cache.put(q, answer, author)
            return answer, "model", trace, meta

    async def probe(self, req):
        return web.Response(text="OK")

    async def search(self, req):
        if self.paused:
            raise Problem("题栈已暂停，请在托盘或管理页恢复服务")
        fields = await read_object(req)
        cfg = self.settings.cfg
        images = parse_images(fields, cfg["vision"])
        q = Question.parse(fields, images)
        if images and cfg["vision_model"]:
            cfg = {**cfg, "model": cfg["vision_model"]}
        review_cfg = self.settings.review_config(cfg, bool(images)) if cfg["review"] else None
        redact = (cfg["key"], cfg["search_key"], cfg["token"], review_cfg["key"] if review_cfg else "")
        start = time.monotonic()
        bill = Bill(cfg)
        entry = {"time": time.strftime("%H:%M:%S"), "title": q.title[:100], "source": "error"}
        detail = None
        if cfg["dashboard"]:
            detail = dict(id=secrets.token_hex(6), time=entry["time"], title=q.title, options=q.options,
                          images=len(images), protocol=cfg["protocol"], model=cfg["model"],
                          source="pending", events=[])
            self.details.insert(0, detail)
            del self.details[20:]

        def record(kind, began, **data):
            if kind == "review":
                data["protocol"] = review_cfg["protocol"]
            bill.record(kind, data, bill.at + timedelta(seconds=began-start),
                        review_cfg if kind == "review" else None)
            if detail is None or detail not in self.details:
                return
            event = {"kind": kind, "ms": round((time.monotonic()-began)*1000)}
            for key, value in data.items():
                text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
                for secret in redact:
                    if secret:
                        text = text.replace(secret, "[已隐藏]")
                event[key] = text[:16000] + ("…（截断）" if len(text) > 16000 else "")
            if kind == "tool" and detail["events"] and detail["events"][-1]["kind"] == "calling":
                detail["events"][-1] = event
            else:
                detail["events"].append(event)
        # Serialize matching cache lookups and recheck SQLite after waiting.
        permutation = q.permutation if cfg["shuffle"] else None
        lock_key = (q.type, q.title, permutation) if permutation else q.key
        lock = self.locks.setdefault(lock_key, asyncio.Lock()) if cfg["mode"] == "cache" else asyncio.Lock()
        try:
            async with asyncio.timeout(cfg["timeout"]):
                async with lock:
                    answer, source, trace, meta = await self.answer(cfg, review_cfg, q, images, record, bill)
            entry.update(source=source, tools=trace, **meta)
            if detail:
                detail.update(answer=answer, **meta)
            return web.json_response({"code": 1, "question": q.title, "answer": answer,
                                      "source": source, "tools": trace, **meta})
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
            try:
                entry["cost"] = self.ledger.save(bill, entry["source"])
            except sqlite3.Error:
                self.billing_errors += 1
                logging.error("无法保存费用记录")
            if detail:
                detail.update(ms=entry["ms"], source=entry["source"], error=entry.get("msg", ""),
                              cost=entry.get("cost"))
            self.recent.insert(0, entry)
            del self.recent[10:]

    async def static(self, req):
        return web.FileResponse(ROOT / "web" / (req.path[1:] or "index.html"))

    def control(self, action):
        if action in ("toggle", "pause", "resume"):
            self.paused = not self.paused if action == "toggle" else action == "pause"
            if self.tray:
                self.tray.refresh()
            return
        self.restarting = action == "restart"
        def shutdown():
            raise web.GracefulExit()
        asyncio.get_running_loop().call_later(0.3, shutdown)

    async def manage(self, req):
        await read_object(req)
        self.control(req.match_info["action"])
        return web.json_response({"ok": True, "paused": self.paused,
                                  "port": getattr(self, "override_port", None) or self.settings.cfg["port"]})

    def app(self):
        app = web.Application(middlewares=[self.guard], client_max_size=12*1024*1024)
        app.cleanup_ctx.append(self.clients)
        for path in ("/", "/app.js", "/app.css", "/logo.svg"):
            app.router.add_get(path, self.static)
        app.router.add_get("/api/config", self.config)
        app.router.add_put("/api/config", self.config)
        app.router.add_get("/api/ocs", self.ocs)
        app.router.add_get("/api/cache", self.cache_api)
        app.router.add_post("/api/cache", self.cache_api)
        app.router.add_delete(r"/api/cache/{id:\d{1,18}}", self.cache_api)
        app.router.add_patch(r"/api/cache/{id:\d{1,18}}", self.cache_api)
        app.router.add_get("/api/dashboard", self.dashboard)
        app.router.add_get("/api/costs", self.costs)
        app.router.add_get("/api/balance", self.account)
        app.router.add_post("/api/models", self.provider)
        app.router.add_post("/api/check-model", self.provider)
        app.router.add_get("/api/libraries", self.libraries)
        app.router.add_delete("/api/dashboard", self.dashboard)
        app.router.add_post("/api/test", self.search)
        app.router.add_post("/api/{action:stop|pause|resume|restart}", self.manage)
        app.router.add_get("/search", self.probe)  # aiohttp also registers HEAD
        app.router.add_post("/search", self.search)
        return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="题栈 · 本地 OCS 题库")
    parser.add_argument("--port", type=int, help="临时覆盖端口，不改写设置")
    parser.add_argument("--open", action="store_true", help="启动后打开管理页")
    parser.add_argument("--no-tray", action="store_true", help="不显示 Windows 托盘图标")
    args = parser.parse_args()
    while True:
        server = Server(ROOT / "data")
        server.override_port = args.port
        port = server.settings.cfg["port"] if args.port is None else args.port
        if not 1 <= port <= 65535:
            parser.error("端口应在 1 到 65535 之间")
        url = f"http://127.0.0.1:{port}/"

        def ready(_):
            print(f"题栈已启动  {url}  按 Ctrl+C 停止", flush=True)
            if sys.platform == "win32" and not args.no_tray:
                from tray import Tray
                server.tray = Tray(server, asyncio.get_running_loop(), url)
                server.tray.start()
            if args.open:
                webbrowser.open(url)

        try:
            web.run_app(server.app(), host="127.0.0.1", port=port, print=ready, access_log=None)
        except OSError as e:
            if args.open and sys.platform == "win32":
                import ctypes
                ctypes.windll.user32.MessageBoxW(0, f"无法绑定 {url}，请检查是否已启动或端口被占用。", "题栈", 48)
            raise SystemExit(f"无法绑定 {url}，请改用 python app.py --port 17861。{e}")
        finally:
            if server.tray:
                server.tray.close()
        if not server.restarting:
            break
        args.open = False
