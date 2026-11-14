"""The arguments of a Typst call as text: split, read, set; a body's indentation."""

import re
import textwrap

from .scan import INDENT, _code, _comment, _markup, _string


def split_args(args: str) -> list[str]:
    """The arguments of a call, stripped, split at the commas outside brackets and strings."""
    parts, depth, start, j = [], 0, 0, 0
    while j < len(args):
        c = args[j]
        end = _comment(args, j)
        if end is not None:
            j = end
            continue
        if c == '"':
            j = _string(args, j)
            continue
        if c in "([{":
            j = _code(args, j) if c != "[" else _markup(args, j)
            continue
        if c == "," and depth == 0:
            parts.append(args[start:j].strip())
            start = j + 1
        j += 1
    if args[start:].strip():
        parts.append(args[start:].strip())
    return parts


def _named(arg: str) -> tuple[str, str] | None:
    m = re.fullmatch(r"([A-Za-z_][\w-]*)\s*:\s*(.*)", arg, re.S)
    return (m.group(1), m.group(2)) if m else None


def _named_args(args: list[str]) -> dict[str, str]:
    """The named arguments of a call, {name: value as written}."""
    return {kv[0]: kv[1].strip() for kv in map(_named, args) if kv}


def _set_arg(args: list[str], name: str, value: str | None) -> list[str]:
    """The arguments with `name` set to `value` (None removes it), in its place or at the end."""
    out = list(args)
    at = next((i for i, a in enumerate(out) if (_named(a) or ("",))[0] == name), None)
    if value is None:
        if at is not None:
            del out[at]
    elif at is None:
        out.append(f"{name}: {value}")
    else:
        out[at] = f"{name}: {value}"
    return out


def _unquote(s: str) -> str | None:
    if len(s) >= 2 and s[0] == s[-1] == '"':
        return re.sub(r"\\(.)", r"\1", s[1:-1])
    return None


def quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def dedent(body: str) -> str:
    """The body as shown in the editor: without the newlines around it and its indentation."""
    return textwrap.dedent(body.strip("\n")).rstrip()


def indent(body: str) -> str:
    """The body as written in the source: on its own lines, indented."""
    body = body.strip("\n").rstrip()
    return "\n" + textwrap.indent(body, INDENT) + "\n" if body else "\n"
