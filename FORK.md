# Basalt+

Basalt+ ([royjr/basalt](https://github.com/royjr/basalt)) is [Basalt](https://github.com/jesdga95/basalt) with a few additions, kept
as a short stack of commits on the `royjr` branch on top of upstream `main`.

## Setup

```sh
git clone -b royjr https://github.com/royjr/basalt ~/basalt && cd ~/basalt
git remote add upstream https://github.com/jesdga95/basalt
cmake --workflow --preset release
ln -sf "$PWD/tools/basalt-ctl.sh" ~/.local/bin/basalt
```

Settings and models live outside the source tree, in `~/.basalt/`:

| Path | What |
|---|---|
| `~/.basalt/basalt_config.json` | the config (`BASALT_CONFIG` picks another) |
| `~/.basalt/basalt_config.totals*.json` | usage counters, written beside the config |
| `~/.basalt/models/` | `.basalt` model files |
| `~/.basalt/api_key` | the optional API key |
| `~/.basalt/logs/server.log` | the log of a background server |
| `~/.basalt/logs/agent.log` | the agent's log |
| `~/.basalt/agent/` | the agent's sessions, permission rules and skills |

A config that serves every model in the folder, loading each on its first request:

```json
{
  "version": 2,
  "models": [{ "model": "models" }],
  "engine": { "kv": "nvfp4" },
  "server": { "port": 8080, "host": "0.0.0.0", "lazy": true }
}
```

## The `basalt` command

| Command | Does |
|---|---|
| `basalt` | an interactive menu of everything below, with the server's status on top; Esc goes back a step |
| `basalt start` / `stop` / `restart` | the server in the background |
| `basalt status` | each model's state, the downloads under way, the local and Tailscale addresses, the key, the service, how many commits upstream `main` is ahead (fetched at most every 10 minutes), and a warning when the build is older than the files (`basalt build`) or the server runs older code than them (`basalt restart`) |
| `basalt logs` | follows the log |
| `basalt serve [flags]` | the server in the foreground |
| `basalt pull` | browse Basalt models on Hugging Face (the author's own, most downloaded, trending, a search) and pick one file of a repo, after a disk-space check |
| `basalt pull REPO [FILE]` | a repo's `.basalt` files with their sizes, a rough fit for this machine's GPU and RAM, and which are here or have a newer upload; or one of them downloaded in the background (asking first when it may not fit) |
| `basalt downloads [cancel FILE]` | the downloads under way, with progress, speed and time left; or one cancelled |
| `basalt models` | the models here: what each file's header says (family, shape, context, quantization, drafters, vision, sampling) and its own settings |
| `basalt set FILE KEY=VALUE...` | a model's own setting: `alias`, `max-context`, `kv`, `max-running`, `spec`, `ple-io`, `vision`, `reasoning-effort`, `temperature`, `top-p`, `top-k`, `min-p`, `idle-unload`; an empty value goes back to the shared one; `basalt restart` applies it |
| `basalt build [MODEL...]` | builds the engine and the Python environment: every model, or only those named (`qwen4exp`, `deepseek41`, ...) |
| `basalt update` | fetches upstream, merges it into this branch, builds (with the models of the last build), runs the fork tests and restarts a running server; any failure rolls back and leaves the server alone |
| `basalt enable` / `disable` | a systemd user service: starts at boot, restarts after a crash |
| `basalt key [new\|show\|off]` | the optional API key; clients send `Authorization: Bearer <key>` |
| `basalt agent [start\|stop\|restart\|status\|logs\|enable\|disable]` | the agent's own systemd user service (`basalt-agent.service`); `enable` also starts it at boot |
| `basalt doctor` | the engine's checks against the config |

Downloads run in the background (`curl`, resuming where they stopped, retrying on network errors, with the Hugging Face
login if there is one) and go on after the menu or the page closes. Each goes to `models/.incoming/` first, is checked
against the SHA-256 Hugging Face publishes, and moves into `models/` when it matches. A file whose name another model
already has gets its uploader's name added (`Qwen4-35B-A3B-NVFP4-someone.basalt`), so nothing is overwritten.

`models/.origins` records where each download came from and its hash, so a newer upload of the same file shows as
**update available**. An update downloads the whole file again (Hugging Face serves whole files to a plain download) and
replaces the old copy only once the new one has checked out.

## The Models page

`http://HOST:PORT/models` in a browser (an API client asking for `/models` still gets the model list), also linked from the Console's top bar: the models in the folder with what their headers say
(and the whole header on request), per-model settings saved to the config, the downloads under way with progress and
cancel or resume, and Basalt files on Hugging Face to download, with their fit for this machine. It drives the same
downloader as the terminal, so either one shows what the other started. With an API key, its data needs the key, like
the Console's; its changes are accepted only from the server's own page.

Settings are written as an entry of the model's own in the config (`{"model": "models/X.basalt", "max-context": 65536}`),
which wins over the folder entry and the `engine` section; the config is checked as the server would read it before it is
replaced, and the previous one is kept as `basalt_config.before-models-page.json`.

Community speeds: each model, Hugging Face repo and file shows the median decode (and 16K prefill) speed of the runs
people submitted to basaltllm.com (`basalt-bench --community`) on the same single GPU, and of the file's quant when its
name gives one; with none on this GPU the runs on others stand in, marked "elsewhere". "Fastest on your GPU" sorts the
repos by it. The public list (`https://basaltllm.com/api/runs`) is fetched by the server and kept an hour; nothing about
the machine is sent, and offline the page goes without the numbers (`serve/fork/community.py`).

The engine at a glance: every page's top bar carries the Console's experts map across its whole width, behind its links,
drawn its way (heat, sparks, ripples), with decode and prefill on a pill in the middle, from the state the bar already
follows (`serve/web/fork-engine.js`, loaded by `fork.js`).

## The agent

`http://HOST:PORT/agent`, a view of the Console's page beside Models: a coding agent on this machine's models, in the
manner of Claude Code. Each session works in a folder (any folder, or a sandbox: an empty folder seen as `/sandbox`, its
commands isolated with bubblewrap), with permission modes (ask first, accept edits, auto, plan) and per-project
"always allow" rules. Its tools: Read, Edit, MultiEdit, ApplyPatch, Write, Glob, Grep, Bash (with background processes,
BashOutput, KillShell, Wait), TodoWrite, Agent (subagents, also in the background), AskUserQuestion, Skill, WebFetch,
WebSearch, Cd, Worktree, the session tools and ExitPlanMode. Tool calls in one reply run in parallel.

The agent is its own service (`harness/`, `python -m harness`, on 127.0.0.1:8081), so restarting the server never stops
a task under way; the server passes `/agent/...` through to it, streams included. Sessions live in
`~/.basalt/agent/sessions/`; a page that reloads, sleeps or loses its connection picks up exactly where it was, the reply
being written included. Who may use it: with an API key, whoever has the key, as for the Console; without one, this
machine and the devices on the tailnet only (it runs commands), and never another site's page.

## Additions and their hooks

Each addition lives in files of its own. Where upstream code has to call it, the hook is a line or two, marked
`fork hook`. These are the only lines in upstream files that differ:

| Addition | Files of its own | Hook in upstream code |
|---|---|---|
| A `model` entry may name a folder: every `.basalt` file in it is a model, named after its file | `serve/fork/model_folders.py`, `serve/tests/test_fork_model_folders.py` | `serve/config.py`, `load_config_file()`: the loop over the entries |
| The model picker widens to the longest name | `serve/web/fork.css` | `serve/web/index.html`: the `fork.css` stylesheet line |
| The Models page; a Models link in the Console's top bar; a spinner in place of a model row's power button while it loads | `serve/fork/models_page.py`, `serve/fork/modelinfo.py`, `serve/fork/community.py`, `serve/web/fork-models.js`, `serve/web/fork-engine.js`, `serve/web/fork.js`, `serve/tests/test_fork_models_page.py`, `serve/tests/test_fork_community.py` | `serve/handler.py`: one line at the top of `do_GET` and one after the key check in `do_POST` (each hands over the router, which the page reads to know which files are served); `serve/web/index.html`: the `fork-early.js` and `fork.js` scripts, on the `fork.css` line |
| The agent: the `/agent` view, its service and the pass-through | `harness/`, `serve/fork/agent_proxy.py`, `serve/web/fork.js` (the view), `serve/tests/test_fork_agent.py`, `serve/tests/test_fork_agent_fixes.py` | none of its own: `serve/fork/models_page.py` routes `/agent` to `agent_proxy.py` behind the Models page's hooks |
| Qwen4's reasoning effort goes last, not first, when the engine has `--tail-role-token`: a level that changes keeps the conversation's cache | `serve/fork/effort_last.py`, `serve/tests/test_fork_effort_last.py` | `serve/models/qwen4.py`, `Qwen4Template.render_spans`; `serve/server.py`, where the engine's arguments are built |
| A model file new in a configured folder (a download, a copy) is checked and served without a restart | `serve/fork/model_watch.py`, `serve/tests/test_fork_model_watch.py` | `serve/server.py`, `main()`: the start's "add one model" step as a function (`add_one`) the watcher reuses, and the call that starts it |
| A model moved into its maker's folder still answers to its old name (`X` for `Shockem/X`) | `serve/fork/model_folders.py` (wraps upstream's `ServiceCore.served_names` as it loads) | none: it loads through the `serve/config.py` hook |
| The chat box has a `name` (Chrome flags a form field without one) | `serve/web/fork.js` | none |
| The `basalt` command | `tools/basalt-ctl.sh` | none |

## Keeping in step with upstream

`basalt update` merges the newest upstream `main` into this branch (with `git rerere` on, so a conflict resolved once
is resolved again the same way). A merge keeps the published history as it is, so a plain `git push origin royjr`
publishes it, and each conflict is met once rather than once per replayed commit.

It also moves the local `main` to upstream's `main`, never merging into it: `main` is a plain copy of upstream, so
`main..royjr` is the fork, and GitHub shows how far upstream has moved. Only a fast-forward: a `main` with commits of
its own is left alone and named. Publish both with `git push origin royjr main`.

When the merge stops on a conflict, nothing changes; resolve it by hand with `git merge upstream/main`, then
`basalt build` and `basalt restart`.

Rules that keep conflicts rare:

- New behaviour goes in new files (`serve/fork/`, `serve/web/fork.*`, `tools/`, `serve/tests/test_fork_*`).
- A hook in an upstream file is as short as it can be and sits where upstream rarely edits; add it to the table above.
- Every addition has a `test_fork_*` test, which `basalt update` runs.
- An addition useful to every Basalt user goes upstream as a pull request; once merged, its fork commit is dropped.
