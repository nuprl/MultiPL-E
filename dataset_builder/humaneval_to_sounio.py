"""Translate Python annotations and structured literals to Sounio stdlib calls."""

import ast
from dataclasses import dataclass

EFFECTS = " with Alloc, Mut, Panic, Div"


@dataclass(frozen=True)
class Type:
    kind: str
    args: tuple = ()


def parse_type(node):
    if isinstance(node, str):
        node = ast.parse(node, mode="eval").body
    if isinstance(node, ast.Name):
        # A fixed annotation-only contract: test values never select types.
        names = {"int": "bigint", "float": "f64", "bool": "bool", "str": "str"}
        if node.id in names:
            return Type(names[node.id])
        raise ValueError(f"Unsupported Sounio annotation: {node.id}")
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
        kinds = {
            "List": ("list", 1),
            "Tuple": ("tuple", None),
            "Dict": ("dict", 2),
            "Optional": ("option", 1),
            "Set": ("set", 1),
        }
        if node.value.id not in kinds:
            raise ValueError(f"Unsupported Sounio generic: {node.value.id}")
        kind, arity = kinds[node.value.id]
        nodes = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        if arity is not None and len(nodes) != arity:
            raise ValueError(f"Invalid arity for {node.value.id}")
        if kind == "tuple" and len(nodes) < 2:
            raise ValueError("A product needs at least two fields")
        result = Type(kind, tuple(parse_type(child) for child in nodes))
        if kind in ("dict", "set") and result.args[0] not in KEY_EQUALITY:
            raise ValueError("Unsupported Sounio key type")
        return result
    raise ValueError(
        f"Unsupported Sounio annotation: {ast.dump(node) if node else None}"
    )


@dataclass(frozen=True)
class Expression:
    kind: str
    value: object = None
    children: tuple = ()


class Rendered(str):
    """Keep the expected literal alongside its printable doctest form."""

    expr: Expression


def translate_type(annotation):
    return ty(parse_type(annotation))


def walk(t):
    yield t
    for arg in t.args:
        yield from walk(arg)


def split(t):
    """Lower a tuple to a right-nested product of word-sized handles."""
    return (t.args[0], t.args[1] if len(t.args) == 2 else Type("tuple", t.args[1:]))


def ty(t):
    if not t.args:
        return {
            "bigint": "BigInt",
            "str": "Text",
            "bool": "bool",
            "f64": "f64",
        }[t.kind]
    return (
        {
            "list": "HeapVec",
            "option": "Maybe",
            "tuple": "Product",
            "dict": "FlatMap",
            "set": "FlatSet",
        }[t.kind]
        + "<"
        + ",".join(map(ty, split(t) if t.kind == "tuple" else t.args))
        + ">"
    )


def ctor(t):
    return ty(t).replace("<", "::<", 1) + "::"


def empty(t):
    if t.kind == "tuple":
        return ctor(t) + "pair(" + ",".join(map(empty, split(t))) + ")"
    if t.args:
        return (
            ctor(t)
            + {
                "list": "new()",
                "option": "absent()",
                "dict": "empty_map()",
                "set": "empty_set()",
            }[t.kind]
        )
    return {
        "bigint": "big_from_i64(0)",
        "str": "text_new()",
        "bool": "false",
        "f64": "0.0",
    }[t.kind]


KEY_EQUALITY = {
    Type("str"): "text_eq",
    Type("bigint"): "big_eq",
    Type("tuple", (Type("bigint"), Type("bigint"))): "same_pair",
}


def eq(t):
    return KEY_EQUALITY[t]


def parts(e, t):
    if e.kind != "tuple" or len(e.children) != len(t.args):
        raise ValueError("Invalid tuple literal")
    return zip(
        (
            e.children[0],
            e.children[1]
            if len(e.children) == 2
            else Expression("tuple", children=e.children[1:]),
        ),
        split(t),
    )


class Translator:
    def __init__(self):
        self.stop = ["\n}"]
        self.type = None
        self.entry_point = None
        self.idx = 0

    def file_ext(self):
        return "sio"

    def gen_literal(self, value):
        return Expression("literal", value)

    def gen_var(self, name):
        return name

    def gen_list(self, values):
        return Expression("list", children=tuple(values))

    def gen_tuple(self, values):
        return Expression("tuple", children=tuple(values))

    def gen_set(self, values):
        return Expression("set", children=tuple(values))

    def gen_dict(self, keys, values):
        if len(keys) != len(values):
            raise ValueError("Dictionary literal keys/values differ in length")
        return Expression("dict", children=tuple(zip(keys, values)))

    def test_suite_prefix_lines(self, entry_point):
        return ["}", "", "fn main() -> i64" + EFFECTS + " {"]

    def test_suite_suffix_lines(self):
        return ["    0", "}", ""]

    def translate_prompt(self, name, args, returns, description):
        self.entry_point = name
        try:
            self.type = ([parse_type(a.annotation) for a in args], parse_type(returns))
        except ValueError:
            self.type = None
            return None
        self.idx = 0
        decl = ", ".join((a.arg + ": " + ty(t) for a, t in zip(args, self.type[0])))
        comments = "\n".join("// " + line for line in description.splitlines())
        sig = f"fn {name}({decl}) -> {ty(self.type[1])}{EFFECTS} {{\n"
        types = {part for t in [*self.type[0], self.type[1]] for part in walk(t)}
        kinds = {t.kind for t in types}
        imports = "use math::bigint::*;\nuse collections::heap_vec::*;\n"
        if "str" in kinds:
            imports += "use str::text::*;\n"
        if kinds & {"tuple", "option"}:
            imports += "use collections::products::*;\n"
        if kinds & {"dict", "set"}:
            imports += "use collections::flat_map::*;\n"
        if any(t.kind in ("dict", "set") and t.args[0].kind == "tuple" for t in types):
            imports += "fn same_pair(a: Product<BigInt,BigInt>, b: Product<BigInt,BigInt>) -> bool { big_eq(a.first(),b.first()) && big_eq(a.second(),b.second()) }\n"
        return imports + comments + "\n" + sig

    def name(self):
        self.idx += 1
        return "local" + str(self.idx)

    def literal(self, e, t):
        k = t.kind
        if k == "str":
            if not isinstance(e.value, str):
                raise ValueError("Expected a string literal")
            # Keep long strings and escape-sensitive characters out of source literals.
            if len(e.value) <= 96 and all(
                32 <= ord(c) < 127 and c not in ('"', "\\") for c in e.value
            ):
                return 'text_ascii("' + e.value + '")'
            v = self.name()
            return (
                "{\n    let "
                + v
                + " = text_new()\n"
                + "".join(f"    text_push({v},{ord(c)})\n" for c in e.value)
                + "    "
                + v
                + "\n}"
            )
        if k == "option":
            return (
                empty(t)
                if e.kind == "literal" and e.value is None
                else ctor(t) + "present(" + self.literal(e, t.args[0]) + ")"
            )
        if k == "tuple":
            return (
                ctor(t)
                + "pair("
                + ",".join((self.literal(c, a) for c, a in parts(e, t)))
                + ")"
            )
        if k in ("list", "dict", "set"):
            if e.kind != k:
                raise ValueError(f"Expected {k}")
            v = self.name()
            r = "{\n    var " + v + " = " + empty(t) + "\n"
            a = t.args[0]
            for c in e.children:
                if k == "list":
                    r += f"    assert({v}.try_push({self.literal(c, a)}))\n"
                if k == "dict":
                    r += f"    {v}.put({self.literal(c[0], a)}, {self.literal(c[1], t.args[1])}, {eq(a)})\n"
                if k == "set":
                    r += f"    {v}.include({self.literal(c, a)}, {eq(a)})\n"
            return r + "    " + v + "\n}"
        if k == "bigint":
            if e.kind != "literal" or type(e.value) != int:
                raise ValueError(e)
            if -(1 << 63) < e.value < 1 << 63:
                return f"big_from_i64({e.value})"
            return f'big_from_decimal("{e.value}")'
        if k == "bool" and type(e.value) is bool:
            return "true" if e.value else "false"
        if k == "f64" and type(e.value) in (int, float):
            return repr(float(e.value))
        raise ValueError(f"Invalid literal for {t}")

    def compare(self, actual, e, t, lines):
        k = t.kind
        if t.kind in ("list", "set", "dict") and e.kind != t.kind:
            raise ValueError(f"Expected {t.kind}")
        if not t.args:
            x = self.literal(e, t)
            if k in ("bigint", "str"):
                lines.append(f"assert({eq(t)}({actual},{x}))")
            else:
                lines.append(f"assert({actual} == {x})")
            return
        v = self.name()
        lines.append(f"let {v}: {ty(t)} = {actual}")
        if k == "tuple":
            for field, (c, a) in zip(("first", "second"), parts(e, t)):
                self.compare(f"{v}.{field}()", c, a, lines)
        if k == "option":
            if e.kind == "literal" and e.value is None:
                lines.append(f"assert(!{v}.has_value())")
            else:
                lines.append(f"assert({v}.has_value())")
                self.compare(f"{v}.unwrap_value()", e, t.args[0], lines)
        if k in ("list", "set", "dict"):
            method = {"list": "len", "set": "count_set", "dict": "count_map"}[k]
            lines.append(f"assert({v}.{method}() == {len(e.children)})")
            a = t.args[0]
            for i, c in enumerate(e.children):
                if k == "list":
                    self.compare(f"{v}.get({i})", c, a, lines)
                if k == "set":
                    lines.append(f"assert({v}.includes({self.literal(c, a)},{eq(a)}))")
                if k == "dict":
                    idx = self.name()
                    lines.extend(
                        [
                            f"let {idx} = {v}.find_key({self.literal(c[0], a)},{eq(a)})",
                            f"assert({idx} >= 0)",
                        ]
                    )
                    self.compare(f"{v}.value_at({idx})", c[1], t.args[1], lines)

    def finalize(self, e, side):
        if side == "lhs":
            return e
        before = self.idx
        self.idx = 0
        result = Rendered(self.literal(e, self.type[1]))
        result.expr = e
        self.idx = before
        return result

    def gen_call(self, f, args):
        if f not in ("candidate", self.entry_point):
            raise ValueError(f)
        # Calls use block-local temporaries. Keep duplicate calls comparable
        # without resetting the counter for bindings in the test function.
        before = self.idx
        self.idx = 0
        values = [self.literal(e, t) for e, t in zip(args, self.type[0], strict=True)]
        self.idx = before
        return self.entry_point + "(" + ", ".join(values) + ")"

    def deep_equality(self, left, right):
        lines = []
        self.compare(left, right.expr, self.type[1], lines)
        return "    " + "\n    ".join(lines)

    def no_completion_prompt_stub(self):
        return "    assert(false)\n    " + empty(self.type[1]) + "\n"
