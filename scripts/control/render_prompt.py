#!/usr/bin/env python3
"""Render a control prompt template (docs/CONTRACTS.md section 16.3, step 3).

The template is .github/control/prompts/<name>.md on main. A placeholder is {{key}} on a
line of its own (key: lowercase letters, digits and underscores, starting with a letter).
Each value from the JSON vars file replaces its line as data inside a fenced block:

    ````data key=pr_labels
    ["T2", "memory"]
    ````

The fence is at least four backticks and longer than the longest backtick run in the value,
so a value cannot close its block and turn into prompt text. A string value is inserted as is (control
characters removed, line ends normalized); any other JSON value is pretty-printed JSON.

Refused, nothing written (exit 1):
- a placeholder with no value in the vars file (an unknown placeholder);
- a {{ or }} anywhere other than a whole-line {{key}};
- a value that fails the PII scan (prompts go to a third party: CONTRACTS section 16.4,
  CLAUDE.md rule 17);
- a template or rendered prompt over the size limits.
A vars key the template does not use is reported on stderr and ignored.

CLI:

    render_prompt.py <name> [<vars.json>] [--out .mkt/control/prompt.md] [--templates DIR]

Exit 0 written, 1 refused, 2 usage or file error.
"""

import json
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from control import REPO_ROOT  # noqa: E402
from lib import pii  # noqa: E402

__all__ = ["RenderError", "TEMPLATES_DIR", "MAX_TEMPLATE_BYTES", "MAX_PROMPT_BYTES",
           "placeholders", "fence_block", "render", "unused", "render_file"]

TEMPLATES_DIR = os.path.join(REPO_ROOT, ".github", "control", "prompts")
DEFAULT_OUT = os.path.join(REPO_ROOT, ".mkt", "control", "prompt.md")
MAX_TEMPLATE_BYTES = 100 * 1024
MAX_PROMPT_BYTES = 400 * 1024

_NAME = re.compile(r"^[a-z][a-z0-9-]{0,40}\Z")
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,63}\Z")
_LINE = re.compile(r"^\s*\{\{([a-z][a-z0-9_]{0,63})\}\}\s*$")
_CTRL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_TICKS = re.compile(r"`+")


class RenderError(ValueError):
    """The template or the vars break a rule; problems lists every one."""

    def __init__(self, problems):
        self.problems = list(problems)
        super(RenderError, self).__init__("; ".join(self.problems))


def placeholders(template):
    """[(line number, key)] of the whole-line placeholders. Raises RenderError on a stray brace pair."""
    found = []
    problems = []
    for n, line in enumerate(template.split("\n"), 1):
        m = _LINE.match(line)
        if m:
            found.append((n, m.group(1)))
        elif "{{" in line or "}}" in line:
            problems.append("line %d: a placeholder must stand alone on its line as {{key}}" % n)
    if problems:
        raise RenderError(problems)
    return found


def _as_text(value):
    if isinstance(value, str):
        text = value
    else:
        text = json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return _CTRL.sub("", text)


def fence_block(key, value):
    """The fenced data block for one value."""
    text = _as_text(value)
    longest = max([len(t) for t in _TICKS.findall(text)] or [0])
    fence = "`" * max(4, longest + 1)
    return "%sdata key=%s\n%s\n%s" % (fence, key, text.rstrip("\n"), fence)


def render(template, variables):
    """Return the rendered prompt. Raises RenderError."""
    if not isinstance(variables, dict):
        raise RenderError(["the vars must be a JSON object"])
    problems = []
    for k in variables:
        if not isinstance(k, str) or not _KEY.match(k):
            problems.append("a vars key is not lowercase letters, digits and underscores")
    found = placeholders(template)
    for n, key in found:
        if key not in variables:
            problems.append("line %d: no value for {{%s}}" % (n, key))
    for key in sorted(set(k for _n, k in found if k in variables)):
        if pii.scan(_as_text(variables[key])):
            problems.append("the value of %s fails the PII scan" % key)
    if problems:
        raise RenderError(problems)
    lines = template.split("\n")
    for n, key in found:
        lines[n - 1] = fence_block(key, variables[key])
    out = "\n".join(lines)
    if not out.endswith("\n"):
        out += "\n"
    if len(out.encode("utf-8")) > MAX_PROMPT_BYTES:
        raise RenderError(["the rendered prompt is larger than %d bytes" % MAX_PROMPT_BYTES])
    return out


def unused(template, variables):
    """Vars keys the template does not use."""
    used = set(k for _n, k in placeholders(template))
    return sorted(k for k in variables if k not in used)


def render_file(name, vars_path=None, out_path=DEFAULT_OUT, templates_dir=TEMPLATES_DIR):
    """Render .github/control/prompts/<name>.md into out_path. Returns the unused vars keys."""
    if not isinstance(name, str) or not _NAME.match(name):
        raise RenderError(["the prompt name must be lowercase letters, digits and dashes"])
    path = os.path.join(templates_dir, name + ".md")
    try:
        if os.path.getsize(path) > MAX_TEMPLATE_BYTES:
            raise RenderError(["the template is larger than %d bytes" % MAX_TEMPLATE_BYTES])
        with open(path, encoding="utf-8") as f:
            template = f.read()
    except (OSError, UnicodeDecodeError):
        raise RenderError(["no readable template %s.md in %s" % (name, templates_dir)])
    variables = {}
    if vars_path:
        try:
            with open(vars_path, encoding="utf-8") as f:
                variables = json.load(f)
        except (OSError, ValueError, UnicodeDecodeError):
            raise RenderError(["the vars file is not readable JSON"])
    text = render(template, variables)
    d = os.path.dirname(os.path.abspath(out_path))
    if not os.path.isdir(d):
        os.makedirs(d)
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, out_path)
    return unused(template, variables)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="render_prompt.py", description="Render a control prompt template.")
    ap.add_argument("name")
    ap.add_argument("vars", nargs="?", default="")
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--templates", default=TEMPLATES_DIR)
    args = ap.parse_args(argv)
    try:
        extra = render_file(args.name, args.vars or None, args.out, args.templates)
    except RenderError as e:
        for p in e.problems:
            sys.stderr.write("render_prompt.py: %s\n" % p)
        return 1
    except OSError as e:
        sys.stderr.write("render_prompt.py: cannot write the prompt (%s)\n" % e.__class__.__name__)
        return 2
    for k in extra:
        sys.stderr.write("render_prompt.py: warning: the template does not use %s\n" % k)
    print("rendered %s into %s" % (args.name, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
