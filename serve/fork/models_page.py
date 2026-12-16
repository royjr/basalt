"""The Models page (FORK.md): the models in the config's folder with what their headers say, their settings, the downloads
under way, and Basalt models on Hugging Face to download. Downloads run in `basalt-ctl.sh`'s background downloader, the
same one `basalt pull` and the terminal menu use, so a download started here shows there and goes on after the page closes.

route(handler, path) answers GET /models, GET /api/fork/... and POST /api/fork/...; it returns False for any other path.
Every /api/fork route needs the API key when the server has one; a POST must also come from the server's own page."""
from __future__ import annotations

import json
import threading
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from serve.fork import community, modelinfo

ROOT = Path(__file__).resolve().parents[2]
CTL = ROOT / "tools" / "basalt-ctl.sh"
PAGE = ROOT / "serve" / "web" / "index.html"          # the Console's shell; fork.js shows its Models view
OFFICIAL = "jesdga"
# the settings the page edits, each a key of a model entry in the config (docs/configuration)
SETTINGS = ("alias", "max-context", "kv", "max-running", "spec", "ple-io", "vision", "reasoning-effort",
            "temperature", "top-p", "top-k", "min-p", "idle-unload")


def config_path() -> Path | None:
    argv = sys.argv
    for i, a in enumerate(argv):
        if a == "--config" and i + 1 < len(argv):
            return Path(argv[i + 1]).resolve()
        if a.startswith("--config="):
            return Path(a.split("=", 1)[1]).resolve()
    return None


def models_dir() -> Path | None:
    c = config_path()
    return Path(os.environ.get("BASALT_MODELS") or (c.parent / "models")) if c else None


def _ctl(*args, timeout=30) -> tuple[int, str]:
    env = dict(os.environ, BASALT_CONFIG=str(config_path()), NO_COLOR="1")
    p = subprocess.run([str(CTL), *args], env=env, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    return p.returncode, (p.stdout + p.stderr).strip()


# ---- the machine, for the fit of a download ----
_machine: dict = {}


def machine() -> dict:
    if not _machine:
        gpu, gpu_b = "", 0
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=5).stdout.strip().splitlines()
            if out:
                gpu = out[0].split(",")[0].strip()
                gpu_b = sum(int(x.split(",")[1]) for x in out) * 1048576
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
        ram = 0
        try:
            with open("/proc/meminfo") as f:
                ram = int(next(l for l in f if l.startswith("MemTotal")).split()[1]) * 1024
        except (OSError, StopIteration, ValueError):
            pass
        _machine.update(gpu=gpu, gpu_bytes=gpu_b, ram_bytes=ram)
    return _machine


def fit(size: int) -> str:
    """The same rough guide as `basalt pull`: fits, slower (part in RAM), or too big."""
    m = machine()
    if not m["gpu_bytes"]:
        return "unknown"
    if size <= m["gpu_bytes"] + 16e9:
        return "fits"
    if size <= m["gpu_bytes"] + m["ram_bytes"] / 2:
        return "slower"
    return "too big"


# ---- what the config says about each model ----
def _read_config() -> dict:
    return json.loads(config_path().read_text())


def _entry_for(cfg: dict, file: Path) -> dict | None:
    here = config_path().parent
    for e in cfg.get("models", []):
        m = e.get("model")
        if isinstance(m, str) and (here / os.path.expanduser(m)).resolve() == file.resolve() and not file.is_dir():
            return e
    return None


def _inherited(cfg: dict, file: Path) -> dict:
    """The settings a model gets without an entry of its own: the folder entry's, over the engine section's."""
    out = dict(cfg.get("engine", {}))
    here = config_path().parent
    for e in cfg.get("models", []):
        m = e.get("model")
        if isinstance(m, str) and (here / os.path.expanduser(m)).resolve() in (file.parent.resolve(), file.parent.parent.resolve()):
            out.update({k: v for k, v in e.items() if k != "model"})
    return out


# the engine's settings, which the server passes on unread (the engine refuses a bad one only when the model loads)
ENGINE_CHOICES = {"kv": ("fp16", "int8", "nvfp4", "k8v4", "k8v5", "fp8"), "ple-io": ("direct", "ram")}
ENGINE_COUNTS = {"max-context": 1, "spec": 0}           # whole numbers, at least this


def _check_engine_value(k: str, v):
    if k in ENGINE_CHOICES and v not in ENGINE_CHOICES[k]:
        raise ValueError(f"{k}: one of {', '.join(ENGINE_CHOICES[k])}, not {v!r}")
    if k in ENGINE_COUNTS and (isinstance(v, bool) or not isinstance(v, int) or v < ENGINE_COUNTS[k]):
        raise ValueError(f"{k}: a whole number from {ENGINE_COUNTS[k]}, not {v!r}")


LAST_FIT: dict[str, dict] = {}         # the last save's plan, by file: the page says what it means

# the settings that change what a model needs in memory: the ones its plan is asked with
PLAN_FLAGS = ("max-context", "kv", "max-running", "spec", "ple-io", "kv-pool", "vram-reserve-mib", "ram-reserve-mib")


def _engine_used_mib() -> int:
    """GPU memory the running engines hold (the server's own): a start that replaces them gets it back."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-compute-apps=used_memory", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
        return sum(int(x) for x in out.split() if x.strip().isdigit())
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0


def _plan(words: list[str], file: Path, reclaim: int) -> dict | None:
    """The engine's memory plan (`basalt --gpu-plan`, a dry run that loads nothing) for this model with these words."""
    cmd = [str(ROOT / "bin" / "basalt"), "--model", str(file), *words, "--gpu-plan"] + \
          (["--plan-reclaim-mib", f"0:{reclaim}"] if reclaim else [])
    try:
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        return json.loads(run.stdout.strip().splitlines()[-1]).get("memory")
    except (OSError, subprocess.SubprocessError, ValueError, IndexError, AttributeError):
        return None


def fit_check(cfg: dict, file: Path) -> dict | None:
    """Whether the model's settings fit this machine, by the engine's own memory plan: {"verdict": "fits" | "ram" | "no",
    "why", "largest"}: for a context that doesn't fit, about the largest that does. None when the engine can't say
    (a model it has no plan for, no engine here)."""
    from serve.config import engine_groups, engine_words
    from serve.engine.vision import flag_refused
    merged = {**_inherited(cfg, file), **{k: v for k, v in (_entry_for(cfg, file) or {}).items()
                                           if k not in ("model", "default", "alias")}}
    words: list[str] = []
    for k, v in merged.items():
        name = str(k).strip().lower().replace("_", "-").removeprefix("--")
        if name not in PLAN_FLAGS:
            continue
        try:
            words += engine_words(k, v)
        except ValueError:
            continue
    # a shared setting this model has no such flag for is left out, as the server does
    groups = engine_groups(words)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as ex:
        refused = list(ex.map(lambda g: flag_refused(str(ROOT / "bin" / "basalt"), str(file), g), groups))
    words = [w for g, r in zip(groups, refused) if not r for w in g]
    reclaim = _engine_used_mib()
    plan = _plan(words, file, reclaim)
    if not plan or plan.get("verdict") not in ("fits", "ram", "no"):
        return None
    out = {"verdict": plan["verdict"], "why": plan.get("why") or "", "context": plan.get("context")}
    if plan["verdict"] == "no" and plan.get("context"):
        # the context that fits: the room left by the KV each token takes, then checked with the engine
        card = (plan.get("cards") or [{}])[0]
        per = ((card.get("kv") or {}).get("per_token")) or 0
        short = card.get("used", 0) + card.get("reserve", 0) - card.get("free", 0)
        if per and short > 0:
            try_ctx = int(plan["context"] - short / per)
            for _ in range(4):
                try_ctx = try_ctx // 1024 * 1024
                if try_ctx < 4096:
                    break
                w = [x for g in engine_groups(words) if g[0] != "--max-context" for x in g] + ["--max-context", str(try_ctx)]
                p2 = _plan(w, file, reclaim)
                if p2 and p2.get("verdict") in ("fits", "ram"):
                    out["largest"] = try_ctx
                    break
                try_ctx = int(try_ctx * 0.95)
    return out


def save_settings(name: str, settings: dict) -> dict:
    """Give the model `name` (a file in the models folder) these settings in an entry of its own; an empty value drops a
    setting, and an entry left with only its file is removed (when a folder entry covers it). Checked as the server would
    read it before it replaces the file. One save at a time, across processes too (the page, `basalt set`)."""
    import fcntl
    lock = config_path().with_name(f".{config_path().name}.lock")
    with open(lock, "a") as fd:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            return _save_settings(name, dict(settings))
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)


def _save_settings(name: str, settings: dict) -> dict:
    mdir = models_dir()
    file = mdir / name
    if name.count("/") > 1 or ".." in name or name.startswith("/") or not file.is_file() or not name.endswith(".basalt"):
        raise ValueError(f"no model {name}")
    cfg = _read_config()
    entry = _entry_for(cfg, file)
    if entry is None:
        rel = os.path.relpath(file, config_path().parent)
        entry = {"model": rel}
        cfg.setdefault("models", []).append(entry)
    if "default" in settings:                  # one model at most: the star moves here from wherever it was
        for e in cfg.get("models", []):
            e.pop("default", None)
        if settings.pop("default") is True:
            entry["default"] = True
    for k, v in settings.items():
        if k not in SETTINGS:
            raise ValueError(f"{k} is not a setting this page edits")
        if v not in ("", None):
            _check_engine_value(k, v)
        if v in ("", None):
            entry.pop(k, None)
        else:
            entry[k] = v
    def where(e):
        return (config_path().parent / os.path.expanduser(e.get("model") or "")).resolve()
    if any(where(e) == mdir.resolve() for e in cfg.get("models", [])):
        for e in list(cfg.get("models", [])):  # the folder's files left with only their file: the folder entry covers them
            f = where(e)
            if set(e) == {"model"} and f.is_file() and mdir.resolve() in (f.parent, f.parent.parent):
                cfg["models"].remove(e)
    import contextlib
    import io
    from serve.config import build_parser, model_settings
    path = config_path()
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.check")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n")
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):        # the server's own reading of every value, as at its start
            model_settings(build_parser(), ["--config", str(tmp)])
    except (ValueError, SystemExit) as e:
        tmp.unlink(missing_ok=True)
        lines = [l for l in err.getvalue().splitlines() if "error:" in l]
        raise ValueError(lines[-1].split("error:", 1)[1].strip() if lines else str(e)) from None
    # a change to what the model needs in memory: the engine's plan says first whether it fits (loading nothing)
    LAST_FIT.pop(name, None)
    if any(k in PLAN_FLAGS for k in settings):
        fit = fit_check(cfg, file)
        if fit and fit["verdict"] == "no" and "card" in fit["why"]:      # the GPU is short: it would fail to load
            tmp.unlink(missing_ok=True)
            ctx = fit.get("context")
            more = f" About {fit['largest']:,} tokens of context fit." if fit.get("largest") else ""
            short = re.search(r"(\d+) MiB short", fit["why"])
            why = f"it is {int(short.group(1)) * 1048576 / 1e9:.1f} GB short, even with part of the model in RAM" if short \
                else fit["why"].split(": ", 1)[-1].split(" (--")[0]
            raise ValueError(f"that doesn't fit on your GPU{f' at a context of {ctx:,}' if ctx else ''}: {why}.{more}")
        if fit:
            LAST_FIT[name] = fit
    shutil.copy2(path, path.with_name(path.stem + ".before-models-page.json"))
    os.replace(tmp, path)
    return {k: v for k, v in entry.items() if k not in ("model", "default")}


# ---- downloads: the state files basalt-ctl.sh's downloader keeps ----
def _state(stage: Path) -> dict:
    try:
        return dict(l.split("=", 1) for l in (stage / "state").read_text().splitlines() if "=" in l)
    except OSError:
        return {}


def _alive(pid) -> bool:
    """The download's own process still running: alive, and still basalt-ctl.sh (a pid left in an old state file may
    belong to some other program by now)."""
    try:
        os.kill(int(pid), 0)
        return b"basalt-ctl" in Path(f"/proc/{int(pid)}/cmdline").read_bytes()
    except (ValueError, TypeError, ProcessLookupError, PermissionError, OSError):
        return False


def _stage(req) -> Path | None:
    """The download named by a request's id: a folder right inside .incoming, or None."""
    i = str(req.get("id", "")) if isinstance(req, dict) else ""
    stage = models_dir() / ".incoming" / i
    return stage if i and "/" not in i and i not in (".", "..") and stage.is_dir() else None


def _bytes(stage: Path) -> int:
    return sum(f.stat().st_size for f in stage.rglob("*") if f.is_file())


def _started() -> float:
    """When this server process started (epoch seconds); 0 when it cannot be told."""
    try:
        ticks = int(open("/proc/self/stat").read().rsplit(")", 1)[1].split()[19])
        boot = next(float(l.split()[1]) for l in open("/proc/stat") if l.startswith("btime"))
        return boot + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError, StopIteration):
        return 0.0


_router = None                  # the server's router, handed over by the hook in serve/handler.py


def _served(h) -> dict[str, str | None]:
    """The model files the server has checked (it picks up new ones while it runs): file -> None when it serves it,
    else why it refused it."""
    r = _router
    try:
        return {sl.file: (None if sl.state == "ready" else sl.error) for sl in r.registry.slots if sl.state != "starting"} \
            if r is not None and r.registry else {}
    except Exception:
        return {}


def downloads(served: dict | None = None) -> list[dict]:
    inc = models_dir() / ".incoming"
    out, now = [], time.time()
    if not inc.is_dir():
        return out
    for stage in sorted(p for p in inc.iterdir() if p.is_dir()):
        st = _state(stage)
        if not st:
            continue
        size, got = int(st.get("size") or 0), min(_bytes(stage), int(st.get("size") or 0))
        alive = _alive(st.get("pid"))
        started, sb = float(st.get("started") or now), int(st.get("start_bytes") or 0)
        rate = (got - sb) / max(now - started, 1) if alive else 0
        status = st.get("status", "")
        out.append({"id": stage.name, "repo": st.get("repo"), "path": st.get("path"), "size": size, "bytes": got,
                    "rate": rate, "eta": (size - got) / rate if rate > 1e5 else None,
                    "state": ("verifying" if status == "verifying" else "running") if alive else
                             ("interrupted" if status == "running" else "failed"),
                    "error": status[len("failed: "):] if status.startswith("failed") else None})
    done = inc / "done"
    started = _started()
    if done.is_file():
        for line in done.read_text().splitlines():
            t, repo, dest = (line.split("\t") + ["", "", ""])[:3]
            if t and now - float(t) < 3600 and float(t) > started:     # a restart since serves it: nothing to say
                out.append({"id": "", "repo": repo, "path": os.path.basename(dest), "state": "done", "ago": now - float(t),
                            "served": bool(served) and os.path.basename(dest) in served and served[os.path.basename(dest)] is None,
                            "refused": (served or {}).get(os.path.basename(dest))})
    return out


def _origins() -> dict[str, tuple[str, str, str]]:
    """file -> (repo, path, sha256), from the record the downloader keeps."""
    out = {}
    try:
        for line in (models_dir() / ".origins").read_text().splitlines():
            f, repo, path, sha = (line.split("\t") + ["", "", "", ""])[:4]
            out[os.path.realpath(f)] = (repo, path, sha)
    except OSError:
        pass
    return out


def installed() -> list[dict]:
    mdir = models_dir()
    cfg = _read_config()
    origins = _origins()
    speeds = community.Speeds(machine()["gpu"])
    out = []
    for f in sorted(mdir.glob("*.basalt")) + sorted(mdir.glob("*/*.basalt")):     # its own, and in makers' folders
        if f.name.startswith(".") or f.parent.name.startswith("."):
            continue
        row = {"file": f.relative_to(mdir).as_posix(), "bytes": f.stat().st_size, "fit": fit(f.stat().st_size)}
        try:
            row["summary"] = modelinfo.info(str(f))["summary"]
        except Exception as e:                       # a file that does not open is still listed, with why
            row["error"] = str(e)
        entry = _entry_for(cfg, f)
        row["settings"] = {k: v for k, v in (entry or {}).items() if k not in ("model", "default")}
        row["default"] = bool(entry and entry.get("default") is True)
        row["inherited"] = {k: v for k, v in _inherited(cfg, f).items() if k in SETTINGS}
        o = origins.get(os.path.realpath(f))
        row["origin"] = {"repo": o[0], "path": o[1]} if o else None
        row["speed"] = speeds.for_file(f.name)
        out.append(row)
    return out


# ---- Hugging Face ----
def _hf(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "basalt-models-page"})
    tok = os.environ.get("HF_TOKEN") or _hf_token()
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def _hf_token() -> str:
    try:
        return (Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "token").read_text().strip()
    except OSError:
        return ""


SORTS = {"trending": "trendingScore", "likes": "likes", "downloads": "downloads", "created": "createdAt",
         "updated": "lastModified", "params_desc": None, "params_asc": None,     # the Hugging Face page's sorts
         "fastest": "downloads"}                                                 # ...and the community's runs on this GPU


def params_of(row: dict) -> float | None:
    """A repo's parameter count: what Hugging Face knows, else the size in its name (35B-A3B: 35B; 480M: 0.48B)."""
    st = row.get("safetensors") if isinstance(row.get("safetensors"), dict) else {}
    if isinstance(st.get("total"), (int, float)) and st["total"]:
        return st["total"]
    name = row.get("id", "").split("/")[-1]
    m = re.findall(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*([BbMmTt])(?![A-Za-z])", name.replace("_", "-"))
    vals = [float(n) * {"b": 1e9, "m": 1e6, "t": 1e12}[u.lower()] for n, u in m]
    return max(vals) if vals else None


def hub_repos(author: str | None, search: str | None, sort: str = "trending") -> list[dict]:
    key = SORTS.get(sort, "trendingScore")
    q = [("filter", "basalt"), ("sort", key or "downloads"), ("limit", "100")]
    q += [("expand[]", e) for e in ("downloads", "likes", "lastModified", "createdAt", "trendingScore", "safetensors")]
    if author:
        q.append(("author", author))
    if search:
        q.append(("search", search))
    rows = _hf("https://huggingface.co/api/models?" + urllib.parse.urlencode(q))
    speeds = community.Speeds(machine()["gpu"])
    out = [{"id": r["id"], "downloads": r.get("downloads", 0), "likes": r.get("likes", 0),
            "updated": r.get("lastModified"), "created": r.get("createdAt"), "trending": r.get("trendingScore"),
            "params": params_of(r), "speed": speeds.for_repo(r["id"])} for r in rows]
    if sort == "fastest":                 # measured on this GPU first, then elsewhere, then not measured
        rank = lambda r: (0, -r["speed"]["decode"]) if r["speed"] and r["speed"]["same_gpu"] else \
            (1, -r["speed"]["decode"]) if r["speed"] else (2, 0)
        out.sort(key=rank)
    if key is None:                       # by parameters: those without a count go last either way
        known = sorted((r for r in out if r["params"]), key=lambda r: r["params"], reverse=sort == "params_desc")
        out = known + [r for r in out if not r["params"]]
    return out


def hub_files(repo: str) -> list[dict]:
    if repo.count("/") != 1 or any(c in repo for c in " ?#\\"):
        raise ValueError("a repo is OWNER/NAME")
    tree = _hf(f"https://huggingface.co/api/models/{repo}/tree/main?recursive=true")
    origins = {(r, p): (f, sha) for f, (r, p, sha) in _origins().items() if os.path.isfile(f)}
    running = {(d["repo"], d["path"]): d for d in downloads() if d["state"] in ("running", "verifying", "interrupted", "failed")}
    mdir = models_dir()
    speeds = community.Speeds(machine()["gpu"])
    out = []
    for f in tree:
        if f.get("type") != "file" or not f["path"].endswith(".basalt"):
            continue
        lfs = f.get("lfs") or {}
        size, sha = lfs.get("size", f.get("size", 0)), lfs.get("oid", "")
        row = {"path": f["path"], "size": size, "fit": fit(size), "local": None, "speed": speeds.for_file(f["path"], repo)}
        o = origins.get((repo, f["path"]))
        same = mdir / repo.split("/")[0] / os.path.basename(f["path"])     # in its maker's folder
        if not same.is_file():
            same = mdir / os.path.basename(f["path"])
        if o:
            row["local"] = "update" if sha and o[1] and o[1] != sha else "here"
        elif same.is_file() and same.stat().st_size == size:
            row["local"] = "here"
        d = running.get((repo, f["path"]))
        if d:
            row["download"] = d["state"]
        out.append(row)
    return out


# ---- the routes ----
def _send(h, code: int, body: bytes, ctype: str):
    h.send_response(code)
    h.send_header("Content-Type", ctype)
    h.send_header("Cache-Control", "no-cache")
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)


def route(h, path: str, router=None) -> bool:
    global _router
    if router is not None and hasattr(router, "registry"):
        _router = router
    if path == "/agent" or path.startswith("/agent/"):          # the agent, passed through (agent_proxy.py)
        from serve.fork import agent_proxy
        return agent_proxy.route(h, path)
    # the shell, inert without the data like the Console's; /models is also upstream's model list (an alias of
    # /v1/models), so only a browser asking for a page gets the page and every API client still gets the list
    if path == "/models" and h.command == "GET" and "text/html" in (h.headers.get("Accept") or ""):
        _send(h, 200, PAGE.read_bytes(), "text/html; charset=utf-8")
        return True
    if not path.startswith("/api/fork/"):
        return False
    if config_path() is None:
        h._json(404, {"error": {"message": "the Models page needs a server started with --config"}})
        return True
    if h.command == "GET" and not h._authorized():
        return True
    if h.command == "POST" and not h._own_page("models can be changed"):
        return True
    q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(h.path).query).items()}
    try:
        if h.command == "GET":
            if path == "/api/fork/models":
                m = machine()
                mdir = models_dir()
                return h._json(200, {"models": installed(), "downloads": downloads(_served(h)), "machine": m,
                                     "free": shutil.disk_usage(mdir if mdir.exists() else mdir.parent).free,
                                     "folder": str(mdir), "config": str(config_path()), "official": OFFICIAL}) or True
            if path == "/api/fork/totals":             # every model's totals added up (serve/fork/totals_all.py)
                from serve.fork.totals_all import all_totals
                return h._json(200, all_totals(config_path())) or True
            if path == "/api/fork/header":
                f = models_dir() / q.get("file", "")
                n = q.get("file", "/")
                if n.count("/") > 1 or ".." in n or n.startswith("/") or not f.is_file():
                    return h._json(404, {"error": {"message": "no such model"}}) or True
                return h._json(200, modelinfo.info(str(f))) or True
            if path == "/api/fork/hub":
                return h._json(200, {"repos": hub_repos(q.get("author"), q.get("search"), q.get("sort") or "trending")}) or True
            if path == "/api/fork/hub/files":
                return h._json(200, {"files": hub_files(q.get("repo", ""))}) or True
        else:
            req = json.loads(h._body(65536) or b"{}")
            if not isinstance(req, dict):
                raise ValueError("send a JSON object")
            if path == "/api/fork/download":
                repo, file = str(req.get("repo", "")), str(req.get("path", ""))
                if repo.count("/") != 1 or not file.endswith(".basalt") or file.startswith("-") or repo.startswith("-"):
                    return h._json(400, {"error": {"message": "name a repo and one of its .basalt files"}}) or True
                rc, out = _ctl("pull", repo, file)
                return h._json(200 if rc == 0 else 400, {"ok": rc == 0, "message": out}) or True
            if path == "/api/fork/cancel":
                stage = _stage(req)
                if stage is None:
                    return h._json(404, {"error": {"message": "no such download"}}) or True
                pid = _state(stage).get("pid")
                if _alive(pid):
                    try:
                        os.killpg(int(pid), 15)
                    except (ProcessLookupError, PermissionError):
                        pass
                    time.sleep(0.5)
                shutil.rmtree(stage, ignore_errors=True)
                return h._json(200, {"ok": True}) or True
            if path == "/api/fork/resume":
                stage = _stage(req)
                st = _state(stage) if stage else {}
                if not st.get("repo") or not st.get("path"):
                    return h._json(404, {"error": {"message": "no such download"}}) or True
                rc, out = _ctl("pull", st["repo"], st["path"])
                return h._json(200 if rc == 0 else 400, {"ok": rc == 0, "message": out}) or True
            if path == "/api/fork/settings":
                saved = save_settings(str(req.get("file", "")), req.get("settings") or {})
                return h._json(200, {"ok": True, "settings": saved, "fit": LAST_FIT.get(str(req.get("file", "")))}) or True
            if path == "/api/fork/restart":
                env = dict(os.environ, BASALT_CONFIG=str(config_path()))
                # under systemd, stopping the service kills everything in it, this restart too, before it starts the
                # server again: run it as a unit of its own (it was: the server stopped and stayed down)
                run = [str(CTL), "restart"]
                if os.environ.get("INVOCATION_ID") and shutil.which("systemd-run"):
                    run = ["systemd-run", "--user", "--collect", "--quiet", f"--setenv=BASALT_CONFIG={config_path()}", *run]
                subprocess.Popen(run, env=env, start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return h._json(200, {"ok": True}) or True
    except ValueError as e:
        return h._json(400, {"error": {"message": str(e)}}) or True
    except (OSError, urllib.error.URLError, subprocess.TimeoutExpired) as e:
        return h._json(502, {"error": {"message": f"{type(e).__name__}: {e}"}}) or True
    except Exception as e:                     # an answer whatever went wrong (a body too big, a bad entry upstream)
        return h._json(400 if "body" in type(e).__name__.lower() else 500, {"error": {"message": f"{type(e).__name__}: {e}"}}) or True
    h._json(404, {"error": {"message": "not found"}})
    return True


def main(argv: list[str]) -> int:
    """The terminal's way in (basalt-ctl.sh): `--config CFG settings FILE`, prints the model's own settings and the shared
    ones as KEY<US>OWN<US>SHARED lines (the unit separator keeps empty fields apart); `--config CFG set FILE KEY=VALUE...` saves them (an empty VALUE drops one)."""
    args, skip = [], False
    for a in argv:                                     # config_path() reads --config from sys.argv itself
        if skip or a.startswith("--config="):
            skip = False
            continue
        if a == "--config":
            skip = True
            continue
        args.append(a)
    if len(args) < 2:
        args = ["help", ""]
    cmd, file, rest = args[0], args[1], args[2:]
    if cmd == "settings":
        m = next((x for x in installed() if x["file"] == file), None)
        if m is None:
            print(f"no model {file}", file=sys.stderr)
            return 1
        for k in SETTINGS:
            print(f"{k}\x1f{m['settings'].get(k, '')}\x1f{m['inherited'].get(k, '')}")
        return 0
    if cmd == "set":
        values = {}
        for kv in rest:
            k, _, v = kv.partition("=")
            v = v.strip()
            try:
                values[k] = int(v) if v.lstrip("-").isdigit() else float(v) if v.replace(".", "", 1).isdigit() else v
            except ValueError:
                values[k] = v
        try:
            saved = save_settings(file, values)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
        print(", ".join(f"{k} {v}" for k, v in saved.items()) or "the shared settings")
        return 0
    print("usage: settings FILE | set FILE KEY=VALUE...", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
