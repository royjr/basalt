# This fork

[royjr/basalt](https://github.com/royjr/basalt) is [Basalt](https://github.com/jesdga95/basalt) with a few additions, kept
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
| `basalt status` | each model's state, the local and Tailscale addresses, the key and the service, and a warning when the build is older than the files (`basalt build`), the server older than the build or its code (`basalt restart`), or upstream ahead as of the last fetch (`basalt update`) |
| `basalt logs` | follows the log |
| `basalt serve [flags]` | the server in the foreground |
| `basalt pull` | browse Basalt models on Hugging Face (the author's own, most downloaded, trending, a search) and pick one file of a repo, after a disk-space check |
| `basalt pull REPO [FILE]` | a repo's `.basalt` files with their sizes and a rough fit for this machine's GPU and RAM, or one of them downloaded (asking first when it may not fit); an interrupted download resumes |
| `basalt models` | the models here, their sizes and the space left |
| `basalt build [MODEL...]` | builds the engine and the Python environment: every model, or only those named (`qwen4exp`, `deepseek41`, ...) |
| `basalt update` | fetches upstream, rebases this branch on it, builds (with the models of the last build), runs the fork tests and restarts a running server; any failure rolls back and leaves the server alone |
| `basalt enable` / `disable` | a systemd user service: starts at boot, restarts after a crash |
| `basalt key [new\|show\|off]` | the optional API key; clients send `Authorization: Bearer <key>` |
| `basalt doctor` | the engine's checks against the config |

A download goes to `models/.incoming/` first and moves into `models/` when complete. A file whose name another model
already has gets its uploader's name added (`Qwen4-35B-A3B-NVFP4-someone.basalt`), so nothing is overwritten.

## Additions and their hooks

Each addition lives in files of its own. Where upstream code has to call it, the hook is a line or two, marked
`fork hook`. These are the only lines in upstream files that differ:

| Addition | Files of its own | Hook in upstream code |
|---|---|---|
| A `model` entry may name a folder: every `.basalt` file in it is a model, named after its file | `serve/fork/model_folders.py`, `serve/tests/test_fork_model_folders.py` | `serve/config.py`, `load_config_file()`: the loop over the entries |
| The model picker widens to the longest name | `serve/web/fork.css` | `serve/web/index.html`: the `fork.css` stylesheet line |
| The `basalt` command | `tools/basalt-ctl.sh` | none |

## Keeping in step with upstream

`basalt update` replays the fork's commits on the newest upstream `main` (with `git rerere` on, so a conflict resolved
once is resolved again the same way). A rebased branch is published with `git push --force-with-lease origin royjr`.

When the rebase stops on a conflict, nothing changes; resolve it by hand with `git rebase upstream/main`, then
`basalt build` and `basalt restart`.

Rules that keep conflicts rare:

- New behaviour goes in new files (`serve/fork/`, `serve/web/fork.*`, `tools/`, `serve/tests/test_fork_*`).
- A hook in an upstream file is as short as it can be and sits where upstream rarely edits; add it to the table above.
- Every addition has a `test_fork_*` test, which `basalt update` runs.
- An addition useful to every Basalt user goes upstream as a pull request; once merged, its fork commit is dropped.
