import ast
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import dataclass

COMPARISONS: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
}
ARITHMETIC: dict[type[ast.operator], type[ast.operator]] = {
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
    ast.Mult: ast.Div,
    ast.Div: ast.Mult,
    ast.FloorDiv: ast.Div,
    ast.Mod: ast.Mult,
    ast.BitAnd: ast.BitOr,
    ast.BitOr: ast.BitAnd,
}
IGNORED_FIELDS = {"annotation", "returns", "decorator_list"}
LOGGERS = {"log", "logger", "logging"}

type Place = tuple[str | int, ...]


@dataclass(frozen=True)
class Mutant:
    line: int
    change: str
    source: str


def mutants(source: str) -> Iterator[Mutant]:
    tree = ast.parse(source)
    original = ast.dump(tree)
    for place, node in _places(tree):
        for replacement in _mistakes(node):
            changed = _replaced(tree, place, replacement)
            if ast.dump(changed) != original:
                line = getattr(node, "lineno", 0)
                change = f"{_brief(node)} -> {_brief(replacement)}"
                yield Mutant(line, change, ast.unparse(changed) + "\n")


def _places(node: ast.AST, place: Place = ()) -> Iterator[tuple[Place, ast.AST]]:
    if place:
        yield place, node
    for name, value in ast.iter_fields(node):
        if name in IGNORED_FIELDS:
            continue
        if isinstance(value, ast.AST):
            yield from _places(value, (*place, name))
        elif isinstance(value, list):
            for number, item in enumerate(value):
                if isinstance(item, ast.AST):
                    yield from _places(item, (*place, name, number))


def _mistakes(node: ast.AST) -> Iterator[ast.AST]:
    match node:
        case ast.Compare(left=left, ops=[operator], comparators=comparators):
            yield ast.Compare(left, [COMPARISONS[type(operator)]()], comparators)
        case ast.BinOp(left=left, op=operator, right=right) if type(operator) in ARITHMETIC:
            yield ast.BinOp(left, ARITHMETIC[type(operator)](), right)
        case ast.BoolOp(op=ast.And(), values=values):
            yield ast.BoolOp(ast.Or(), values)
        case ast.BoolOp(op=ast.Or(), values=values):
            yield ast.BoolOp(ast.And(), values)
        case ast.UnaryOp(op=ast.Not() | ast.Invert() | ast.USub(), operand=operand):
            yield operand
        case ast.Constant(value=bool(value)):
            yield ast.Constant(not value)
        case ast.Constant(value=int(value) | float(value)):
            yield ast.Constant(value + 1)
        case ast.If(test=test, body=body, orelse=orelse) if _plain(test):
            yield ast.If(_negated(test), body, orelse)
        case ast.IfExp(test=test, body=body, orelse=orelse) if _plain(test):
            yield ast.IfExp(_negated(test), body, orelse)
        case ast.Return(value=value) if value is not None and not _is_none(value):
            yield ast.Return(ast.Constant(None))
        case ast.Raise():
            yield ast.Pass()
        case ast.Expr(value=ast.Call(func=function)) if not _is_logging(function):
            yield ast.Pass()


def _plain(test: ast.expr) -> bool:
    return isinstance(test, ast.Name | ast.Attribute | ast.Call | ast.Subscript | ast.NamedExpr)


def _negated(test: ast.expr) -> ast.expr:
    return ast.UnaryOp(ast.Not(), test)


def _is_none(value: ast.expr) -> bool:
    return isinstance(value, ast.Constant) and value.value is None


def _is_logging(function: ast.expr) -> bool:
    return (
        isinstance(function, ast.Attribute)
        and isinstance(function.value, ast.Name)
        and function.value.id in LOGGERS
    )


def _replaced(tree: ast.Module, place: Place, replacement: ast.AST) -> ast.Module:
    changed = deepcopy(tree)
    *path, last = place
    parent: object = changed
    for step in path:
        parent = parent[int(step)] if isinstance(parent, list) else getattr(parent, str(step))
    if isinstance(parent, list) and isinstance(last, int):
        parent[last] = deepcopy(replacement)
    else:
        setattr(parent, str(last), deepcopy(replacement))
    return ast.fix_missing_locations(changed)


def _brief(node: ast.AST) -> str:
    if isinstance(node, ast.If | ast.IfExp):
        node = node.test
    return ast.unparse(node).splitlines()[0]
