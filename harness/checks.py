"""After an edit: whether the file still holds together, told to the model in the edit's own result, so it fixes its own
slip before you read the diff. Syntax first (the language's own parser, which never runs the file), then a linter's
error-only rules where one is installed; and a formatter where the project asks for one in its config, so the file
lands in the project's style.

Only tools on this machine's PATH run, never the project's own (node_modules/.bin, a .venv): those are the project's
code, and running them is for Bash, which asks. Each check has a few seconds; a missing tool is skipped quietly."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

TIMEOUT = 8
MAX_LINES = 12
NOT_JSON = re.compile(r"(^|/)(tsconfig|jsconfig)[^/]*\.json$|/\.vscode/|devcontainer")   # JSON with comments: not plain JSON


def _run(cmd: list[str], cwd: Path) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL,
                           env={**os.environ, "NO_COLOR": "1"})
    except (OSError, subprocess.TimeoutExpired):
        return 0, ""
    return p.returncode, (p.stdout + p.stderr).strip()


def _tool(name: str) -> str | None:
    """On PATH only, and not inside a project's node_modules or .venv put there by an activated shell."""
    found = shutil.which(name)
    if not found or "node_modules" in found or "/.venv/" in found or "/venv/" in found:
        return None
    return found


def _python(p: Path) -> list[str]:
    try:
        compile(p.read_bytes(), str(p), "exec")
    except SyntaxError as e:
        return [f"line {e.lineno}: SyntaxError: {e.msg}"]
    except ValueError as e:
        return [str(e)]
    if ruff := _tool("ruff"):                      # errors only: undefined names, broken syntax, misused statements
        code, out = _run([ruff, "check", "--quiet", "--no-cache", "--output-format=concise", "--select", "E9,F63,F7,F82",
                          str(p)], p.parent)
        if code == 1 and out:
            return [ln.replace(str(p) + ":", "line ", 1) for ln in out.splitlines() if ln.startswith(str(p))]
    return []


def _cmd(tool: str, args: list[str]):
    def check(p: Path) -> list[str]:
        exe = _tool(tool)
        if not exe:
            return []
        code, out = _run([exe, *args, str(p)], p.parent)
        return [ln.replace(str(p), p.name) for ln in out.splitlines() if ln.strip()] if code else []
    return check


def _json(p: Path) -> list[str]:
    if NOT_JSON.search(str(p)):
        return []
    try:
        json.loads(p.read_text())
    except ValueError as e:
        return [f"invalid JSON: {e}"]
    return []


def _toml(p: Path) -> list[str]:
    try:
        tomllib.loads(p.read_text())
    except (ValueError, tomllib.TOMLDecodeError) as e:
        return [f"invalid TOML: {e}"]
    return []


def _yaml(p: Path) -> list[str]:
    try:
        import yaml
    except ImportError:
        return []
    try:
        list(yaml.safe_load_all(p.read_text()))
    except yaml.YAMLError as e:
        return [f"invalid YAML: {' '.join(str(e).split())}"]
    return []


CHECKS = {".py": _python, ".pyi": _python, ".js": _cmd("node", ["--check"]), ".mjs": _cmd("node", ["--check"]),
          ".cjs": _cmd("node", ["--check"]), ".json": _json, ".toml": _toml, ".yaml": _yaml, ".yml": _yaml,
          ".sh": _cmd("bash", ["-n"]), ".bash": _cmd("bash", ["-n"]), ".go": _cmd("gofmt", ["-e", "-l"]),
          ".php": _cmd("php", ["-l"]), ".rb": _cmd("ruby", ["-c"])}


# ---- formatting, where the project asks for it ----
def _up(p: Path, stop: Path, names: tuple[str, ...]) -> Path | None:
    """The nearest of these files from the file's folder up to the project's (or the filesystem's) root."""
    d = p.parent
    while True:
        for n in names:
            if (d / n).exists():
                return d / n
        if d == stop or d.parent == d:
            return None
        d = d.parent


def _formatter(p: Path, root: Path) -> list[str] | None:
    ext = p.suffix
    if ext in (".py", ".pyi"):
        cfg = _up(p, root, ("pyproject.toml", "ruff.toml", ".ruff.toml"))
        text = cfg.read_text(errors="replace") if cfg else ""
        if cfg and (cfg.name != "pyproject.toml" or "[tool.ruff.format]" in text) and (exe := _tool("ruff")):
            return [exe, "format", "--quiet", "--no-cache"]
        if "[tool.black]" in text and (exe := _tool("black")):
            return [exe, "--quiet"]
    if ext == ".go" and (exe := _tool("gofmt")):             # Go's one style: every Go project uses it
        return [exe, "-w"]
    if ext == ".rs" and _up(p, root, ("rustfmt.toml", ".rustfmt.toml")) and (exe := _tool("rustfmt")):
        return [exe, "--quiet"]
    if ext in (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".css", ".scss", ".html", ".vue", ".svelte", ".md", ".json", ".yaml", ".yml"):
        # only a config that is data, named on the command line, and loads no plugins: prettier runs a .js config (or a
        # plugin) as code, and the project's code doesn't run because a file was edited
        cfg = _up(p, root, (".prettierrc", ".prettierrc.json", ".prettierrc.yaml", ".prettierrc.yml", ".prettierrc.toml",
                            ".prettierrc.js", ".prettierrc.cjs", ".prettierrc.mjs", ".prettierrc.ts", "prettier.config.js",
                            "prettier.config.cjs", "prettier.config.mjs", "prettier.config.ts"))
        if cfg and cfg.suffix not in (".js", ".cjs", ".mjs", ".ts") and _data_config(cfg) and (exe := _tool("prettier")):
            return [exe, "--write", "--log-level", "warn", "--config", str(cfg)]
    return None


def _data_config(cfg: Path) -> bool:
    """A prettier config that is settings only: a mapping of options, no plugins. A config that is just a string names
    another config to load, which prettier may run as code, so it doesn't count."""
    text = cfg.read_text(errors="replace")
    if "plugin" in text:
        return False
    if cfg.suffix in ("", ".json"):
        try:
            return isinstance(__import__("json").loads(text), dict)
        except ValueError:
            if cfg.suffix == ".json":
                return False                      # not JSON: below, read as YAML
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    sep = "=" if cfg.suffix == ".toml" else ":"
    return bool(lines) and all(sep in ln or ln[:1].isspace() or ln.lstrip().startswith("-") for ln in lines) and sep in lines[0]


def after_edit(p: Path, root: str) -> tuple[str, int]:
    """What to add to an edit's result, and how many problems it found."""
    if not p.is_file() or p.stat().st_size > 2_000_000:
        return "", 0
    notes, problems = [], []
    stop = Path(root) if root and Path(root).is_dir() else Path(p.anchor)
    fmt = _formatter(p, stop)
    if fmt:
        before = p.read_bytes()
        code, out = _run([*fmt, str(p)], p.parent)
        if code == 0 and p.read_bytes() != before:
            notes.append(f"Formatted with {Path(fmt[0]).name} (the project's style): the file changed, so Read it again "
                         "before you edit it.")
    check = CHECKS.get(p.suffix.lower())
    if check:
        try:
            problems = check(p)
        except OSError:
            problems = []
    if problems:
        shown = problems[:MAX_LINES] + ([f"... and {len(problems) - MAX_LINES} more"] if len(problems) > MAX_LINES else [])
        notes.append(f"Problems in {p.name} after this edit (fix them):\n" + "\n".join(shown))
    return "\n".join(notes), len(problems)
