"""Collector identity is a digest of the public declaration and script bytes."""

import ast
import builtins
import symtable
import hashlib
import io
import tokenize
import json
import re


class CollectorError(ValueError):
    """Stable protocol failure."""


def require(ok: bool, code: str = "INVALID_SPEC") -> None:
    if not ok:
        raise CollectorError(code)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode()


_INLINE = re.compile(
    r"(?i)(?:api[_-]?key|token|password|secret)\s*=\s*[^\s{&]+|-----BEGIN .*PRIVATE KEY|://[^/\s:]+:[^/\s]+@"
)
_COMPARISON = re.compile(r"(?i)\b(api[_-]?key|token|password|secret)\s*==")
# A standalone token in prose is weak evidence. Require a field boundary.
_COMMENT_FIELD = re.compile(
    r"(?im)(?:api[_-]?key|password|secret|(?<=[\w.-][_-])token"
    r"|(?:^|[#;,{\[])[ \t]*token)\s*:\s*[^\s{&]+"
)
_TEXT_FIELD = re.compile(r"(?i)(?:api[_-]?key|token|password|secret)\s*:\s*[^\s{&]+")
_ENV_REF = re.compile(
    r"""\bos\.(?:environ\[\s*["'][\w.-]+["']\s*\]|(?:getenv|environ\.get)\(\s*["'][\w.-]+["']\s*\))"""
    r"(?=\s*(?:$|[,;#]))"
)
_ENV_DEFAULT = re.compile(
    r"""\bos\.(?:getenv|environ\.get)\(\s*["']([\w.-]+)["']\s*,\s*(?:default\s*=\s*)?["'][^"']"""
)


def _check_text(text, *, fields=_TEXT_FIELD):
    """Reject recognizable static credentials without returning matching text."""
    # A query value may begin with "=". Check before masking comparisons.
    for field in re.finditer(r"[?&;][^=&;#\s]*==", text):
        require(not _INLINE.search(field[0]), "INVALID_SCRIPT")
    for match in _ENV_DEFAULT.finditer(text):
        require(not _SECRET.search(match[1]), "INVALID_SCRIPT")
    # Only exempt complete lookups, never the rest of the comment or a default.
    text = _COMPARISON.sub("comparison", text)
    text = _ENV_REF.sub("{env}", text)
    require(
        not _INLINE.search(text)
        and not fields.search(text)
        and not re.search(r"(?i)\bBearer[ \t]+[A-Za-z0-9._~+/-]+", text),
        "INVALID_SCRIPT",
    )


def _spec(value):
    fields = "version title description provider columns table keys time_column expected_rows dependencies"
    require(type(value) is dict and value.keys() == set(fields.split()))
    spec = dict(value)
    for name, limit in (("title", 120), ("description", 1000), ("provider", 80)):
        require(type(spec[name]) is str and 1 <= len(spec[name].strip()) <= limit)
        require(not re.search(r"[\0-\x1f\x7f-\x9f\ud800-\udfff]", spec[name]))
        require(not _INLINE.search(spec[name]))
        spec[name] = spec[name].strip()
    require(type(spec["version"]) is int and spec["version"] == 1)
    count = spec["expected_rows"]
    require(count is None or type(count) is int and 1 <= count <= 100_000)
    columns = spec["columns"]
    require(type(columns) is list and 1 <= len(columns) <= 64)
    for field in columns:
        require(type(field) is dict and field.keys() == {"name", "type"})
    for name in [spec["table"], *(field["name"] for field in columns)]:
        require(type(name) is str and re.fullmatch("[A-Za-z_][A-Za-z0-9_]{0,62}", name))
        require(not name.lower().startswith("sqlite_"))
    require(len({c["name"].lower() for c in columns}) == len(columns))
    types = {c["name"]: c["type"] for c in columns}
    require(all(type(t) is str and t in ("INTEGER", "TEXT", "REAL") for t in types.values()))
    keys = spec["keys"]
    require(
        type(keys) is list
        and keys
        and all(type(key) is str for key in keys)
        and len(set(keys)) == len(keys)
    )
    require(types.keys() >= set(keys))
    clock = spec["time_column"]
    require(clock is None or type(clock) is str and types.get(clock) == "TEXT")
    packages = spec["dependencies"]
    require(type(packages) is list and len(packages) <= 16)
    pattern = "[A-Za-z0-9][A-Za-z0-9._-]*(?:==[A-Za-z0-9][A-Za-z0-9._+-]*)?"
    for item in packages:
        require(type(item) is str and len(item) <= 100 and re.fullmatch(pattern, item))
    names = {re.sub("[-_.]+", "-", p.partition("==")[0].lower()) for p in packages}
    require(len(names) == len(packages))
    require(len(canonical(spec)) <= 16_384)
    return json.loads(canonical(spec))


def _literal(expr):
    if expr is None:
        return True
    try:
        ast.literal_eval(expr)
    except (TypeError, ValueError, RecursionError):
        return False
    return not any(isinstance(n, ast.Call) for n in ast.walk(expr))


def _declaration(node):
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return True
    if isinstance(node, ast.Expr):
        return isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if not (all(isinstance(t, ast.Name) for t in targets) and _literal(node.value)):
            return False
        annotations = [getattr(node, "annotation", None)]
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if not all(_literal(d) for d in node.args.defaults + node.args.kw_defaults):
            return False
        annotations = [
            node.returns,
            *(a.annotation for a in ast.walk(node.args) if isinstance(a, ast.arg)),
        ]
    else:
        return False
    unsafe = (ast.Call, ast.NamedExpr, ast.Lambda, ast.comprehension, ast.Await)
    return not any(isinstance(n, unsafe) for a in annotations if a for n in ast.walk(a))


_SECRET = re.compile(
    r"^key$|api[_-]?key|token(?!_count$)|secret|passw(?:d|ord)|authorization|credential|access[_-]?key",
    re.IGNORECASE,
)


def _static(expr):
    if isinstance(expr, ast.JoinedStr):
        return all(isinstance(part, ast.Constant) for part in expr.values)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        return _static(expr.left) and _static(expr.right)
    return isinstance(expr, ast.Constant)


def _credentials(tree, columns):
    def literal(name, expr):
        if name and _SECRET.search(name):
            if name == "key" and isinstance(expr, ast.Constant) and expr.value in columns:
                return
            if isinstance(expr, ast.Constant):
                require(not expr.value, "INVALID_SCRIPT")
            else:
                require(not _static(expr), "INVALID_SCRIPT")

    for node in ast.walk(tree):
        if isinstance(node, ast.arguments):
            positional = node.posonlyargs + node.args
            for arg, value in zip(reversed(positional), reversed(node.defaults)):
                literal(arg.arg, value)
            for arg, value in zip(node.kwonlyargs, node.kw_defaults, strict=True):
                literal(arg.arg, value)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                literal(ast.unparse(target), node.value)
        elif (
            isinstance(node, ast.Call)
            and len(node.args) >= 2
            and isinstance(node.args[0], ast.Constant)
        ):
            if ast.unparse(node.func).endswith(("getenv", "environ.get")):
                literal(str(node.args[0].value), node.args[1])
        elif isinstance(node, ast.keyword):
            literal(node.arg, node.value)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant):
                    literal(str(key.value), value)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            _check_text(node.value)


def _direct_reads(function):
    """Only loads in this function body, excluding annotations and nested scopes."""
    pending = list(function.body)
    nested = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda,
              ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp)
    while pending:
        node = pending.pop()
        if isinstance(node, nested):
            continue
        if isinstance(node, ast.AnnAssign):
            # A simple Store is not a read, but attribute bases and subscript operands are.
            pending.append(node.target)
            if node.value is not None:
                pending.append(node.value)
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            yield node.id
        pending.extend(ast.iter_child_nodes(node))


def _check_sibling_imports(tree, code):
    """A local import in another top-level function does not bind a global."""
    root = symtable.symtable(code, "<collector>", "exec")
    visible = set(vars(builtins)) | {"__name__", "__file__", "__builtins__"}
    imported = set()
    functions = {}
    # symtable marks even a bare module annotation as assigned. Only declarations
    # with a runtime value can provide the module binding.
    visible.update(s.get_name() for s in root.get_symbols() if s.is_imported())
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            visible.add(node.name)
        elif isinstance(node, ast.Assign):
            visible.update(target.id for target in node.targets)
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            visible.add(node.target.id)
    pending = list(root.get_children())
    while pending:
        scope = pending.pop()
        pending.extend(scope.get_children())
        for symbol in scope.get_symbols():
            if symbol.is_global() and (symbol.is_assigned() or symbol.is_imported()):
                visible.add(symbol.get_name())
    for child in root.get_children():
        if isinstance(child, symtable.Function):
            functions[child.get_name(), child.get_lineno()] = child
            imported.update(s.get_name() for s in child.get_symbols() if s.is_imported() and s.is_local())
    candidates = imported - visible
    if not candidates:
        return
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        table = functions.get((node.name, node.lineno))
        if table is None:
            continue
        unresolved = {s.get_name() for s in table.get_symbols()
                      if s.is_referenced() and s.is_global() and s.get_name() in candidates}
        require(not unresolved or unresolved.isdisjoint(_direct_reads(node)), "INVALID_SCRIPT")


def preview_collector(spec: dict, code: str) -> dict:
    preview, tree = _validated_script(spec, code)
    try:
        _check_sibling_imports(tree, preview["script"])
    except (SyntaxError, OverflowError, RecursionError):
        raise CollectorError("INVALID_SCRIPT") from None
    return preview


def _validated_script(spec, code):
    require(
        type(code) is str and not re.search(r"^\ufeff|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]", code), "INVALID_SCRIPT"
    )
    code = code.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n") + "\n"
    require(code.strip() and len(code.encode()) <= 65_536, "INVALID_SCRIPT")
    spec = _spec(spec)
    try:
        tree = ast.parse(code)
        compile(tree, "<collector>", "exec", dont_inherit=True)
    except (ValueError, SyntaxError, OverflowError, RecursionError):
        raise CollectorError("INVALID_SCRIPT") from None
    entries = [
        node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "collect"
    ]
    require(len(entries) == 1, "INVALID_SCRIPT")
    args = entries[0].args
    require(
        not (args.args or args.vararg or args.kwonlyargs or args.kwarg or args.posonlyargs),
        "INVALID_SCRIPT",
    )
    for node in tree.body:
        require(_declaration(node), "INVALID_SCRIPT")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            require(not node.decorator_list, "INVALID_SCRIPT")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            require(
                all((a.asname or a.name.split(".")[0]) not in ("*", "collect") for a in node.names),
                "INVALID_SCRIPT",
            )
        elif isinstance(node, ast.AsyncFunctionDef):
            require(node.name != "collect", "INVALID_SCRIPT")
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            require(
                not any(
                    isinstance(n, ast.Name) and n.id == "collect" and isinstance(n.ctx, ast.Store)
                    for n in ast.walk(node)
                ),
                "INVALID_SCRIPT",
            )
    for token in tokenize.generate_tokens(io.StringIO(code).readline):
        if token.type == tokenize.COMMENT:
            _check_text(token.string, fields=_COMMENT_FIELD)
    _credentials(tree, {c["name"] for c in spec["columns"]})
    binding = {"spec": spec, "script_sha256": digest(code.encode())}
    pin = digest(canonical(binding))
    return dict(
        binding, script=code, pin=pin, script_path=f"production/collectors/{pin}/collect.py"
    ), tree
