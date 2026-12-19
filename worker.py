"""Run only as an isolated child. Read one bounded Python program from stdin."""
import ast
import builtins
import json
import importlib
from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.append(str(Path(__file__).resolve().parent))
from libraries import expand


ALLOWED = (
    ast.Module, ast.Assign, ast.AugAssign, ast.Expr, ast.Constant, ast.Name, ast.Load,
    ast.Store, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.If, ast.IfExp,
    ast.List, ast.Tuple, ast.Dict, ast.Set, ast.Slice, ast.Subscript, ast.Attribute,
    ast.Call, ast.keyword, ast.For, ast.While, ast.Break, ast.Continue, ast.Pass,
    ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp, ast.comprehension,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.USub,
    ast.UAdd, ast.And, ast.Or, ast.Not, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt,
    ast.GtE, ast.In, ast.NotIn, ast.FunctionDef, ast.arguments, ast.arg, ast.Return,
    ast.Lambda, ast.MatMult,
)
NAMES = "abs all any bool complex dict divmod enumerate float int len list max min pow range reversed round set sorted str sum tuple zip".split()


def module_view(path, allowed):
    # Expose only reviewed numeric functions, never live module objects.
    parts = path.split(".")
    if len(parts) == 3 and parts[:2] == ["scipy", "stats"]:
        module = getattr(importlib.import_module("scipy.stats"), parts[2])
    else:
        module = importlib.import_module(path)
    view = SimpleNamespace(**{name: getattr(module, name) for name in allowed.get(path, ())})
    children = {k[len(path)+1:].split(".")[0] for k in allowed if k.startswith(path+".")}
    for child in children:
        setattr(view, child, module_view(path+"."+child, allowed))
    return view


def imports(tree, allowed):
    roots = {k.split(".")[0] for k in allowed}
    modules = {}
    names = {}
    def resolve(path):
        root, *tail = path.split(".")
        if root not in roots or any(n.startswith("_") for n in tail):
            raise ValueError("import not allowed: " + path)
        if root not in modules:
            modules[root] = module_view(root, allowed)
        obj = modules[root]
        for n in tail:
            if not isinstance(obj, SimpleNamespace) or n not in vars(obj):
                raise ValueError("not allowed: " + path)
            obj = getattr(obj, n)
        return obj
    if "math" in roots:
        names["math"] = resolve("math")
    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            for a in stmt.names:
                value = resolve(a.name)
                root = a.name.split(".")[0]
                names[a.asname or root] = value if a.asname else modules[root]
        elif isinstance(stmt, ast.ImportFrom):
            if stmt.level or not stmt.module:
                raise ValueError("relative imports forbidden")
            for a in stmt.names:
                names[a.asname or a.name] = resolve(stmt.module+"."+a.name)
    tree.body = [s for s in tree.body if not isinstance(s, (ast.Import, ast.ImportFrom))]
    return names


def run(code, libraries, paths):
    sys.path.extend(paths)
    tree = ast.parse(code)
    names = imports(tree, expand(libraries))
    for n in ast.walk(tree):
        if type(n) not in ALLOWED:
            raise ValueError("unsupported syntax: " + type(n).__name__)
        if isinstance(n, ast.Name) and n.id.startswith("_"):
            raise ValueError("private name")
        if isinstance(n, ast.Attribute):
            chain, obj = [], n
            while isinstance(obj, ast.Attribute):
                chain.append(obj.attr)
                obj = obj.value
            if not isinstance(obj, ast.Name) or not isinstance(n.ctx, ast.Load):
                raise ValueError("only library functions allowed")
            value = names.get(obj.id)
            for member in reversed(chain):
                if not isinstance(value, SimpleNamespace) or member not in vars(value):
                    raise ValueError("not allowed: " + member)
                value = getattr(value, member)
        if ((isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id in names)
            or (isinstance(n, ast.arg) and n.arg in names)
            or (isinstance(n, ast.FunctionDef) and n.name in names)):
            raise ValueError("cannot shadow library names")
        if isinstance(n, ast.FunctionDef) and (n.decorator_list or n.name.startswith("_")):
            raise ValueError("invalid function")
    remaining = 4096

    def output(*args, sep=" ", end="\n"):
        nonlocal remaining
        if type(sep) != str or type(end) != str:
            raise ValueError("invalid separator")
        line = sep.join(map(str, args)) + end
        remaining -= len(line)
        if remaining < 0:
            raise ValueError("output limit")
        sys.stdout.write(line)

    env = {k: getattr(builtins, k) for k in NAMES}
    env.update(names)
    env.update(print=output, __builtins__={})
    exec(compile(tree, "<calculation>", "exec"), env)


if __name__ == "__main__":
    if sys.platform != "win32":
        import resource
        memory = int(sys.argv[1]) << 20
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        resource.setrlimit(resource.RLIMIT_CPU, (6, 6))
    try:
        run(*json.load(sys.stdin))
    except Exception as exc:
        print("Error:", type(exc).__name__, str(exc)[:180], file=sys.stderr)
        sys.exit(1)
