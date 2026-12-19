"""Run only as an isolated child. Read one bounded Python program from stdin."""
import ast
import builtins
import math
import sys


ALLOWED = (
    ast.Module, ast.Assign, ast.AugAssign, ast.Expr, ast.Constant, ast.Name, ast.Load,
    ast.Store, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.If, ast.IfExp,
    ast.List, ast.Tuple, ast.Dict, ast.Set, ast.Slice, ast.Subscript, ast.Attribute,
    ast.Call, ast.keyword, ast.For, ast.While, ast.Break, ast.Continue, ast.Pass,
    ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp, ast.comprehension,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.USub,
    ast.UAdd, ast.And, ast.Or, ast.Not, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt,
    ast.GtE, ast.In, ast.NotIn, ast.FunctionDef, ast.arguments, ast.arg, ast.Return,
)
NAMES = "abs all any bool complex dict divmod enumerate float int len list max min pow range reversed round set sorted str sum tuple zip".split()


def run(code):
    tree = ast.parse(code)
    tree.body = [s for s in tree.body if not (isinstance(s, ast.Import) and
                 len(s.names) == 1 and s.names[0].name == "math" and not s.names[0].asname)]
    for n in ast.walk(tree):
        if type(n) not in ALLOWED:
            raise ValueError("unsupported syntax: " + type(n).__name__)
        if isinstance(n, ast.Name) and n.id.startswith("_"):
            raise ValueError("private name")
        if isinstance(n, ast.Attribute) and not (
            isinstance(n.ctx, ast.Load) and isinstance(n.value, ast.Name)
            and n.value.id == "math" and not n.attr.startswith("_") and hasattr(math, n.attr)
        ):
            raise ValueError("only math functions/constants allowed")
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
    env.update(math=math, print=output, __builtins__={})
    exec(compile(tree, "<calculation>", "exec"), env)


if __name__ == "__main__":
    if sys.platform != "win32":
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (128 << 20, 128 << 20))
        resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    try:
        run(sys.stdin.read(4097))
    except Exception as exc:
        print("Error:", type(exc).__name__, str(exc)[:180], file=sys.stderr)
        sys.exit(1)
