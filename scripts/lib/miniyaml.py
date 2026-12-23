"""Minimal YAML-subset reader and writer for the department's data files.

The cloud image may not have PyYAML, and the hooks must fail closed on anything
they cannot read, so the data files use a small subset that this module parses
strictly. Supported shapes:

    key: scalar
    key: []                 empty list
    key: {}                 empty map
    key:                    followed by an indented block, one of:
      - scalar              list of strings
      - k: v                list of flat maps; continuation lines align
        k2: v2              with the first key after "- "
      sub: v                flat map

Scalars are always returned as strings. Quoted scalars ('...' or "...") are
unquoted. An empty value, "~" and "null" become "". A "#" starts a comment at
the start of a line or after whitespace, outside quotes.

Anything else raises MiniYamlError.
"""

import re

__all__ = ["MiniYamlError", "loads", "load", "dumps"]

_KEY = r"[A-Za-z0-9_][A-Za-z0-9_.\-]*"
_KEY_LINE = re.compile(r"^(" + _KEY + r"):(?:\s+(.*))?$")


class MiniYamlError(ValueError):
    pass


def _strip_comment(line):
    out = []
    quote = None
    prev = " "
    for ch in line:
        if quote:
            out.append(ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"') and (prev.isspace() or prev in ":-[,"):
            quote = ch
            out.append(ch)
        elif ch == "#" and prev.isspace():
            break
        else:
            out.append(ch)
        prev = ch
    return "".join(out).rstrip()


def _scalar(raw, lineno):
    v = raw.strip()
    if v in ("", "~", "null"):
        return ""
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        inner = v[1:-1]
        if v[0] == '"':
            inner = inner.replace('\\"', '"').replace("\\\\", "\\")
        else:
            inner = inner.replace("''", "'")
        return inner
    if v[0] in ("'", '"'):
        raise MiniYamlError(f"line {lineno}: unterminated quote")
    if v[0] in ("[", "{", "&", "*", "!", "|", ">", "%", "@", "`"):
        raise MiniYamlError(f"line {lineno}: unsupported value {v!r}")
    return v


def _indent(line):
    return len(line) - len(line.lstrip(" "))


def loads(text):
    for n, line in enumerate(text.splitlines(), 1):
        lead = line[: len(line) - len(line.lstrip(" \t"))]
        if "\t" in lead:
            raise MiniYamlError(f"line {n}: tabs are not allowed for indentation")
    lines = []
    for n, raw in enumerate(text.splitlines(), 1):
        if raw.strip() in ("---", "..."):
            continue
        s = _strip_comment(raw)
        if s.strip():
            lines.append((n, _indent(s), s.strip()))

    result = {}
    i = 0
    while i < len(lines):
        n, ind, s = lines[i]
        if ind != 0:
            raise MiniYamlError(f"line {n}: unexpected indentation")
        m = _KEY_LINE.match(s)
        if not m:
            raise MiniYamlError(f"line {n}: expected 'key: value'")
        key, rest = m.group(1), m.group(2)
        if key in result:
            raise MiniYamlError(f"line {n}: duplicate key {key!r}")
        i += 1
        if rest is not None and rest.strip() not in ("", "~", "null"):
            r = rest.strip()
            if r == "[]":
                result[key] = []
            elif r == "{}":
                result[key] = {}
            else:
                result[key] = _scalar(r, n)
            continue
        # block value
        block = []
        while i < len(lines) and lines[i][1] > 0:
            block.append(lines[i])
            i += 1
        result[key] = _block(block, n) if block else ""
    return result


def _block(block, keyline):
    base = block[0][1]
    if block[0][2].startswith("- ") or block[0][2] == "-":
        return _list(block, base)
    out = {}
    for n, ind, s in block:
        if ind != base:
            raise MiniYamlError(f"line {n}: inconsistent indentation in map")
        m = _KEY_LINE.match(s)
        if not m:
            raise MiniYamlError(f"line {n}: expected 'key: value' in map")
        k, v = m.group(1), m.group(2)
        if k in out:
            raise MiniYamlError(f"line {n}: duplicate key {k!r}")
        if v is not None and v.strip() in ("[]", "{}"):
            out[k] = [] if v.strip() == "[]" else {}
        else:
            out[k] = _scalar(v or "", n)
    return out


def _list(block, base):
    items = []
    current = None
    item_key_indent = None
    for n, ind, s in block:
        if ind == base and (s.startswith("- ") or s == "-"):
            body = s[2:].strip() if s != "-" else ""
            m = _KEY_LINE.match(body)
            if m:
                current = {}
                k, v = m.group(1), m.group(2)
                current[k] = _scalar(v or "", n)
                item_key_indent = base + 2
                items.append(current)
            else:
                current = None
                item_key_indent = None
                items.append(_scalar(body, n))
        elif current is not None and ind == item_key_indent:
            m = _KEY_LINE.match(s)
            if not m:
                raise MiniYamlError(f"line {n}: expected 'key: value' in list item")
            k, v = m.group(1), m.group(2)
            if k in current:
                raise MiniYamlError(f"line {n}: duplicate key {k!r} in list item")
            current[k] = _scalar(v or "", n)
        else:
            raise MiniYamlError(f"line {n}: unsupported structure in list")
    return items


def load(path):
    with open(path, encoding="utf-8") as f:
        return loads(f.read())


_PLAIN = re.compile(r"^[A-Za-z0-9_./@+=,()%][A-Za-z0-9_./@+=,()%:\- ]*$")


def _fmt(v):
    v = "" if v is None else str(v)
    if v == "":
        return '""'
    if _PLAIN.match(v) and not v.endswith(" ") and ": " not in v and " #" not in v \
            and v not in ("~", "null", "[]", "{}"):
        return v
    return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'


def dumps(data, comments=None):
    """Write a dict in the supported subset. `comments` maps key -> comment line."""
    comments = comments or {}
    out = []
    for key, value in data.items():
        if key in comments:
            out.append("# " + comments[key])
        if isinstance(value, list):
            if not value:
                out.append(f"{key}: []")
                continue
            out.append(f"{key}:")
            for item in value:
                if isinstance(item, dict):
                    first = True
                    for k, v in item.items():
                        prefix = "  - " if first else "    "
                        out.append(f"{prefix}{k}: {_fmt(v)}")
                        first = False
                else:
                    out.append(f"  - {_fmt(item)}")
        elif isinstance(value, dict):
            if not value:
                out.append(f"{key}: {{}}")
                continue
            out.append(f"{key}:")
            for k, v in value.items():
                out.append(f"  {k}: {_fmt(v)}")
        else:
            out.append(f"{key}: {_fmt(value)}")
    return "\n".join(out) + "\n"
