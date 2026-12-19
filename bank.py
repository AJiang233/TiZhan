"""Persistent local settings, question normalization and SQLite cache."""
import base64
import hashlib
import json
import os
import re
import secrets
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from urllib.parse import urlsplit

from libraries import expand


class Problem(Exception):
    """Safe to show to the user."""


DEFAULTS = dict(port=17860, mode="cache", base="https://api.openai.com/v1",
                model="", key="", temperature=None, top_p=None, max_tokens=None,
                extra={}, prompt="", timeout=50, python=False, search="off",
                search_key="", searx="http://127.0.0.1:8080/search",
                protocol="chat", thinking="auto", effort="auto", verbosity="auto",
                frequency_penalty=None, presence_penalty=None, budget=None,
                vision=False, vision_model="", dashboard=False, libraries="math",
                search_count=4, search_limit=8, python_limit=4, reuse_key=False, summary=False,
                shuffle=True, review=False, review_model="")
SECRET = ("key", "search_key", "token")


def secure(value, decode=False):
    if not value or os.name != "nt":
        return value
    import win32crypt
    if decode:
        return win32crypt.CryptUnprotectData(base64.b64decode(value), None, None, None, 1)[1].decode()
    data = win32crypt.CryptProtectData(value.encode(), "OCS", None, None, None, 1)
    return base64.b64encode(data).decode()


def validate(cfg):
    for k, v in DEFAULTS.items():
        if isinstance(v, str) and (not isinstance(cfg[k], str) or len(cfg[k]) > 4096):
            raise Problem("文本设置格式有误或超过 4096 字符")
        if isinstance(v, str):
            cfg[k] = cfg[k].strip()
    for k in ("key", "search_key"):
        if cfg[k] and not re.fullmatch(r"[!-~]+", cfg[k]):
            raise Problem("密钥含有无效字符")
    for k, low, high in (("port", 1, 65535), ("timeout", 1, 300), ("temperature", 0, 2),
                         ("top_p", 0, 1), ("max_tokens", 1, 1000000), ("budget", 1024, 999999),
                         ("search_count", 1, 10), ("search_limit", 0, 32), ("python_limit", 0, 32),
                         ("frequency_penalty", -2, 2), ("presence_penalty", -2, 2)):
        n = cfg[k]
        if n is None and DEFAULTS[k] is None:
            continue
        types = (int, float) if k in ("temperature", "top_p") or k.endswith("_penalty") else (int,)
        if type(n) not in types or not low <= n <= high:
            raise Problem(f"{k} 应在 {low} 至 {high} 之间")
    if cfg["mode"] not in ("cache", "model", "offline") or any(
            type(cfg[k]) is not bool for k, v in DEFAULTS.items() if type(v) is bool):
        raise Problem("无效的答题或工具设置")
    if cfg["protocol"] not in ("chat", "anthropic", "responses"):
        raise Problem("未知模型协议")
    if cfg["thinking"] not in ("auto", "enabled", "disabled") or cfg["effort"] not in (
            "auto", "minimal", "low", "medium", "high", "xhigh", "max") or cfg["verbosity"] not in (
            "auto", "low", "medium", "high"):
        raise Problem("无效的思考模式、强度或输出详略")
    try:
        expand(cfg["libraries"])
    except ValueError as e:
        raise Problem(str(e)) from None
    if cfg["search"] not in ("off", "tavily", "searxng", "brave", "deepseek"):
        raise Problem("未知的搜索提供商")
    if cfg["search_limit"] and cfg["search"] in ("tavily", "brave", "deepseek") and not (cfg["search_key"] or
            (cfg["search"] == "deepseek" and cfg["reuse_key"] and cfg["key"])):
        raise Problem("请填写搜索服务的 API Key")
    for k in ("base", "searx"):
        try:
            u = urlsplit(cfg[k])
            if (not u.hostname or u.username is not None or u.query or u.fragment or u.port == 0
                    or re.search(r"[\s\\]", cfg[k]) or u.scheme not in ("https", "http")
                    or (u.scheme == "http" and u.hostname not in ("localhost", "127.0.0.1", "::1"))):
                raise ValueError
        except ValueError:
            raise Problem("地址须为 HTTPS 或本机 HTTP，不能附带凭据、查询参数或片段")
    cfg["base"] = cfg["base"].rstrip("/").removesuffix("/chat/completions").removesuffix("/messages").removesuffix("/responses")
    if cfg["reuse_key"] and (cfg["search"] != "deepseek" or
            urlsplit(cfg["base"]).netloc != "api.deepseek.com" or not cfg["key"]):
        raise Problem("仅使用 DeepSeek 官方模型接口时可复用密钥")
    if cfg["protocol"] == "anthropic" and cfg["budget"] and cfg["thinking"] == "enabled":
        if cfg["budget"] >= (cfg["max_tokens"] or 8192):
            raise Problem("手动思考预算必须小于输出上限（默认 8192）")
    extra = cfg["extra"]
    reserved = {"model", "messages", "stream", "tools", "tool_choice", "functions",
                "function_call", "n", "temperature", "top_p", "max_tokens",
                "input", "system", "instructions", "previous_response_id", "store", "include"}
    if not isinstance(extra, dict) or reserved.intersection(extra) or len(json.dumps(extra)) > 8192:
        raise Problem("额外参数应为 JSON 对象，不能覆盖模型、消息、工具或已有参数")
    for field in ("reasoning", "output_config", "text"):
        if field in extra and not isinstance(extra[field], dict):
            raise Problem(f"额外参数 {field} 需要 JSON 对象")
    return cfg


MODEL_FIELDS = frozenset(("base", "key", "protocol", "model", "vision_model", "prompt",
                          "temperature", "top_p", "max_tokens", "extra", "thinking", "effort",
                          "verbosity", "frequency_penalty", "presence_penalty", "budget", "summary"))


def model_fields(cfg):
    return {key: cfg[key] for key in sorted(MODEL_FIELDS)}


class Settings:
    def __init__(self, path):
        self.path = path
        self.cfg = {**DEFAULTS, "token": secrets.token_urlsafe(32)}
        self.active, self.reviewer = "default", ""
        self.profiles = {}
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.active = saved.pop("active_profile", "default")
            self.reviewer = saved.pop("review_profile", "")
            profiles = saved.pop("profiles", {})
            for k in SECRET:
                if k in saved:
                    saved[k] = secure(saved[k], True)
            for ident, item in profiles.items():
                self.profiles[ident] = self.profile({**item, "key": secure(item["key"], True)})
            if self.profiles:
                saved.update(model_fields(self.profiles[self.active]))
            self.cfg = validate({**self.cfg, **saved})
        if not self.profiles:
            self.profiles[self.active] = dict(model_fields(self.cfg), label="默认配置")
        if not path.exists():
            self.save({})

    def profile(self, data, ident=""):
        if not isinstance(data, dict) or data.keys() - MODEL_FIELDS - {"label", "copy_from"}:
            raise Problem("模型配置字段无效")
        source = data.get("copy_from", ident)
        if not isinstance(source, str):
            raise Problem("模型配置编号无效")
        old = self.profiles.get(source, {})
        label = data.get("label", old.get("label", ""))
        if not isinstance(label, str) or len(label.strip()) > 80:
            raise Problem("配置名称最多 80 字")
        values = {k:v for k,v in data.items() if k in MODEL_FIELDS}
        cfg = validate({**DEFAULTS, **old, **values})
        if "key" not in values and cfg["base"] != old.get("base"):
            cfg["key"] = ""
        return dict(model_fields(cfg), label=label.strip())

    def review_config(self, cfg, has_images=False):
        if self.reviewer:
            selected = model_fields(self.profiles[self.reviewer])
            if has_images and selected["vision_model"]:
                selected["model"] = selected["vision_model"]
            return {**cfg, **selected, "python": False, "search": "off"}
        return {**cfg, "model": cfg["review_model"] or cfg["model"], "python": False, "search": "off"}

    def save(self, patch):
        patch = dict(patch)
        active = patch.pop("active_profile", self.active)
        reviewer = patch.pop("review_profile", self.reviewer)
        profiles = dict(self.profiles)
        if "profiles" in patch:
            raw = patch.pop("profiles")
            if not isinstance(raw, dict) or not 1 <= len(raw) <= 40 or any(
                    not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", k) for k in raw):
                raise Problem("请保留 1 至 40 个模型配置")
            profiles = {ident: self.profile(item, ident) for ident, item in raw.items()}
        if not isinstance(active, str) or active not in profiles or not isinstance(reviewer, str) or (
                reviewer and reviewer not in profiles):
            raise Problem("找不到所选的答题或复核配置")
        if patch.keys() - DEFAULTS.keys():
            raise Problem("未知配置字段")
        cfg = {**self.cfg, **model_fields(profiles[active]), **patch}
        validate(cfg)
        # Never silently reuse a saved credential at a new provider.
        if cfg["base"] != profiles[active]["base"] and "key" not in patch:
            cfg["key"] = ""
        if cfg["search"] != self.cfg["search"] and "search_key" not in patch:
            cfg["search_key"] = ""
        if cfg["reuse_key"]:
            cfg["search_key"] = ""
        validate(cfg)
        profiles[active] = dict(model_fields(cfg), label=profiles[active]["label"])
        if cfg["review"] and reviewer and not profiles[reviewer]["model"]:
            raise Problem("复核配置缺少模型 ID")
        saved = {k: v for k, v in cfg.items() if k not in MODEL_FIELDS}
        saved.update(active_profile=active, review_profile=reviewer, token=secure(cfg["token"]),
                     search_key=secure(cfg["search_key"]),
                     profiles={k: dict(p, key=secure(p["key"])) for k,p in profiles.items()})
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8", opener=lambda p, f: os.open(p, f, 0o600)) as f:
            json.dump(saved, f, ensure_ascii=False, indent=2)
        tmp.replace(self.path)
        self.cfg = cfg
        self.active, self.reviewer, self.profiles = active, reviewer, profiles

    def public(self):
        return {**{k: v for k, v in self.cfg.items() if k not in SECRET},
                "active_profile": self.active, "review_profile": self.reviewer,
                "profiles": {ident: dict({k:v for k,v in item.items() if k != "key"},
                                         has_key=bool(item["key"])) for ident,item in self.profiles.items()},
                "has_key": bool(self.cfg["key"]), "has_search_key": bool(self.cfg["search_key"])}


def clean(text):
    if not isinstance(text, str):
        raise Problem("题目、选项和答案应为文本")
    return text.strip().replace("\r\n", "\n").replace("\r", "\n")


# Only reuse a permutation when option text alone identifies the answer.
POSITIONAL = re.compile(
    r"以上|上述|下述各项|前[一二三四两\d]|后[一二三四两\d]|第[一二三四五六七八九十\d]+[项个条]"
    r"|[上下]一项|最后一项|首项|末项|其余选项|所有选项|[①-⑳]"
    r"|(?:选项|答案|选择|选|第)\s*[A-Z]|[A-Z]\s*(?:选项|项|正确|错误|都|均)"
    r"|(?<![a-zA-Z])[A-Z](?:[\s、,，/和或与及+&]+[A-Z])+|(?<![a-zA-Z])[A-F]{2,6}(?![a-zA-Z])"
    r"|(?i:\b(?:above|below|both|neither|former|latter|option [a-z]|[a-z] (?:and|or) [a-z])\b)"
)


@dataclass(frozen=True)
class Question:
    title: str
    type: str
    options: tuple
    image_id: str = ""

    @classmethod
    def parse(cls, fields, images=()):
        title = clean(fields.get("title", "")) or ("请根据图片作答" if images else "")
        kind = clean(fields.get("type") or "unknown").lower()
        if not title or len(title) > 12000 or len(kind) > 40:
            raise Problem("请输入题目，题目上限 12000 字")
        raw = fields.get("options") or []
        if isinstance(raw, str):
            raw = raw.splitlines()
        if not isinstance(raw, list):
            raise Problem("选项应为分行文本或数组")
        opts = [clean(x) for x in raw if clean(x)]
        if len(opts) > 100 or sum(map(len, opts)) > 20000:
            raise Problem("选项过多或过长")
        # Strip labels only if they form a consistent A, B, ... sequence.
        parts = [re.match(r"^([A-Z])[.．、:：)）]\s*(.+)$", x, re.I | re.S) for x in opts]
        if len(opts) > 1 and all(m and m[1].upper() == chr(65+i) for i, m in enumerate(parts)):
            opts = [m[2] for m in parts]
        digest = hashlib.sha256()
        for image in images:
            digest.update(image.encode("ascii"))
            digest.update(b"\x00")
        return cls(title, kind, tuple(opts), digest.hexdigest() if images else "")

    @property
    def key(self):
        # Order matters for questions such as "both A and B".
        return json.dumps([self.type, self.title, self.options] + ([self.image_id] if self.image_id else []),
                          ensure_ascii=False)

    @property
    def permutation(self):
        if self.type not in ("single", "multiple") or self.image_id or len(self.options) < 2:
            return None
        if len(set(self.options)) != len(self.options):
            return None
        if any("#" in x or re.fullmatch(r"[a-zA-Z]", x) or "[图片" in x for x in self.options):
            return None
        if any(POSITIONAL.search(x) for x in (self.title, *self.options)):
            return None
        return tuple(sorted(self.options))

    def answer(self, values):
        if isinstance(values, str):
            values = values.split("#") if self.type in ("multiple", "completion") else [values]
        if not isinstance(values, list) or not values:
            raise Problem("未得到有效答案")
        parts = [clean(x) for x in values]
        if not all(parts) or len("#".join(parts)) > 16000:
            raise Problem("答案为空或过长")
        if self.type in ("single", "judgement", "judgment") and len(parts) != 1:
            raise Problem("单选题和判断题只能有一个答案")
        if self.type in ("judgement", "judgment"):
            val = parts[0].lower()
            if val in ("正确", "对", "是", "true", "√", "✓"):
                return "正确"
            if val in ("错误", "错", "否", "false", "×", "✗"):
                return "错误"
            raise Problem("判断题应回答正确或错误")
        if self.type in ("single", "multiple") and self.options:
            result = []
            for val in parts:
                if val not in self.options:
                    if re.fullmatch("[A-Za-z]", val) and ord(val.upper()) - 65 < len(self.options):
                        val = self.options[ord(val.upper()) - 65]
                    else:
                        raise Problem("答案与选项不匹配，请检查选项或手动修正")
                if val not in result:
                    result.append(val)
            parts = result
        return "#".join(parts)


class Cache:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS answers (
                id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT UNIQUE NOT NULL,
                title TEXT, type TEXT, options TEXT, answer TEXT, source TEXT,
                hits INTEGER DEFAULT 0, updated TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS answers_by_title ON answers(type,title)")

    def connect(self):
        db = sqlite3.connect(self.path, isolation_level=None)
        db.row_factory = sqlite3.Row
        return db

    def lookup(self, q, shuffle=False):
        with closing(self.connect()) as db:
            row = db.execute("UPDATE answers SET hits=hits+1 WHERE question=? RETURNING answer,id",
                             (q.key,)).fetchone()
            if row:
                return row[0], "exact", row["id"]
            options = q.permutation if shuffle else None
            if not options:
                return None, None, None
            # Check pre-upgrade rows too. Conflicting answers require a fresh solve.
            rows = db.execute("SELECT id,question,answer FROM answers WHERE type=? AND title=? ORDER BY id DESC",
                              (q.type, q.title))
            match = selected = None
            for row in rows:
                fields = json.loads(row["question"])
                if len(fields) != 3 or tuple(sorted(fields[2])) != options:
                    continue
                parts = frozenset(row["answer"].split("#"))
                if (not parts.issubset(options) or (q.type == "single" and len(parts) != 1)
                        or (selected is not None and selected != parts)):
                    return None, None, None
                if match is None:
                    match, selected = row["id"], parts
            if match is None:
                return None, None, None
            db.execute("UPDATE answers SET hits=hits+1 WHERE id=?", (match,))
            return "#".join(x for x in q.options if x in selected), "shuffle", match

    def put(self, q, answer, source):
        with closing(self.connect()) as db:
            return db.execute("""INSERT INTO answers(question,title,type,options,answer,source,updated)
                VALUES(?,?,?,?,?,?,datetime('now','localtime'))
                ON CONFLICT(question) DO UPDATE SET answer=excluded.answer,
                source=excluded.source, updated=excluded.updated RETURNING id""",
                (q.key, q.title, q.type, "\n".join(q.options), answer, source)).fetchone()[0]

    def remove(self, ident):
        with closing(self.connect()) as db:
            db.execute("DELETE FROM answers WHERE id=?", (ident,))

    def correct(self, ident, answer):
        with closing(self.connect()) as db:
            row = db.execute("SELECT question FROM answers WHERE id=?", (ident,)).fetchone()
            if not row:
                raise Problem("此题已删除")
            kind, title, opts, *rest = json.loads(row[0])
            q = Question(title, kind, tuple(opts), *rest)
            db.execute("UPDATE answers SET answer=?, source='手动', updated=datetime('now','localtime') WHERE id=?",
                       (q.answer(answer), ident))

    def count(self):
        with closing(self.connect()) as db:
            return db.execute("SELECT count(*) FROM answers").fetchone()[0]

    def listing(self, term="", page=1):
        where = " WHERE instr(title,?) OR instr(answer,?)" if term else ""
        args = (term, term) if term else ()
        with closing(self.connect()) as db:
            count = db.execute("SELECT count(*) FROM answers"+where, args).fetchone()[0]
            rows = db.execute("SELECT id,title,type,options,answer,source,hits,updated,substr(json_extract(question,'$[3]'),1,10) AS image_id FROM answers"
                              +where+" ORDER BY updated DESC, id DESC LIMIT 15 OFFSET ?",
                              (*args, (page-1)*15))
            return {"total": count, "items": [dict(row) for row in rows]}
