import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from app import Server, wrapper
from bank import DEFAULTS, Problem, Question, Settings, secure
from billing import BEIJING, Bill, Ledger, peak, tokens
from model import parse_answer, web_search, parameters, conversation, solve
from sandbox import calculate

UI = {"X-Local-UI": "1"}
PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR0kAAAAASUVORK5CYII="
Q = {"type": "multiple", "title": "下列哪些数是质数？", "options": "A. 2\nB. 4\nC. 5\nD. 9"}


class UnitTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_tray_commands(self):
        from unittest.mock import Mock
        from tray import Tray, c
        menu = Tray(Mock(), Mock(), "http://127.0.0.1:17860/")
        for cmd, action in [(6, "toggle"), (7, "restart"), (8, "stop")]:
            menu.dispatch(None, c.WM_COMMAND, cmd, 0)
            menu.loop.call_soon_threadsafe.assert_called_with(menu.server.control, action)
        with patch("tray.webbrowser.open") as launch:
            menu.dispatch(None, c.WM_COMMAND, 2, 0)
            launch.assert_called_once_with(menu.url+"#settings")
            menu.dispatch(None, c.WM_COMMAND, 5, 0)
            launch.assert_called_with(menu.url+"#costs")

    def test_beijing_peak(self):
        monday = datetime(2026, 12, 21, tzinfo=BEIJING)
        for h in range(24):
            self.assertEqual(peak(monday.replace(hour=h)), h in (9,10,11,14,15,16,17))
        self.assertFalse(peak(datetime(2026, 12, 20, 10, tzinfo=BEIJING)))
        self.assertFalse(peak(datetime(2027, 2, 8, 10, tzinfo=BEIJING)))

    def test_usage_protocols(self):
        self.assertEqual(tokens(dict(input_tokens=10, cache_creation_input_tokens=2,
            cache_read_input_tokens=8, output_tokens=3), "anthropic"), (8,12,3,None,False))
        self.assertEqual(tokens(dict(prompt_tokens=20, prompt_cache_miss_tokens=12,
            completion_tokens=3), "chat"), (8,12,3,None,False))
        self.assertEqual(tokens(dict(input_tokens=20, output_tokens=3), "responses"), (0,20,3,None,True))
        with self.assertRaises(ValueError):
            tokens(dict(prompt_tokens=10,prompt_cache_hit_tokens=11,completion_tokens=5), "chat")

    def test_multiple_rounds_and_search_cost(self):
        at = datetime(2026, 12, 19, 22, tzinfo=BEIJING)
        bill = Bill(dict(base="https://api.deepseek.com",protocol="responses"),at)
        for total,hit,out,think in [(615,384,396,343),(4245,896,130,122)]:
            usage = dict(input_tokens=total,input_tokens_details=dict(cached_tokens=hit),
                         output_tokens=out,output_tokens_details=dict(reasoning_tokens=think))
            bill.record("model",dict(model="deepseek-flash",usage=usage),at)
        for result in ["[]","Error: failed",'[{"title":"private text"}]']:
            bill.record("tool",dict(provider="deepseek",result=result),at)
        self.assertEqual(sum(p["fee"] for p in bill.parts),1070960)
        self.assertNotIn("private text",str(bill.parts))

    def test_pro_peak_cost(self):
        at = datetime(2026,12,21,10,tzinfo=BEIJING)
        bill = Bill(dict(base="https://api.deepseek.com", protocol="chat"),at)
        usage = dict(prompt_tokens=6,prompt_cache_hit_tokens=4,completion_tokens=3)
        bill.record("review",dict(model="deepseek-v4-pro",usage=usage),at)
        self.assertEqual(bill.parts[0]["fee"],2*(4*15+2*450+3*1350))

    def test_whitelist(self):
        self.assertEqual(calculate("from statistics import mean\nprint(mean([1,3]))","statistics.mean"), "2")
        for code in ["import statistics as s\nprint(s.mode([1]))","import math","import os",
                     "import statistics as s\ns = mean", "import statistics as s\nprint(s.__dict__)"]:
            self.assertIn("Error",calculate(code,"statistics.mean"))
        with self.assertRaises(ValueError):
            calculate("print(1)", "os")

    def test_scipy(self):
        import importlib.util
        if not importlib.util.find_spec("scipy"):
            self.skipTest("SciPy is optional")
        value = calculate("from scipy.integrate import quad\nimport numpy as np\nprint(round(quad(lambda x: np.sin(x),0,np.pi)[0]))",
                          "scipy.integrate.quad, numpy.sin, numpy.pi")
        self.assertEqual(value, "2")
        self.assertIn("Error", calculate("import numpy as np\nnp.load('a.npy')","numpy"))

    def test_deepseek_profiles(self):
        cfg=dict(DEFAULTS,base="https://api.deepseek.com",model="deepseek-flash",
                 temperature=.1,frequency_penalty=1,thinking="enabled",effort="max",top_p=.5)
        for protocol in ("chat","anthropic","responses"):
            cfg["protocol"]=protocol
            url,_,b,_,_=conversation(cfg,Question.parse(Q),[])
            self.assertNotIn("temperature",b)
            self.assertNotIn("frequency_penalty",b)
            self.assertEqual(b["top_p"],.95)
            if protocol=="chat":
                self.assertEqual(b["reasoning_effort"],"max")
                self.assertEqual(b["thinking"]["type"],"enabled")
            elif protocol=="anthropic":
                self.assertEqual(b["output_config"]["effort"],"max")
                self.assertEqual(url,"https://api.deepseek.com/anthropic/v1/messages")
            else:
                self.assertNotIn("include",b)
                self.assertEqual(b["reasoning"]["effort"],"max")
        disabled=parameters(dict(cfg,protocol="chat",thinking="disabled"))
        self.assertNotIn("reasoning_effort",disabled)
        self.assertEqual(disabled["temperature"],.1)

    def test_gpt_profiles(self):
        cfg=dict(DEFAULTS,model="gpt-5.4",thinking="enabled",effort="high",temperature=.8,
                 max_tokens=2000,verbosity="low",summary=True)
        chat=parameters(cfg)
        self.assertEqual(chat["reasoning_effort"],"high")
        self.assertEqual(chat["max_completion_tokens"],2000)
        self.assertNotIn("temperature",chat)
        res=parameters(dict(cfg,protocol="responses"))
        self.assertEqual(res["reasoning"],{"summary":"auto","effort":"high"})
        self.assertEqual(res["text"]["verbosity"],"low")
        self.assertEqual(res["max_output_tokens"],2000)
        self.assertFalse(res["store"])
        self.assertEqual(parameters(dict(cfg,thinking="disabled"))["reasoning_effort"],"none")

    def test_types(self):
        self.assertEqual(Question.parse(Q).answer(["A","C"]), "2#5")
        self.assertEqual(Question.parse(dict(Q,type="single")).answer(["4"]), "4")
        self.assertEqual(Question.parse(dict(Q,type="judgement")).answer(["对"]), "正确")
        self.assertEqual(Question.parse(dict(Q,type="completion")).answer(["a","a"]), "a#a")
        self.assertEqual(Question.parse(dict(Q,type="unknown")).answer(["C#"]), "C#")
        with self.assertRaises(Problem):
            Question.parse(Q).answer(["E"])
        with self.assertRaises(Problem):
            Question.parse(dict(Q,type="single")).answer(["A","C"])

    def test_output(self):
        q = Question.parse(Q)
        self.assertEqual(parse_answer(q, '<think>…</think>' + chr(96)*3+'json\n{"answers":["2","5"]}\n'+chr(96)*3), "2#5")
        for bad in ['{"answers":[]}', '不知道', '{}', 'null', None]:
            with self.assertRaises(Problem):
                parse_answer(q, bad)

    def test_sandbox(self):
        self.assertEqual(calculate("import math\nprint(sum(math.factorial(x) for x in range(5)))"), "34")
        for code in ["open('settings.json')", "import os", "print((1).__class__)", "eval('123')",
                     "print('a'*5000)", "print([1]*100000000)"]:
            self.assertIn("Error", calculate(code))

    def test_deadline(self):
        self.assertIn("Error", calculate("while True: pass"))


class Integration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s = Server(Path(self.tmp.name))
        self.client = TestClient(TestServer(self.s.app()))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.calls = []
        self.reply = {"content": '{"answers":["2","5"]}'}
        self.do_tools = False

        async def model(req):
            data = await req.json()
            self.calls.append((data, req.headers.get("Authorization")))
            msg = self.reply
            if self.do_tools and len(data["messages"]) == 2:
                msg = dict(role="assistant",content=None,reasoning_content="test",tool_calls=[
                    dict(id="one",type="function",function=dict(name="run_python",arguments=json.dumps({"code":"print(2+3)"}))),
                    dict(id="two",type="function",function=dict(name="web_search",arguments=json.dumps({"query":"质数"})))])
            return web.json_response({"choices":[{"message":msg}]})

        async def searx(req):
            if req.query != {"format":"json","q":"质数"} or "Authorization" in req.headers:
                raise web.HTTPBadRequest()
            return web.json_response({"results":[{"title":"数学","content":"质数","url":"https://example.com"}]})

        mock = web.Application()
        mock.router.add_post("/v1/chat/completions", model)
        mock.router.add_get("/search",searx)
        self.upstream = TestServer(mock)
        await self.upstream.start_server()
        self.addAsyncCleanup(self.upstream.close)
        await self.configure(base=str(self.upstream.make_url("/v1")), key="test-secret", model="mock")
        self.auth = {"X-OCS-Token": self.s.settings.cfg["token"]}

    async def configure(self, **kw):
        r=await self.client.put("/api/config",json=kw,headers=UI)
        self.assertEqual(r.status,200,await r.text())
        return await r.json()

    async def ask(self, q=Q):
        r=await self.client.post("/search",json=q,headers=self.auth)
        self.assertEqual(r.status,200)
        return await r.json()

    async def test_config(self):
        data=await self.configure(port=22345)
        self.assertNotIn("test-secret",str(data))
        self.assertTrue(data["settings"]["has_key"])
        path=self.s.settings.path
        if os.name=="nt":
            self.assertNotIn("test-secret",path.read_text(encoding="utf-8"))
        self.assertEqual(Settings(path).cfg,self.s.settings.cfg)
        wrapper=(await (await self.client.get("/api/ocs",headers=UI)).json())[0]
        self.assertEqual(wrapper["headers"]["X-OCS-Token"], self.auth["X-OCS-Token"])
        self.assertEqual(wrapper["url"],str(self.client.make_url("/search")))
        self.assertNotIn("test-secret",str(wrapper))
        self.assertEqual(wrapper["data"]["title"], "$"+"{title}")
        changed=await self.configure(base="http://localhost:1111/v1")
        self.assertFalse(changed["settings"]["has_key"])

    async def test_billing_without_dashboard(self):
        await self.configure(base="https://api.deepseek.com", model="deepseek-flash",
                             key="test-secret",review=True,review_model="deepseek-v4-pro")
        usage = dict(prompt_tokens=100,prompt_cache_hit_tokens=70,completion_tokens=20,
                     completion_tokens_details=dict(reasoning_tokens=10))
        reply = dict(choices=[dict(message=dict(self.reply,reasoning_content="private"))], usage=usage)
        at = datetime(2026,12,19,22,tzinfo=BEIJING)
        with patch("billing.now",return_value=at), patch("model.request",new_callable=AsyncMock,return_value=reply):
            self.assertEqual((await self.ask())["source"],"model")
            self.assertEqual((await self.ask())["source"],"cache")
            self.assertEqual((await self.ask(dict(Q,options="2\n4\n9\n5")))["match"],"shuffle")
            self.assertFalse(self.s.details)
            data = await (await self.client.get("/api/costs",headers=UI)).json()
            expected = 70*17+30*550+20*1750
            self.assertEqual(data["totals"]["fee"],expected)
            self.assertEqual(data["totals"]["thinking_fee"],10*1750)
            self.assertEqual(data["totals"]["saved"],2*expected)
            self.assertEqual(data["totals"]["hits"],2)
            self.assertEqual(data["items"][-1]["parts"][-1]["kind"],"review")
            self.assertNotIn("private",str(data))
            self.assertNotIn("test-secret",str(data))
            self.s.cache.remove(data["items"][0]["answer_id"])
        with patch("billing.now",return_value=at+timedelta(days=1)):
            ledger = Ledger(self.s.cache)
            self.assertEqual(ledger.report(1,1)["totals"]["fee"],0)
            self.assertEqual(ledger.report(7,1)["week"][-2]["fee"],expected)
            self.assertNotIn(Q["title"],str(ledger.report(0,1)))

    async def test_billing_failures(self):
        await self.configure(base="https://api.deepseek.com",model="deepseek-flash",key="test-secret",review=True)
        first = dict(choices=[dict(message=self.reply)], usage=dict(prompt_tokens=10,completion_tokens=20))
        with patch("model.request",new_callable=AsyncMock,side_effect=[first,{"usage":first["usage"]}]):
            self.assertEqual((await self.ask())["code"],0)
        data = self.s.ledger.report(7,1)
        self.assertEqual(data["totals"]["partial"],1)
        self.assertEqual(data["totals"]["errors"],1)
        self.assertEqual(len(data["items"][0]["parts"]),2)
        self.assertGreater(data["totals"]["fee"],0)
        self.assertIsNone(data["items"][0]["title"])

    async def test_billing_guard_and_unpriced(self):
        self.assertEqual((await self.client.get("/api/costs")).status,403)
        for q in ("days=2","page=0","days=q"):
            self.assertEqual((await self.client.get("/api/costs?"+q,headers=UI)).status,400)
        await self.ask()
        for _ in range(15):
            await self.ask()
        data = self.s.ledger.report(0,2)
        self.assertEqual(len(data["items"]),1)
        self.assertEqual(data["totals"]["partial"],1)
        self.assertEqual(data["totals"]["matched"],0)
        self.assertIsNone(data["items"][0]["parts"][0]["fee"])

    async def test_profile_persistence_and_key_scope(self):
        await self.configure(base="https://api.deepseek.com",key="secret-first",model="deepseek-flash")
        profiles={"default": {"label":"fast"}, "pro":{"label":"review","copy_from":"default",
                  "model":"deepseek-v4-pro","thinking":"enabled","effort":"max"},
                  "custom":{"copy_from":"default","base":"https://example.org","model":"model-b"}}
        data=await self.configure(profiles=profiles,active_profile="pro",review_profile="default")
        self.assertNotIn("secret-first",str(data))
        self.assertFalse(data["settings"]["profiles"]["custom"]["has_key"])
        saved=Settings(self.s.settings.path)
        self.assertEqual(saved.active,"pro")
        self.assertEqual(saved.cfg["effort"],"max")
        self.assertEqual(saved.cfg["key"],"secret-first")
        self.assertEqual(saved.review_config(saved.cfg)["model"],"deepseek-flash")
        if os.name=="nt":
            self.assertNotIn("secret-first",saved.path.read_text(encoding="utf-8"))
        for bad in ({"profiles":{}},{"active_profile":"other"},{"review_profile":"bad"},
                    {"profiles":{"pro":{"token":"bad"}}},{"profiles":{"pro":{"effort":"bogus"}}}):
            r=await self.client.put("/api/config",json=bad,headers=UI)
            self.assertEqual(r.status,400)
        self.assertEqual(self.s.settings.cfg["model"],"deepseek-v4-pro")
        await self.configure(profiles={"pro":{"key":""}},review_profile="")
        self.assertFalse(Settings(saved.path).cfg["key"])

    async def test_upgrade_single_profile_and_vision_reviewer(self):
        path=Path(self.tmp.name)/"legacy.json"
        old=dict(base="https://api.deepseek.com",protocol="responses",model="deepseek-flash",
                 key=secure("old-key"),token=secure("old-token"),search_key="",review_model="deepseek-v4-pro")
        path.write_text(json.dumps(old),encoding="utf-8")
        s=Settings(path)
        self.assertEqual(s.review_config(s.cfg)["model"],"deepseek-v4-pro")
        s.save(dict(profiles={"default":{}, "review":{"copy_from":"default","model":"deepseek-v4-pro",
                          "vision_model":"deepseek-flash"}},review_profile="review",review=True))
        s=Settings(path)
        self.assertEqual(s.review_config(s.cfg,True)["model"],"deepseek-flash")
        self.assertEqual(s.review_config(s.cfg)["model"],"deepseek-v4-pro")
        self.assertEqual(s.cfg["token"],"old-token")
        self.assertEqual(s.review_config(s.cfg)["key"],"old-key")
        self.assertNotIn("old-key",str(s.public()))

    async def test_cross_provider_review(self):
        await self.configure(dashboard=True,review=True,review_profile="review",
            profiles={"default":{}, "review":dict(base="https://api.deepseek.com/anthropic",protocol="anthropic",
                model="deepseek-v4-pro",key="secret-review",thinking="enabled",effort="max")})
        first={"choices":[{"message":self.reply}]}
        final={"content":[{"type":"thinking","thinking":"secret-review"},{"type":"text","text":self.reply["content"]}],
               "usage":{"input_tokens":100,"cache_read_input_tokens":10,"output_tokens":25}}
        with patch("model.request",new_callable=AsyncMock,side_effect=[first,final]) as m:
            self.assertEqual((await self.ask())["review"],"confirmed")
        a,b=m.call_args_list
        self.assertEqual(a.kwargs["headers"]["Authorization"],"Bearer test-secret")
        self.assertEqual(b.args[2],"https://api.deepseek.com/anthropic/v1/messages")
        self.assertEqual(b.kwargs["headers"]["x-api-key"],"secret-review")
        self.assertNotIn("Authorization",b.kwargs["headers"])
        self.assertEqual(b.kwargs["json"]["output_config"]["effort"],"max")
        self.assertNotIn("secret-review",str(self.s.details))
        parts=self.s.ledger.report(7,1)["items"][0]["parts"]
        self.assertIsNone(parts[0]["fee"])
        self.assertGreater(parts[1]["fee"],0)
        self.assertEqual(parts[1]["hit"],10)

    async def test_account_and_catalog(self):
        await self.configure(base="https://api.deepseek.com/anthropic", protocol="anthropic",key="ds-saved")
        meta={"id":"deepseek-flash","name":"Flash","context_window":1024,"max_output_tokens":512,
              "input_modalities":["text","image"],"effort":{"supported_levels":["low","high"]}}
        balance={"is_available":False,"balance_infos":[{"currency":"CNY","total_balance":"0.00",
                 "granted_balance":"0","topped_up_balance":"0"},{"currency":"USD","total_balance":"0.45"}]}
        for route in ("balance","models","check-model"):
            method="GET" if route=="balance" else "POST"
            self.assertEqual((await self.client.request(method,"/api/"+route)).status,403)
        with patch("model.request",new_callable=AsyncMock,side_effect=[{"data":[meta,meta]},balance]) as m:
            r=await self.client.post("/api/models",json={"copy_from":"default"},headers=UI)
            models=(await r.json())["models"]
            self.assertEqual(len(models),1)
            self.assertTrue(models[0]["vision"])
            self.assertEqual(models[0]["levels"],["low","high"])
            result=await (await self.client.get("/api/balance?profile=default",headers=UI)).json()
            self.assertEqual(result,balance)
        for call,path in zip(m.call_args_list,["/models","/user/balance"]):
            self.assertEqual(call.args[2],"https://api.deepseek.com"+path)
            self.assertEqual(call.kwargs["headers"],{"Authorization":"Bearer ds-saved"})
        self.assertNotIn("ds-saved",str(models)+str(result))

    async def test_provider_probe_safety(self):
        with patch("model.request",new_callable=AsyncMock,return_value={"data":[]}) as m:
            self.assertEqual((await self.client.get("/api/balance",headers=UI)).status,400)
            m.assert_not_called()
            draft=dict(copy_from="default",base="https://example.org/v1",protocol="anthropic")
            await self.client.post("/api/models",json=draft,headers=UI)
            self.assertNotIn("x-api-key",m.call_args.kwargs["headers"])
            self.assertEqual(m.call_args.args[2],"https://example.org/v1/models")
        for protocol,reply in [
            ("chat",{"choices":[{"message":{"content":"OK"}}]}),
            ("anthropic",{"content":[{"type":"text","text":"OK"}]}),
            ("responses",{"output":[{"type":"message","content":[{"type":"output_text","text":"OK"}]}]})]:
            draft=dict(copy_from="default",base="https://api.deepseek.com",key="new-secret",
                       model="deepseek-flash",protocol=protocol,prompt="private",extra={"tag":"private"})
            with patch("model.request",new_callable=AsyncMock,return_value=reply) as m:
                r=await self.client.post("/api/check-model",json=draft,headers=UI)
                self.assertIn("ms",await r.json())
                body=m.call_args.kwargs["json"]
                self.assertNotIn("private",str(body))
                self.assertNotIn("tools",body)
                self.assertIn(128,body.values())
        self.assertEqual(self.s.settings.cfg["key"],"test-secret")
        self.assertEqual(self.s.cache.count(),0)
        self.assertFalse(self.s.ledger.report(0,1)["items"])

    async def test_ocs_connection_probe(self):
        await self.configure(dashboard=True, review=True)
        origin = {"Origin": "https://course.example"}
        for method, body in (("HEAD", ""), ("GET", "OK")):
            r = await self.client.request(method, "/search?t=12345&title=ignored", headers=origin)
            self.assertEqual(r.status, 200)
            self.assertEqual(await r.text(), body)
            self.assertEqual(r.headers["Cache-Control"], "no-store")
            self.assertNotIn("Access-Control-Allow-Origin", r.headers)
            blocked = await self.client.request(method, "/search", headers={"Host":"wrong.local"})
            self.assertEqual(blocked.status, 403)
        for headers in (origin, {**origin, "X-OCS-Token":"wrong"}):
            r = await self.client.post("/search?t=12345", json=Q, headers=headers)
            self.assertEqual(r.status, 403)
        self.assertFalse(self.calls or self.s.recent or self.s.details or self.s.cache.count())
        r = await self.client.post("/search", json=Q, headers={**origin, **self.auth})
        self.assertEqual((await r.json())["answer"], "2#5")

    async def test_guard(self):
        for headers in [{},dict(UI,Origin="https://wrong.local"),dict(UI,Host="wrong.local")]:
            self.assertEqual((await self.client.get("/api/ocs",headers=headers)).status,403)
        self.assertEqual((await self.client.post("/search",json=Q)).status,403)
        for obj in [{"temperature":3},{"port":0},{"search":"brave"},{"base":"http://outside.example/v1"},
                    {"extra":{"tools":[]}},{"mode":"bad"},{"timeout":False}]:
            self.assertEqual((await self.client.put("/api/config",json=obj,headers=UI)).status,400)

    async def test_cache(self):
        self.assertEqual((await self.ask())["answer"],"2#5")
        self.assertEqual((await self.ask())["source"],"cache")
        self.assertEqual(len(self.calls),1)
        await self.configure(mode="model")
        self.reply={"content":'{"answers":["5"]}'}
        self.assertEqual((await self.ask())["answer"],"5")
        await self.configure(mode="offline",shuffle=False)
        self.assertEqual((await self.ask())["answer"],"5")
        self.assertEqual((await self.ask(dict(Q,options="2\n4\n9\n5")))["code"],0)
        self.assertEqual(len(self.calls),2)
        self.assertEqual((await self.client.post("/api/cache",json=dict(Q,answer="A#C"),headers=UI)).status,200)
        self.assertEqual((await self.ask())["answer"],"2#5")
        listing=await (await self.client.get("/api/cache?q=质数",headers=UI)).json()
        self.assertEqual(listing["total"],1)
        self.assertEqual(listing["items"][0]["hits"],3)
        ident=listing["items"][0]["id"]
        self.assertEqual((await self.client.delete(f"/api/cache/{ident}",headers=UI)).status,200)
        self.assertEqual((await self.ask())["code"],0)

    async def test_concurrent(self):
        results=await asyncio.gather(*(self.ask() for _ in range(5)))
        self.assertEqual(len(self.calls),1)
        self.assertTrue(all(r["answer"]=="2#5" for r in results))

    async def test_shuffled_cache(self):
        await self.configure(mode="offline",review=True)
        self.s.cache.put(Question.parse(Q),"2#5","手动")
        permuted=dict(Q,options="A. 9\nB. 5\nC. 4\nD. 2")
        result=await self.ask(permuted)
        self.assertEqual((result["answer"],result["match"]),("5#2","shuffle"))
        self.assertEqual(self.s.cache.count(),1)
        self.assertEqual(self.s.cache.listing()["items"][0]["hits"],1)
        self.assertEqual((await self.ask(dict(Q,options=["2","4","5","10"])))["code"],0)
        self.assertEqual((await self.ask(dict(permuted,type="single")))["code"],0)
        self.assertEqual((await self.ask(dict(permuted,title="另一题")))["code"],0)
        self.assertFalse(self.calls)

    async def test_shuffle_ambiguous_and_exact_priority(self):
        await self.configure(mode="offline",vision=True)
        for prompt,opts in [("单选",["苹果","苹果","香蕉"]),("单选",["2","5","以上皆是"]),
                            ("单选",["2","5","A 和 B 都对"]),("第一项是？",["2","4","5"]),
                            ("单选",["A","B","C"]),("单选",["C#","Java","Python"])]:
            q=dict(title=prompt,type="single",options=opts)
            self.s.cache.put(Question.parse(q),opts[0],"手动")
            self.assertEqual((await self.ask(dict(q,options=opts[::-1])))["code"],0)
        img=dict(Q,images=[PNG])
        self.s.cache.put(Question.parse(img,[PNG]),"2#5","手动")
        self.assertEqual((await self.ask(dict(img,options=["9","5","4","2"])))["code"],0)
        self.s.cache.put(Question.parse(Q),"2#5","手动")
        self.s.cache.put(Question.parse(dict(Q,options=["5","2","4","9"])),"2","手动")
        self.assertEqual((await self.ask(dict(Q,options=["9","5","4","2"])))["code"],0)
        self.assertEqual((await self.ask())["match"],"exact")

    async def test_concurrent_permutations(self):
        first,second=await asyncio.gather(self.ask(),self.ask(dict(Q,options=["5","4","2","9"])))
        self.assertEqual(len(self.calls),1)
        self.assertEqual({first["source"],second["source"]},{"model","cache"})
        self.assertEqual(set(first["answer"].split("#")),{"2","5"})
        self.assertEqual(set(second["answer"].split("#")),{"2","5"})

    async def test_review_correction_and_cache(self):
        await self.configure(review=True,review_model="reviewer",dashboard=True,python=True)
        first={"choices":[{"message":{"content":'{"answers":["4"]}'}}]}
        last={"choices":[{"message":self.reply}]}
        with patch("model.request",new_callable=AsyncMock,side_effect=[first,last]) as mock:
            result=await self.ask()
            self.assertEqual((result["answer"],result["review"]),("2#5","corrected"))
            self.assertEqual((await self.ask())["match"],"exact")
            self.assertEqual(mock.await_count,2)
        body=mock.call_args.kwargs["json"]
        self.assertNotIn("tools",body)
        self.assertEqual(body["model"],"reviewer")
        self.assertEqual(json.loads(body["messages"][1]["content"])["draft"],"4")
        self.assertEqual([e["kind"] for e in self.s.details[1]["events"]],["model","review"])
        self.assertEqual(self.s.cache.count(),1)

    async def test_review_failure_keeps_previous_answer(self):
        self.s.cache.put(Question.parse(Q),"5","手动")
        await self.configure(mode="model",review=True)
        with patch("model.request",new_callable=AsyncMock,side_effect=[
                {"choices":[{"message":self.reply}]},{"choices":[{"message":{"content":"{}"}}]}]):
            result=await self.ask()
        self.assertEqual(result["code"],0)
        self.assertIn("复核失败",result["msg"])
        self.assertEqual(self.s.cache.listing()["items"][0]["answer"],"5")

    async def test_review_image_protocols(self):
        for protocol in ("anthropic","responses","chat"):
            await self.configure(mode="model",review=True,protocol=protocol,vision=True,vision_model="vision")
            def reply(text):
                if protocol=="anthropic":
                    return {"content":[{"type":"text","text":text}]}
                if protocol=="responses":
                    return {"output":[{"type":"message","content":[{"type":"output_text","text":text}]}]}
                return {"choices":[{"message":{"content":text}}]}
            with patch("model.request",new_callable=AsyncMock,side_effect=[
                    reply(self.reply["content"]),reply('{"answers":["5","2"]}')]) as mock:
                result=await self.ask(dict(Q,images=[PNG]))
            self.assertEqual(result["review"],"confirmed")
            self.assertEqual(result["answer"],"2#5")
            self.assertEqual(mock.call_args.kwargs["json"]["model"],"vision")
            self.assertIn(PNG.split(",")[1],str(mock.call_args.kwargs["json"]))

    async def test_tools_and_params(self):
        self.do_tools=True
        await self.configure(python=True,search="searxng",searx=str(self.upstream.make_url("/search")),
                             max_tokens=1024,temperature=0,top_p=.9,extra={"seed":5})
        result=await self.ask()
        self.assertEqual(result["answer"],"2#5")
        self.assertEqual(len(self.calls),2)
        data,auth=self.calls[-1]
        self.assertEqual(auth,"Bearer test-secret")
        self.assertEqual([data[k] for k in ("temperature","top_p","max_tokens","seed")],[0,.9,1024,5])
        self.assertEqual(data["messages"][2]["reasoning_content"],"test")
        self.assertEqual(data["messages"][3]["content"],"5")
        self.assertIn("数学",data["messages"][4]["content"])

    async def test_tool_limit_settings(self):
        self.assertEqual(self.s.settings.cfg["search_limit"],8)
        self.assertEqual(self.s.settings.cfg["python_limit"],4)
        await self.configure(search_limit=32,python_limit=0,search_count=3)
        cfg=Settings(self.s.settings.path).cfg
        self.assertEqual((cfg["search_limit"],cfg["python_limit"],cfg["search_count"]),(32,0,3))
        for key in ("search_limit","python_limit"):
            for bad in (-1,33,1.5,False,"3",None):
                r=await self.client.put("/api/config",headers=UI,json={key:bad})
                self.assertEqual(r.status,400)
        for cfg,draft in ((dict(cfg,python=True,search="deepseek",search_limit=0),None),
                          (dict(cfg,python=True,search="deepseek",python_limit=3),"2#5"),
                          (dict(cfg,python=False,search="off",python_limit=3),None)):
            _,_,body,_,tools=conversation(cfg,Question.parse(Q),[],draft)
            self.assertEqual(tools,[])
            self.assertIn("web_search 最多 0 次",body["messages"][0]["content"])
            self.assertIn("run_python 最多 0 次",body["messages"][0]["content"])

    async def test_many_search_rounds_and_independent_python(self):
        await self.configure(mode="model",protocol="responses",search="deepseek",search_key="test",
                             search_limit=7,python=True,python_limit=1,dashboard=True)
        def batch(*names):
            return {"output":[dict(type="function_call",name=name,arguments="{}",call_id=f"id{i}")
                              for i,name in enumerate(names)]}
        search="web_search"
        turns=[batch(search,search,search),batch(search,search),batch(search),batch(search),
               batch("run_python"),{"output":[{"type":"message","content":[
                   {"type":"output_text","text":self.reply["content"]}]}]}]
        with patch("model.request",new_callable=AsyncMock,side_effect=turns) as requests, \
             patch("model.invoke",new_callable=AsyncMock,return_value="ok") as invoke:
            result=await self.ask()
        self.assertEqual(result["answer"],"2#5")
        self.assertEqual(invoke.await_count,8)
        bodies=[c.kwargs["json"] for c in requests.call_args_list]
        self.assertEqual(len(bodies),6)
        for body,left in zip(bodies,[7,4,2,1,0,0]):
            self.assertIn("web_search 最多 7 次",body["instructions"])
            self.assertIn("run_python 最多 1 次",body["instructions"])
            self.assertIn(f"联网搜索 {left} 次",body["instructions"])
        self.assertEqual([t["name"] for t in bodies[4]["tools"]],["run_python"])
        self.assertNotIn("tools",bodies[-1])
        self.assertIn("直接输出最终 JSON",bodies[-1]["instructions"])
        self.assertEqual(self.s.ledger.report(1,1)["totals"]["search_fee"],7*500_000)
        events=self.s.details[0]["events"]
        self.assertEqual([e["left"] for e in events if e["kind"]=="tool"],list("65432100"))

    async def test_mixed_batch_overflow_and_failure(self):
        await self.configure(mode="model",search="deepseek",search_key="test",python=True,
                             search_limit=1,python_limit=2,dashboard=True)
        def call(ident,name):
            return dict(id=ident,function=dict(name=name,arguments="{}"))
        first={"choices":[{"message":{"tool_calls":[call("a","web_search"),call("b","web_search"),
                                                       call("c","run_python")]}}]}
        last={"choices":[{"message":self.reply}]}
        with patch("model.request",new_callable=AsyncMock,side_effect=[first,last]) as requests, \
             patch("model.invoke",new_callable=AsyncMock,side_effect=["Error: failed","5"]) as invoke:
            result=await self.ask()
        self.assertEqual(invoke.await_count,2)
        self.assertEqual([t["name"] for t in result["tools"]],["web_search","run_python"])
        body=requests.call_args.kwargs["json"]
        self.assertEqual([m["tool_call_id"] for m in body["messages"][-3:]],["a","b","c"])
        self.assertIn("未执行",body["messages"][-2]["content"])
        self.assertIn("联网搜索 0 次，Python 计算 1 次",body["messages"][0]["content"])
        self.assertEqual(self.s.ledger.report(1,1)["totals"]["search_fee"],0)
        self.assertEqual(sum(e["kind"]=="blocked" for e in self.s.details[0]["events"]),1)

    async def test_anthropic_limits_and_stalled_requests(self):
        cfg=dict(self.s.settings.cfg,protocol="anthropic",python=True,python_limit=1,
                 search="searxng",search_limit=2)
        turns=[{"content":[dict(type="tool_use",name="run_python",id=str(i),input={})]} for i in range(3)]
        turns.append({"content":[dict(type="text",text=self.reply["content"])]})
        with patch("model.request",new_callable=AsyncMock,side_effect=turns) as requests, \
             patch("model.invoke",new_callable=AsyncMock,return_value="ok") as invoke:
            result,trace=await solve(None,cfg,Question.parse(Q))
        self.assertEqual((result,len(trace),invoke.await_count),("2#5",1,1))
        second=requests.call_args_list[1].kwargs["json"]
        self.assertIn("联网搜索 2 次，Python 计算 0 次",second["system"])
        self.assertEqual([t["name"] for t in second["tools"]],["web_search"])
        final=requests.call_args.kwargs["json"]
        self.assertNotIn("tools",final)
        self.assertTrue(final["messages"][-1]["content"][0]["is_error"])

    async def test_failed_model(self):
        self.reply={"content":"no JSON"}
        self.assertEqual((await self.ask())["code"],0)
        self.assertNotIn("tools",self.calls[-1][0])
        self.do_tools=True
        self.assertEqual((await self.ask())["code"],0)
        self.assertEqual(self.s.cache.listing()["total"],0)

    async def test_search_providers(self):
        for name,header in [("brave","X-Subscription-Token"),("tavily","Authorization")]:
            data={"results":[{"title":"test","description":"ok"}]}
            with patch("model.request",new_callable=AsyncMock,return_value={"web":data} if name=="brave" else data) as m:
                result=await web_search(None,{"search":name,"search_key":"secret"},"test")
                self.assertIn("ok",result)
                self.assertIn("secret",m.call_args.kwargs["headers"][header])

    async def test_assets(self):
        for path in ["/","/app.js","/app.css","/logo.svg"]:
            r=await self.client.get(path)
            self.assertEqual(r.status,200)
            self.assertTrue(await r.read())

    async def test_vision_cache(self):
        obj=dict(Q,images=[PNG])
        self.assertEqual((await self.ask(obj))["code"],0)
        self.assertNotIn("images",wrapper("http://local","token")[0]["data"])
        await self.configure(vision=True,vision_model="mock-vision",dashboard=True)
        self.assertEqual((await self.ask(obj))["source"],"model")
        self.assertEqual((await self.ask(obj))["source"],"cache")
        self.assertEqual(self.calls[0][0]["model"],"mock-vision")
        self.assertEqual(self.calls[0][0]["messages"][1]["content"][1]["image_url"]["url"],PNG)
        self.assertEqual((await self.ask())["source"],"model")
        self.assertEqual((await self.ask(dict(Q,images=["https://example.com/img"])))["code"],0)
        self.assertNotIn(PNG,json.dumps(self.s.details))
        row=next(r for r in self.s.cache.listing()["items"] if r["image_id"])
        r=await self.client.patch("/api/cache/"+str(row["id"]),json={"answer":"A"},headers=UI)
        self.assertEqual(r.status,200)
        self.assertEqual((await self.ask(obj))["answer"],"2")
        self.assertEqual((await self.ask())["answer"],"2#5")
        self.assertEqual(self.s.cache.count(),2)

    async def test_anthropic_tool(self):
        cfg=dict(self.s.settings.cfg, protocol="anthropic", python=True,thinking="enabled",effort="high")
        think={"type":"thinking","thinking":"demo","signature":"opaque"}
        call={"type":"tool_use","name":"run_python","id":"a1","input":{"code":"print(5)"}}
        first={"content":[think,call],"stop_reason":"tool_use"}
        last={"content":[{"type":"text","text":self.reply["content"]}]}
        with patch("model.request",new_callable=AsyncMock,side_effect=[first,last]) as m:
            result,_=await solve(None,cfg,Question.parse(Q),[PNG])
        self.assertEqual(result,"2#5")
        self.assertTrue(m.call_args.args[2].endswith("/v1/messages"))
        self.assertEqual(m.call_args.kwargs["headers"]["x-api-key"],"test-secret")
        b=m.call_args.kwargs["json"]
        self.assertIn("input_schema",b["tools"][0])
        self.assertEqual(b["thinking"]["type"],"adaptive")
        self.assertEqual(b["messages"][0]["content"][1]["source"]["media_type"],"image/png")
        self.assertEqual(b["messages"][1]["content"][0],think)
        self.assertEqual(b["messages"][2]["content"][0]["tool_use_id"],"a1")
        self.assertEqual(b["messages"][2]["content"][0]["content"],"5")

    async def test_deepseek_search_all_protocols(self):
        for protocol in ("chat","anthropic","responses"):
            cfg=dict(self.s.settings.cfg,protocol=protocol,search="deepseek",search_key="ds-test")
            search={"results":[{"url":"https://example.org","title":"题目","summary":"摘要"}]}
            args='{"query":"质数"}'
            if protocol=="responses":
                call={"type":"function_call","name":"web_search","arguments":args,"call_id":"s"}
                first={"output":[{"type":"reasoning","summary":[{"type":"summary_text","text":"demo"}]},call]}
                last={"output":[{"type":"message","content":[{"type":"output_text","text":self.reply["content"]}]}]}
            elif protocol=="anthropic":
                first={"content":[dict(type="tool_use",id="s",name="web_search",input=json.loads(args))]}
                last={"content":[{"type":"text","text":self.reply["content"]}]}
            else:
                first={"choices":[{"message":{"tool_calls":[dict(id="s",function=dict(name="web_search",arguments=args))]}}]}
                last={"choices":[{"message":self.reply}]}
            with patch("model.request",new_callable=AsyncMock,side_effect=[first,search,last]) as m:
                result,_=await solve(None,cfg,Question.parse(Q),[PNG])
            self.assertEqual(result,"2#5")
            search_req=m.call_args_list[1]
            self.assertEqual(search_req.args[2],"https://api.deepseek.com/v1/tools/search")
            self.assertEqual(search_req.kwargs["json"],{"query":"质数","count":4})
            self.assertEqual(search_req.kwargs["headers"]["Authorization"],"Bearer ds-test")
            self.assertIn("摘要",str(m.call_args.kwargs["json"]))

    async def test_dashboard_and_pause(self):
        await self.client.post("/api/pause",json={},headers=UI)
        self.assertEqual((await self.ask())["code"],0)
        await self.client.post("/api/resume",json={},headers=UI)
        await self.ask()
        self.assertFalse(self.s.details)
        await self.configure(dashboard=True,python=True,mode="model",search="searxng",
                             searx=str(self.upstream.make_url("/search")))
        self.do_tools=True
        answer=await self.ask()
        self.assertNotIn("reasoning",str(answer))
        data=await (await self.client.get("/api/dashboard",headers=UI)).json()
        self.assertNotIn("test-secret",str(data))
        self.assertEqual(data["items"][0]["events"][0]["reasoning"],"test")
        self.assertEqual(data["items"][0]["events"][1]["result"],"5")
        self.assertEqual(data["items"][0]["events"][-1]["output"],self.reply["content"])
        await self.configure(dashboard=False)
        self.assertFalse(self.s.details)

    async def test_secret_and_library_boundary(self):
        for patch_data in (dict(search="deepseek",reuse_key=True),dict(libraries="numpy.load"),
                           dict(libraries="subprocess"),dict(protocol="bad"),dict(search_count=20)):
            r=await self.client.put("/api/config",headers=UI,json=patch_data)
            self.assertEqual(r.status,400)
        await self.configure(base="https://api.deepseek.com",key="ds-mock",search="deepseek",reuse_key=True)
        self.assertEqual(self.s.settings.cfg["search_key"],"")
        with patch("model.request",new_callable=AsyncMock,return_value={"results":[]}) as m:
            await web_search(None,self.s.settings.cfg,"test")
        self.assertEqual(m.call_args.kwargs["headers"]["Authorization"],"Bearer ds-mock")


if __name__=="__main__":
    unittest.main()
