"""Find literal environment reads without importing or executing an app.

Follow explicit imports, including aliases. Leave arbitrary assignments and
dynamic keys unresolved. Keep the manager's existing uppercase name filter.
"""

import ast
import re
from collections.abc import Iterable

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _scope_nodes(body: Iterable[ast.AST]) -> Iterable[ast.AST]:
    """Visit defaults, annotations and decorators in the enclosing scope."""
    pending = list(body)
    while pending:
        node = pending.pop()
        yield node
        if isinstance(node, _FUNCTIONS):
            # ast.arguments includes defaults and every parameter annotation.
            # Parameter names only shadow imports inside the function body.
            pending.append(node.args)
            if not isinstance(node, ast.Lambda):
                pending.extend(node.decorator_list)
                if node.returns is not None:
                    pending.append(node.returns)
        elif isinstance(node, ast.ClassDef):
            pending.extend(node.decorator_list + node.bases + node.keywords)
        elif isinstance(node, _COMPREHENSIONS):
            # Only the outermost iterable runs in the enclosing scope.
            pending.append(node.generators[0].iter)
            # A walrus in a comprehension can rebind an enclosing name.
            for child in ast.walk(node):
                if isinstance(child, ast.NamedExpr):
                    yield child.target
        else:
            pending.extend(ast.iter_child_nodes(node))


def _bindings(nodes: list[ast.AST], outer: dict[str, str]) -> dict[str, str]:
    # These names select host credentials for Docker. If a binding is
    # ambiguous anywhere in this scope, don't assume it refers to os.
    imports: dict[str, str] = {}
    shadowed = set()
    for node in nodes:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                name = alias.asname or alias.name.split(".")[0]
                if isinstance(node, ast.Import):
                    # "import os.path" binds os, "import os.path as p" binds p.
                    target = alias.name if alias.asname else name
                elif node.module == "os" and not node.level:
                    target = f"os.{alias.name}"
                else:
                    shadowed.add(name)
                    continue
                if target not in {"os", "os.environ", "os.getenv"}:
                    shadowed.add(name)
                elif imports.setdefault(name, target) != target:
                    shadowed.add(name)
        elif isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            shadowed.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            shadowed.add(node.name)
        elif (
            isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar))
            and node.name
        ):
            shadowed.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            shadowed.add(node.rest)
    return {k: v for k, v in (outer | imports).items() if k not in shadowed}


def _qualified_name(expr: ast.expr, aliases: dict[str, str]) -> str:
    attributes = []
    while isinstance(expr, ast.Attribute):
        attributes.append(expr.attr)
        expr = expr.value
    if isinstance(expr, ast.Name) and expr.id in aliases:
        return ".".join([aliases[expr.id], *reversed(attributes)])
    return ""


def _read_key(node: ast.AST, aliases: dict[str, str]) -> ast.expr | None:
    if isinstance(node, ast.Call):
        getter = _qualified_name(node.func, aliases)
        if getter not in {"os.getenv", "os.environ.get", "os.environ.__getitem__"}:
            return None
        if node.args:
            return node.args[0]
        return next((kw.value for kw in node.keywords if kw.arg == "key"), None)

    # AugAssign reads the old value even though its target has Store context.
    if isinstance(node, ast.AugAssign):
        node = node.target
    elif not (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load)):
        return None
    if (
        isinstance(node, ast.Subscript)
        and _qualified_name(node.value, aliases) == "os.environ"
    ):
        return node.slice
    return None


def _reads(
    body: Iterable[ast.AST], outer: dict[str, str], *, in_class: bool = False
) -> Iterable[str]:
    nodes = list(_scope_nodes(body))
    aliases = _bindings(nodes, outer)
    # A method closes over the surrounding function or module.
    enclosing = outer if in_class else aliases
    for node in nodes:
        if isinstance(node, _FUNCTIONS):
            args = {
                arg.arg
                for arg in ast.iter_child_nodes(node.args)
                if isinstance(arg, ast.arg)
            }
            inherited = {k: v for k, v in enclosing.items() if k not in args}
            yield from _reads(
                [node.body] if isinstance(node, ast.Lambda) else node.body, inherited
            )
        elif isinstance(node, ast.ClassDef):
            yield from _reads(node.body, enclosing, in_class=True)
        elif isinstance(node, _COMPREHENSIONS):
            first, *rest = node.generators
            result = (
                [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
            )
            yield from _reads([first.target, *first.ifs, *rest, *result], enclosing)
        else:
            key = _read_key(node, aliases)
            if (
                isinstance(key, ast.Constant)
                and isinstance(key.value, str)
                and re.fullmatch(r"[A-Z0-9_]+", key.value)
            ):
                yield key.value


def environment_names(tree: ast.Module) -> set[str]:
    """Use the conventional os spelling unless the source binds it elsewhere."""
    return set(_reads(tree.body, {"os": "os"}))
