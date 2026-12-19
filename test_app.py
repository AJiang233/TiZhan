import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from app import Server
from bank import Problem, Question, Settings
from model import parse_answer, web_search
from sandbox import calculate

UI = {"X-Local-UI": "1"}
Q = {"type": "multiple", "title": "下列哪些数是质数？", "options": "A. 2\nB. 4\nC. 5\nD. 9"}


class UnitTests(unittest.TestCase):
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
        await self.configure(mode="offline")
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


if __name__=="__main__":
    unittest.main()
