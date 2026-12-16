#!/usr/bin/env bash
# basalt from any folder. Install it once as the `basalt` command:
#   ln -sf "$PWD/tools/basalt-ctl.sh" ~/.local/bin/basalt
#
#   basalt start|stop|restart     the server in the background (systemd's when `basalt enable` is on)
#   basalt status                 running? each model's state, the addresses, key and service
#   basalt logs                   follow the server log
#   basalt                        an interactive menu of these (in a terminal; else this help)
#   basalt serve [flags]          the server in the foreground (Ctrl-C stops it)
#   basalt build [MODEL...]       build the engine and the Python environment: every model, or the ones named
#   basalt update                 latest upstream: merge it into this branch, build, test, restart (rolls back on failure)
#   basalt sync                   latest of this fork from GitHub (origin, this branch): pull, build, test, restart
#   basalt enable|disable         start at boot and restart after a crash (a systemd user service), or not
#   basalt pull [REPO [FILE]]     download a .basalt model from Hugging Face (no repo: browse; no file: list them)
#   basalt models                 the models here, what their headers say, and their own settings
#   basalt set FILE KEY=VALUE...  a model's own setting (max-context, kv, alias...; empty VALUE: back to shared)
#   basalt downloads [cancel F]   the downloads under way (they run on after basalt closes), or cancel one
#   basalt key [new|show|off]     the optional API key in ~/.basalt/api_key (clients send it as a Bearer token)
#   basalt agent [start|stop|restart|status|logs|enable|disable]
#                                 the coding agent at /agent (its own service, so a server restart never stops a task)
#   basalt doctor                 the engine's checks against the config
#   basalt <other>                passed straight to bin/basalt
#
# serve, start and doctor add --config $BASALT_CONFIG unless a --config or a MODEL.basalt is given, and the key file
# when it exists and no --api-key is given.
#   BASALT_CONFIG  default ~/.basalt/basalt_config.json (its totals files are written beside it)
#   BASALT_HOME    the source tree; default: the one this script is in
#   BASALT_LOG     default ~/.basalt/logs/server.log
#   BASALT_MODELS  where `pull` puts models; default: models/ beside the config
here="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
self="$here/tools/basalt-ctl.sh"
BASALT_HOME="${BASALT_HOME:-$here}"
BASALT_CONFIG="$(realpath -m "${BASALT_CONFIG:-$HOME/.basalt/basalt_config.json}")"
LOG="${BASALT_LOG:-$HOME/.basalt/logs/server.log}"
MODELS="${BASALT_MODELS:-$(dirname "$BASALT_CONFIG")/models}"
KEY_FILE="$(dirname "$BASALT_CONFIG")/api_key"
UNIT=basalt.service
UNIT_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$UNIT"
AGENT_UNIT=basalt-agent.service
AGENT_UNIT_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$AGENT_UNIT"
AGENT_LOG="${BASALT_AGENT_LOG:-$(dirname "$LOG")/agent.log}"
exe="$BASALT_HOME/bin/basalt"
py="$BASALT_HOME/.venv/bin/python"

if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then      # colors only on a terminal; NO_COLOR turns them off
  B=$'\e[1m' D=$'\e[2m' R=$'\e[0m' G=$'\e[32m' Y=$'\e[33m' E=$'\e[31m' C=$'\e[36m' A=$'\e[38;5;209m'
else
  B="" D="" R="" G="" Y="" E="" C="" A=""
fi
say()  { printf '%s▸%s %s\n' "$A" "$R" "$*"; }
warn() { printf '  %s!%s %s\n' "$Y$B" "$R" "$*"; }
die()  { printf '%s✗%s %s\n' "$E$B" "$R" "$*" >&2; exit 1; }
cmd_() { printf '%s%s%s' "$B" "$*" "$R"; }       # a command to run, in bold
row()  { printf '  %s%-10s%s %s\n' "$D" "$1" "$R" "$2"; }
need_engine() { [[ -x "$exe" ]] || die "no engine at $exe (run: basalt build)"; }

# The server process(es) running this tree's engine with this config, however they were started.
server_pids() { pgrep -f "serve\.server .*--engine-bin $exe --config $BASALT_CONFIG( |$)"; }
service_other() {  # the config another setup's boot service runs, if there is one
  local c; c=$(sed -n 's/^Environment=BASALT_CONFIG=//p' "$UNIT_FILE" 2>/dev/null)
  [[ -n "$c" && "$c" != "$BASALT_CONFIG" ]] && echo "$c"
}
service_on() {   # the boot service is on, and it is this config's
  grep -qxF "Environment=BASALT_CONFIG=$BASALT_CONFIG" "$UNIT_FILE" 2>/dev/null &&
    systemctl --user is-enabled --quiet "$UNIT" 2>/dev/null
}

setting() {   # a server setting from the config, else the default given
  local v
  v=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get("server", {}).get(sys.argv[2], ""))' \
        "$BASALT_CONFIG" "$1" 2>/dev/null)
  echo "${v:-$2}"
}
port() { setting port 8080; }
api() {       # GET a server path, with the key when there is one
  local auth=()
  [[ -s "$KEY_FILE" ]] && auth=(-H "Authorization: Bearer $(head -n1 "$KEY_FILE")")
  curl -s --max-time 3 "${auth[@]}" "http://127.0.0.1:$(port)$1"
}

# ---- server -------------------------------------------------------------------------------------------------------

# Files that need a build when they change, and files a running server has loaded.
BUILD_INPUTS=(src include cmake CMakeLists.txt CMakePresets.json pyproject.toml uv.lock)
newer_than() {    # $1: a reference file; the rest: paths. Prints the first file newer than the reference
  local ref=$1; shift
  ( cd "$BASALT_HOME" && find "$@" -type f -newer "$ref" -not -path '*/__pycache__/*' -not -name '*.pyc' -print -quit 2>/dev/null )
}
STAMP="$(dirname "$BASALT_CONFIG")/.running-$(basename "$BASALT_CONFIG" .json)"
code_print() {    # what a server loads: the server's files by content, the engine by size and build time
  ( cd "$BASALT_HOME" && { find serve -type f -not -path '*/__pycache__/*' -not -name '*.pyc' -print0 | sort -z |
      xargs -0 sha1sum | sha1sum | cut -c1-16; stat -c '%s.%Y' bin/basalt; } | tr '\n' ' ' )
}
freshness() {     # warning lines: the build behind the files, the server behind the build, upstream ahead
  [[ -x "$exe" ]] || { warn "not built yet → $(cmd_ basalt build)"; return; }
  local f pid start ref
  f=$(newer_than "$exe" "${BUILD_INPUTS[@]}")
  [[ -n "$f" ]] && warn "files changed since the last build ($f …) → $(cmd_ basalt build)"
  pid=$(server_pids | head -n1)
  if [[ -n "$pid" && -f "$STAMP" && "$(cut -d' ' -f1 "$STAMP")" == "$pid" ]]; then
    [[ "$(cut -d' ' -f2- "$STAMP")" != "$(code_print)" ]] &&
      warn "the server runs older code than the files → $(cmd_ basalt restart)"
  elif [[ -n "$pid" ]]; then        # started before stamps: compare times
    start=$(( $(date +%s) - $(ps -o etimes= -p "$pid" | tr -d ' ') ))
    ref=$(mktemp); touch -d "@$start" "$ref"
    f=$(newer_than "$ref" serve bin)
    rm -f "$ref"
    [[ -n "$f" ]] && warn "the server runs older code than the files ($f changed since it started) → $(cmd_ basalt restart)"
  fi
  return 0
}

upstream_row() {  # how far upstream main is ahead; fetched at most every 10 minutes, waiting 5 s at most
  local g=(git -C "$BASALT_HOME") fh age n
  "${g[@]}" remote get-url upstream >/dev/null 2>&1 || return 0
  fh="$("${g[@]}" rev-parse --git-dir)/FETCH_HEAD"
  [[ "$fh" == /* ]] || fh="$BASALT_HOME/$fh"
  age=$(( $(date +%s) - $(stat -c %Y "$fh" 2>/dev/null || echo 0) ))
  if (( age > 600 )); then
    timeout 5 "${g[@]}" fetch --quiet upstream 2>/dev/null && age=0
  fi
  n=$("${g[@]}" rev-list --count HEAD..upstream/main 2>/dev/null) || return 0
  local when="checked $(( age / 60 ))m ago"; (( age < 60 )) && when="checked just now"
  if [[ "$n" == 0 ]]; then row upstream "${G}up to date${R}  ${D}($when)${R}"
  else row upstream "${Y}${B}$n new commits${R} → $(cmd_ basalt update)  ${D}($when)${R}"; fi
}

status() {
  local pids p boot=""
  pids=$(server_pids | tr '\n' ' '); pids=${pids% }
  p=$(port)
  service_on && boot="  ${D}· starts at boot${R}"
  if [[ -z "$pids" ]]; then
    printf '%s○ stopped%s%s\n' "$D$B" "$R" "$boot"
    local st line; while IFS=$'\x1f' read -r st line; do echo "  $line"; done < <(dl_list)
    echo; upstream_row; freshness; return 3
  fi
  printf '%s● running%s  %spid %s%s%s\n' "$G$B" "$R" "$D" "$pids" "$R" "$boot"
  local models name st dot
  models=$(api /v1/models)
  if [[ -z "$models" ]]; then
    printf '  %sstarting up, port %s not answering yet%s\n' "$Y" "$p" "$R"
  else
    while IFS=$'\t' read -r name st; do
      case "$st" in
        loaded) dot="$G●" ;; loading|starting) dot="$Y◐" ;; failed) dot="$E✗" ;; *) dot="$D○" ;;
      esac
      printf '  %s%s %-40s %s%s\n' "$dot" "$R" "$name" "$D$st" "$R"
    done < <(python3 -c '
import json, sys
try:
    rows = json.loads(sys.argv[1]).get("data", [])
except ValueError:
    rows = []
for m in rows:
    s = m.get("status")
    print(m.get("id") or "?", (s.get("value") if isinstance(s, dict) else s) or "?", sep="\t")' "$models")
  fi
  local st line; while IFS=$'\x1f' read -r st line; do echo "  $line"; done < <(dl_list)
  echo
  row local "http://127.0.0.1:$p/v1"
  local host ts
  host=$(setting host 127.0.0.1)
  if [[ "$host" == 0.0.0.0 || "$host" == "::" ]]; then
    ts=$(tailscale ip -4 2>/dev/null | head -n1)
    [[ -n "$ts" ]] && row tailscale "http://$ts:$p/v1"
  fi
  if [[ -s "$KEY_FILE" ]]; then row "api key" "${G}on${R}"; else row "api key" "off  ${D}(basalt key new)${R}"; fi
  row agent "$(agent_line)"
  upstream_row
  freshness
}

stop() {
  if service_on && systemctl --user is-active --quiet "$UNIT"; then
    say "stopping the service..."; systemctl --user stop "$UNIT"
  fi
  local pids
  pids=$(server_pids)
  if [[ -z "$pids" ]]; then say "stopped"; return 0; fi
  say "stopping (pid $(echo $pids))..."
  kill -INT $pids 2>/dev/null
  for _ in $(seq 1 30); do server_pids >/dev/null || { say "stopped"; return 0; }; sleep 1; done
  say "still running after 30s, sending TERM"
  kill -TERM $(server_pids) 2>/dev/null
  for _ in $(seq 1 10); do server_pids >/dev/null || { say "stopped"; return 0; }; sleep 1; done
  die "could not stop it; pids: $(server_pids | tr '\n' ' ')"
}

wait_up() {   # until it answers, or report that it died
  for _ in $(seq 1 60); do
    sleep 1
    if ! server_pids >/dev/null; then
      echo "basalt: it exited during startup; last log lines:" >&2; tail -n 15 "$LOG" >&2; return 1
    fi
    curl -s --max-time 2 -o /dev/null "http://127.0.0.1:$(port)/health" && break
  done
  status
  say "'basalt logs' to follow the log"
}

start() {
  if server_pids >/dev/null; then status; return 0; fi
  need_engine
  mkdir -p "$(dirname "$LOG")"
  printf '\n==== basalt start %s ====\n' "$(date '+%F %T')" >>"$LOG"
  if service_on; then
    [[ $# -gt 0 ]] && die "the service starts with the config's settings; put flags in $BASALT_CONFIG"
    systemctl --user start "$UNIT"
    say "starting the service, log: $LOG"
  else
    setsid nohup "$self" serve "$@" >>"$LOG" 2>&1 </dev/null &
    say "starting in the background, log: $LOG"
  fi
  wait_up
}

serve() {     # $1 serve|doctor, then the flags
  local cmd=$1 own_config=0 own_key=0; shift
  need_engine
  for a in "$@"; do
    case "$a" in
      --config|--config=*|*.basalt) own_config=1 ;;
      --api-key|--api-key=*|--api-key-file|--api-key-file=*) own_key=1 ;;
      -h|--help) exec "$exe" "$cmd" "$@" ;;
    esac
  done
  local extra=()
  (( own_config )) || extra+=(--config "$BASALT_CONFIG")
  [[ $own_key == 0 && -s "$KEY_FILE" ]] && extra+=(--api-key-file "$KEY_FILE")
  [[ "$cmd" == serve && $own_config == 0 ]] && echo "$$ $(code_print)" >"$STAMP"
  exec "$exe" "$cmd" "${extra[@]}" "$@"
}

# ---- build and update ---------------------------------------------------------------------------------------------

builtin_models() {   # the models a build can contain, from the build's own list
  sed -n 's/^set(BASALT_BUILTIN_MODELS \(.*\))$/\1/p' "$BASALT_HOME/cmake/models.cmake"
}
built_models() {     # what the build folder was last configured with
  sed -n 's/^BASALT_MODELS:STRING=//p' "$BASALT_HOME/build/CMakeCache.txt" 2>/dev/null
}

build() {            # no names: every model; else the models named (spaces or commas)
  local want="all"
  [[ $# -gt 0 ]] && { want="$*"; want=${want//,/ }; want=$(echo $want); want=${want// /;}; }
  build_as "$want"
}

build_as() {         # $1: "all" or a ;-list
  cd "$BASALT_HOME" || die "no source tree at $BASALT_HOME"
  if [[ ! -f build/build.ninja || "$(built_models)" != "$1" ]]; then
    say "configuring for models: ${1//;/ }..."
    cmake --preset release "-DBASALT_MODELS=$1" >/dev/null || die "configure failed (models: ${1//;/ }; valid: all $(builtin_models))"
  fi
  say "building (models: ${1//;/ })..."
  cmake --build --preset release
}

fork_tests() {     # the tests' own status decides (not tail's): a failure rolls the update back
  cd "$BASALT_HOME" || return 1
  local out rc
  out=$("$py" -m unittest discover -s serve/tests -t . -p 'test_fork_*.py' 2>&1); rc=$?
  tail -n 3 <<<"$out"; (( rc == 0 )) || return 1
  out=$("$py" -m unittest serve.tests.test_config 2>&1); rc=$?
  tail -n 3 <<<"$out"; (( rc == 0 )) || return 1
  bash -n tools/basalt-ctl.sh
}

update() {
  cd "$BASALT_HOME" || die "no source tree at $BASALT_HOME"
  git remote get-url upstream >/dev/null 2>&1 || die "no 'upstream' remote (git remote add upstream https://github.com/jesdga95/basalt)"
  local branch old
  branch=$(git symbolic-ref --quiet --short HEAD) || die "not on a branch"
  git diff --quiet HEAD -- || die "uncommitted changes in $BASALT_HOME; commit or stash them first"
  git config rerere.enabled true
  say "fetching upstream..."
  git fetch --quiet upstream || die "fetch failed"
  old=$(git rev-parse HEAD)
  local keep; keep=$(built_models); keep=${keep:-all}
  local behind
  behind=$(git rev-list --count HEAD..upstream/main)
  if [[ "$behind" == 0 ]]; then
    say "$branch already has the latest upstream"
  else
    # a merge, not a rebase: the branch is published, so its history stays as pushed and a conflict is met once
    say "merging $behind new upstream commits into $branch..."
    if ! git merge --quiet --no-edit -m "merge upstream" upstream/main; then
      local files
      files=$(git diff --name-only --diff-filter=U | tr '\n' ' ')
      git merge --abort
      die "our changes conflict with upstream in: $files; nothing changed (resolve with: git merge upstream/main)"
    fi
  fi
  rollback() {
    say "$1 failed: going back to $(git rev-parse --short "$old")"
    git reset --quiet --hard "$old" && build_as "$keep" >/dev/null 2>&1
    die "rolled back; the server was not restarted. Upstream is at $(git rev-parse --short upstream/main)"
  }
  build_as "$keep" || rollback "the build"
  say "running the fork tests..."
  fork_tests || rollback "the fork tests"
  if [[ "$behind" != 0 ]] && server_pids >/dev/null; then restart_server; fi
  sync_main
  say "up to date at $(git rev-parse --short HEAD) ($branch: $(git log --oneline upstream/main..HEAD | wc -l) fork commits on upstream)"
  [[ "$behind" != 0 ]] && say "publish it with  git push origin $branch main"
  return 0
}

# for people who use the fork: their branch moved forward to origin's (fast-forward only, so nothing of theirs is lost),
# then built, tested and restarted like an update, and rolled back the same way when the build or tests fail
sync() {
  cd "$BASALT_HOME" || die "no source tree at $BASALT_HOME"
  local branch old behind keep
  branch=$(git symbolic-ref --quiet --short HEAD) || die "not on a branch"
  git diff --quiet HEAD -- || die "uncommitted changes in $BASALT_HOME; commit or stash them first"
  say "fetching $(git remote get-url origin 2>/dev/null || echo origin) ($branch)..."
  git fetch --quiet origin "$branch" || die "fetch failed"
  behind=$(git rev-list --count "HEAD..origin/$branch")
  if [[ "$behind" == 0 ]]; then say "$branch is up to date with origin"; return 0; fi
  old=$(git rev-parse HEAD); keep=$(built_models); keep=${keep:-all}
  say "taking $behind new commits..."
  git merge --quiet --ff-only "origin/$branch" || die "$branch has commits of its own that origin doesn't: merge it yourself (git pull origin $branch)"
  rollback() {
    say "$1 failed: going back to $(git rev-parse --short "$old")"
    git reset --quiet --hard "$old" && build_as "$keep" >/dev/null 2>&1
    die "rolled back; nothing was restarted"
  }
  build_as "$keep" || rollback "the build"
  say "running the fork tests..."
  fork_tests || rollback "the fork tests"
  if server_pids >/dev/null; then restart_server; fi
  if systemctl --user is-active --quiet "$AGENT_UNIT" 2>/dev/null; then systemctl --user restart "$AGENT_UNIT"; fi
  say "up to date at $(git rev-parse --short HEAD)"
}

# main mirrors upstream's main exactly (moved, never merged into), so it shows how far upstream is; the fork lives on
# its own branch. Only a fast-forward: a main with commits of its own is left alone and named.
sync_main() {
  git show-ref --verify --quiet refs/heads/main || return 0
  [[ "$(git symbolic-ref --quiet --short HEAD)" == main ]] && return 0
  if [[ "$(git rev-parse main)" == "$(git rev-parse upstream/main)" ]]; then return 0; fi
  if git merge-base --is-ancestor main upstream/main; then
    git branch --quiet -f main upstream/main && say "main moved to upstream's $(git rev-parse --short upstream/main)"
  else
    say "main has commits upstream doesn't; left as it is (match it with: git branch -f main upstream/main)"
  fi
}

restart_server() { stop && start; }

# ---- service ------------------------------------------------------------------------------------------------------

enable() {
  need_engine
  local other; other=$(service_other) && die "the boot service runs $other; disable it with that config first"
  mkdir -p "$(dirname "$UNIT_FILE")" "$(dirname "$LOG")"
  cat >"$UNIT_FILE" <<EOF
[Unit]
Description=Basalt inference server
After=network-online.target

[Service]
Type=simple
ExecStart=$self serve
Environment=BASALT_HOME=$BASALT_HOME
Environment=BASALT_CONFIG=$BASALT_CONFIG
Environment=PATH=$PATH
StandardOutput=append:$LOG
StandardError=inherit
KillSignal=SIGINT
# the stop goes to the server alone: it tells its engines to quit, and one with a disk conversation tier writes its
# conversations first (up to 300 s, serve/engine/process.py QUIT_DISK_S); a signal straight to an engine ends it unsaved
KillMode=mixed
TimeoutStopSec=330
Restart=on-failure
RestartSec=5
# a bad config (2) or settings the engine refuses (78) would only fail again
RestartPreventExitStatus=2 78

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  local was=0
  if server_pids >/dev/null && ! systemctl --user is-active --quiet "$UNIT"; then was=1; stop; fi
  systemctl --user enable --quiet "$UNIT"
  say "enabled: basalt starts at boot and restarts after a crash ($UNIT_FILE)"
  if (( was )) || [[ "${1:-}" == --now ]]; then start; else say "'basalt start' to start it now"; fi
}

disable() {
  [[ -f "$UNIT_FILE" ]] || { say "not enabled"; return 0; }
  local other; other=$(service_other) && die "the boot service runs $other, not $BASALT_CONFIG; left alone"
  local was=0
  systemctl --user is-active --quiet "$UNIT" && was=1
  systemctl --user disable --now --quiet "$UNIT"
  rm -f "$UNIT_FILE"; systemctl --user daemon-reload
  say "disabled: basalt no longer starts at boot"
  (( was )) && { say "it was running; starting it again without the service"; start; }
  return 0
}

# ---- the agent ----------------------------------------------------------------------------------------------------
# harness/, served by the server at /agent; its own user service, so restarting the server never stops a task under way

agent_unit() {    # (re)write the unit; the agent answers 127.0.0.1 only, the server passes /agent through to it
  mkdir -p "$(dirname "$AGENT_UNIT_FILE")" "$(dirname "$AGENT_LOG")"
  local want
  want=$(cat <<EOF
[Unit]
Description=Basalt+ Agent (served by the Basalt server at /agent)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=$BASALT_HOME
ExecStart=$py -m harness
Environment=BASALT_HOME=$BASALT_HOME
Environment=BASALT_CONFIG=$BASALT_CONFIG
Environment=BASALT_URL=http://127.0.0.1:$(port)
Environment=BASALT_PORT=$(port)
Environment=PATH=$PATH
StandardOutput=append:$AGENT_LOG
StandardError=inherit
# only the agent itself is stopped: the background servers its chats started carry on, and the next run adopts them
# (harness/tools/shell.py); on its way out the agent stops the commands a turn was still waiting on
KillMode=process
TimeoutStopSec=20
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF
)
  if [[ "$(cat "$AGENT_UNIT_FILE" 2>/dev/null)" != "$want" ]]; then
    printf '%s\n' "$want" >"$AGENT_UNIT_FILE"; systemctl --user daemon-reload
  fi
}
agent_up() { curl -s --max-time 2 -o /dev/null -w '%{http_code}' "http://127.0.0.1:${BASALT_AGENT_PORT:-8081}/api/info" | grep -q 200; }
agent_line() {    # one status line
  local on=""
  systemctl --user is-enabled --quiet "$AGENT_UNIT" 2>/dev/null && on="  ${D}· starts at boot${R}"
  if systemctl --user is-active --quiet "$AGENT_UNIT" 2>/dev/null; then
    printf '%s● running%s  http://127.0.0.1:%s/agent%s' "$G" "$R" "$(port)" "$on"
  else
    printf '%s○ stopped%s  %s(basalt agent start)%s%s' "$D" "$R" "$D" "$R" "$on"
  fi
}
agent() {
  [[ -x "$py" ]] || die "no Python environment at $py (run: basalt build)"
  case "${1:-status}" in
    start)   agent_unit; systemctl --user start "$AGENT_UNIT"
             for _ in $(seq 1 20); do agent_up && break; sleep 0.5; done
             agent_up || { echo "basalt: the agent did not come up; last log lines:" >&2; tail -n 15 "$AGENT_LOG" >&2; return 1; }
             say "agent running: http://127.0.0.1:$(port)/agent  (log: $AGENT_LOG)" ;;
    stop)    systemctl --user stop "$AGENT_UNIT" 2>/dev/null; say "agent stopped" ;;
    restart) agent_unit; systemctl --user restart "$AGENT_UNIT"; agent start ;;
    status)  printf 'agent  %s\n' "$(agent_line)" ;;
    logs)    [[ -f "$AGENT_LOG" ]] || die "no agent log yet at $AGENT_LOG"; exec tail -n 50 -f "$AGENT_LOG" ;;
    enable)  agent_unit; systemctl --user enable --quiet "$AGENT_UNIT"
             say "enabled: the agent starts at boot and restarts after a crash"; agent start ;;
    disable) systemctl --user disable --now --quiet "$AGENT_UNIT" 2>/dev/null; rm -f "$AGENT_UNIT_FILE"
             systemctl --user daemon-reload; say "disabled: the agent no longer runs" ;;
    *)       die "usage: basalt agent [start|stop|restart|status|logs|enable|disable]" ;;
  esac
}

# ---- models and key -----------------------------------------------------------------------------------------------

gb() { awk -v b="$1" 'BEGIN { printf "%.1f GB", b / 1e9 }'; }
free_bytes() { mkdir -p "$MODELS"; df -B1 --output=avail "$MODELS" | tail -n1 | tr -d ' '; }

fork_py() { ( cd "$BASALT_HOME" && "$py" -m "serve.fork.$1" "${@:2}" ); }

models_list() {   # the models here, what their headers say, their own settings, and the space left
  mkdir -p "$MODELS"
  local f any=0 own
  for f in "$MODELS"/*.basalt "$MODELS"/*/*.basalt; do
    [[ -f "$f" ]] || continue
    any=1; printf '%s●%s %s%s%s  %s%s%s\n' "$C" "$R" "$B" "${f#"$MODELS"/}" "$R" "$D" "$(gb "$(stat -c %s "$f")")" "$R"
    fork_py modelinfo "$f" | sed -n '2,$p' | sed "s/^  \([a-z ]*[a-z]\)\( *\)/  $D\1$R\2/"
    own=$(fork_py models_page --config "$BASALT_CONFIG" settings "${f#"$MODELS"/}" | awk -F'\x1f' '$2 != "" { printf "%s%s %s", sep, $1, $2; sep=", " }')
    [[ -n "$own" ]] && printf '  %ssettings%s   %s\n' "$D" "$R" "$own"
    echo
  done
  (( any )) || echo "  (none; 'basalt pull' downloads one)"
  printf '  %s%s free in %s%s\n' "$D" "$(gb "$(free_bytes)")" "$MODELS" "$R"
}

set_model() {     # basalt set FILE KEY=VALUE...: the model's own settings in the config (an empty VALUE drops one)
  [[ $# -ge 2 ]] || die "usage: basalt set FILE.basalt KEY=VALUE...   (alias max-context kv max-running spec ple-io vision reasoning-effort temperature top-p top-k min-p idle-unload)"
  local out; out=$(fork_py models_page --config "$BASALT_CONFIG" set "$@" 2>&1) || die "$out"
  say "$1 runs with $out"; server_pids >/dev/null && say "$(cmd_ basalt restart) applies it"
  return 0
}

model_menu() {    # the models here; one opens its header summary and its settings
  local files f
  while true; do
    files=(); for f in "$MODELS"/*.basalt "$MODELS"/*/*.basalt; do [[ -f "$f" ]] && files+=("${f#"$MODELS"/}"); done
    (( ${#files[@]} )) || { say "no models here; 'Download a model' gets one"; pause; return; }
    local rows=(); for f in "${files[@]}"; do rows+=("$(printf '%-48s %s%s%s' "$f" "$D" "$(gb "$(stat -c %s "$MODELS/$f")")" "$R")"); done
    pick "${A}${B}Models here${R}  ${D}$(gb "$(free_bytes)") free in $MODELS${R}" "${rows[@]}"
    (( PICKED < 0 )) && return
    f=${files[PICKED]}
    while true; do
      local keys=() own=() shared=() k o sh items=()
      while IFS=$'\x1f' read -r k o sh; do keys+=("$k"); own+=("$o"); shared+=("$sh"); done \
        < <(fork_py models_page --config "$BASALT_CONFIG" settings "$f")
      for i in "${!keys[@]}"; do
        if [[ -n "${own[i]}" ]]; then items+=("$(printf '%-18s %s%s%s' "${keys[i]}" "$B" "${own[i]}" "$R")")
        else items+=("$(printf '%-18s %s%s%s' "${keys[i]}" "$D" "${shared[i]:-default}${shared[i]:+ (shared)}" "$R")"); fi
      done
      pick "${A}${B}$f${R}
$(fork_py modelinfo "$MODELS/$f")

${D}Settings: pick one to change it; bold is this model's own, the rest are shared.${R}" "${items[@]}"
      (( PICKED < 0 )) && break
      k=${keys[PICKED]}
      local v; v=$(ask "$k for $f (empty: back to the shared ${shared[PICKED]:-default}):")
      ( set_model "$f" "$k=$v" ); pause
    done
  done
}

OFFICIAL=jesdga   # the Basalt author, whose models the downloader lists first

hub_repos() {     # $1 sort (downloads|trendingScore), $2 search, $3 author (both optional): "id<TAB>downloads<TAB>likes"
  python3 - "$@" <<'PY'
import json, sys, urllib.parse, urllib.request
sort, search, author = (sys.argv[1:] + ["", "", ""])[:3]
q = {"filter": "basalt", "sort": sort, "direction": "-1", "limit": "25"}
if search: q["search"] = search
if author: q["author"] = author
try:
    with urllib.request.urlopen("https://huggingface.co/api/models?" + urllib.parse.urlencode(q), timeout=20) as r:
        for m in json.load(r):
            print(m["id"], m.get("downloads", 0), m.get("likes", 0), sep="\t")
except Exception as e:
    print(f"basalt: Hugging Face lookup failed: {e}", file=sys.stderr)
PY
}

repo_files() {    # "size<TAB>path<TAB>sha256" of each .basalt file in a repo
  python3 - "$1" <<'PY'
import json, sys, urllib.parse, urllib.request
url = f"https://huggingface.co/api/models/{urllib.parse.quote(sys.argv[1])}/tree/main?recursive=true"
try:
    with urllib.request.urlopen(url, timeout=20) as r:
        for f in json.load(r):
            if f.get("type") == "file" and f["path"].endswith(".basalt"):
                lfs = f.get("lfs") or {}
                print(lfs.get("size", f.get("size", 0)), f["path"], lfs.get("oid", ""), sep="\t")
except Exception as e:
    print(f"basalt: Hugging Face lookup failed for {sys.argv[1]}: {e}", file=sys.stderr)
PY
}

gpu_bytes() {     # the first GPU's memory, 0 when there is none
  local mib; mib=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | head -n1 | tr -d ' ')
  echo $(( ${mib:-0} * 1048576 ))
}
ram_bytes() { awk '/^MemTotal:/ { print $2 * 1024 }' /proc/meminfo; }
machine() {       # one line: the GPU and the RAM
  local name; name=$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -n1)
  echo "${name:-no GPU} $(gb "$(gpu_bytes)"), $(gb "$(ram_bytes)") RAM"
}
fit() {           # a rough guide from the file's size: basalt itself splits a model between the GPU and RAM
  local size=$1 gpu=${GPU_B:-$(gpu_bytes)} ram=${RAM_B:-$(ram_bytes)}
  if (( size <= gpu + 16000000000 )); then echo "✓ fits"
  elif (( size <= gpu + ram / 2 )); then echo "slower: part in RAM"
  else echo "too big for this machine"; fi
}

fit_shown() {    # the fit, or "downloaded", in its color
  case "$1" in
    downloaded|downloading) printf '%s%s%s' "$C" "$1" "$R" ;; "update available") printf '%s%s%s' "$A$B" "$1" "$R" ;; "✓ fits") printf '%s%s%s' "$G" "$1" "$R" ;;
    slower*) printf '%s%s%s' "$Y" "$1" "$R" ;; *) printf '%s%s%s' "$E" "$1" "$R" ;;
  esac
}

ORIGINS="$MODELS/.origins"     # file<TAB>repo<TAB>path<TAB>sha256: where each download came from, to spot a newer upload
origin_of() {     # $1 repo, $2 path: "file<TAB>sha" of the local copy, when one is recorded and still there
  local f sha
  IFS=$'\t' read -r f sha < <(awk -F'\t' -v r="$1" -v p="$2" '$2 == r && $3 == p { print $1 "\t" $4 }' "$ORIGINS" 2>/dev/null | tail -n1)
  [[ -n "$f" && -f "$f" ]] && printf '%s\t%s\n' "$f" "$sha"
}
origin_set() {    # $1 file, $2 repo, $3 path, $4 sha
  local tmp; tmp=$(mktemp "$MODELS/.origins.XXXX")
  awk -F'\t' -v f="$1" '$1 != f' "$ORIGINS" 2>/dev/null >"$tmp"
  printf '%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" >>"$tmp"; mv "$tmp" "$ORIGINS"
}
local_state() {   # $1 size, $2 path, $3 sha, $4 repo: downloaded, update available, or nothing; records the origin of a match
  local o f osha got
  if o=$(origin_of "$4" "$2"); then
    f=${o%%$'\t'*}; osha=${o#*$'\t'}
    if [[ -n "$3" && -n "$osha" && "$osha" != "$3" ]]; then echo "update available"; else echo downloaded; fi
    return 0
  fi
  got=$(have_file "$1" "$2") || return 1
  [[ -n "$3" ]] && origin_set "$got" "$4" "$2" "$3"      # the same name and size: taken to be this upload
  echo downloaded
}

have_file() {     # a local model of this name and size: its path
  local f="$MODELS/$(basename "$2")" g
  [[ -f "$f" && "$(stat -c %s "$f")" == "$1" ]] && { echo "$f"; return 0; }
  for g in "$MODELS"/*.basalt "$MODELS"/*/*.basalt; do [[ -f "$g" && "$(stat -c %s "$g")" == "$1" && "$(basename "$g")" == *"$(basename "$2" .basalt)"* ]] && { echo "$g"; return 0; }; done
  return 1
}

INCOMING="$MODELS/.incoming"
stage_of() { echo "$INCOMING/${1//\//__}__$(basename "$2")"; }     # $1 repo, $2 path
dl_get() { sed -n "s/^$2=//p" "$1/state" 2>/dev/null; }             # $1 stage, $2 key
dl_alive() { local pid; pid=$(dl_get "$1" pid); [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; }
dl_bytes() { du -sb "$1" 2>/dev/null | cut -f1; }
dl_pending() {    # bytes the running downloads still need
  local st t=0 size; for st in "$INCOMING"/*/; do
    [[ -f "$st/state" ]] && dl_alive "$st" || continue
    size=$(dl_get "$st" size); t=$(( t + size - $(dl_bytes "$st") ))
  done; echo $t
}

pull_file() {     # $1 repo, $2 path in the repo, $3 its size (looked up when empty): checks, then a background download
  local repo=$1 path=$2 size=${3:-} name free stage got
  name=$(basename "$path")
  local sha; sha=$(repo_files "$repo" | awk -F'\t' -v p="$path" '$2 == p { print $1 "\t" $3 }')
  [[ -n "$size" ]] || size=${sha%%$'\t'*}
  sha=${sha#*$'\t'}
  [[ -n "$size" ]] || die "no file $path in $repo ('basalt pull $repo' lists them)"
  local upd="" o
  if o=$(origin_of "$repo" "$path") && [[ -n "$sha" && "${o#*$'\t'}" != "$sha" ]]; then
    upd=${o%%$'\t'*}; say "a newer $name is on Hugging Face; the old copy stays until the new one is checked"
  elif [[ "$(local_state "$size" "$path" "$sha" "$repo")" == downloaded ]]; then
    say "already here: $(origin_of "$repo" "$path" | cut -f1)"; return 0
  fi
  stage=$(stage_of "$repo" "$path")
  dl_alive "$stage" && { say "$name is already downloading: $(cmd_ basalt downloads)"; return 0; }
  free=$(( $(free_bytes) - $(dl_pending) ))
  local partial=0
  [[ -d "$stage" ]] && partial=$(dl_bytes "$stage")
  if (( size - partial + 2000000000 > free )); then
    die "$name needs $(gb $(( size - partial ))) more, only $(gb "$free") free in $MODELS after the downloads under way (keeping 2 GB spare)"
  fi
  local f; f=$(fit "$size")
  if [[ "$f" != "✓ fits" ]]; then
    say "$name: $(fit_shown "$f") ($(machine))"
    if [[ -t 0 ]]; then [[ "$(ask "download it anyway? [y/N]")" == [yY]* ]] || { say "not downloaded"; return 0; }
    else say "downloading anyway (no terminal to ask)"; fi
  fi
  mkdir -p "$stage"
  # its own scope unit when systemd can make one: a download started from the web page would otherwise live in the
  # server's service and die with a restart of it
  local scope=()
  systemd-run --user --scope --quiet true >/dev/null 2>&1 && scope=(systemd-run --user --scope --quiet --collect)
  setsid nohup "${scope[@]}" "$self" _download "$repo" "$path" "$size" "$sha" "$upd" >/dev/null 2>&1 </dev/null &
  say "downloading $name ($(gb "$size")) in the background; it carries on when basalt closes"
  say "progress: $(cmd_ basalt downloads), or the menu"
  return 0
}

_download() {     # the background downloader: $1 repo, $2 path, $3 size, $4 sha256 (may be empty), $5 the file it updates
  local repo=$1 path=$2 size=$3 sha=${4:-} upd=${5:-} stage name part dest hdr=() tok
  stage=$(stage_of "$repo" "$path"); name=$(basename "$path"); part="$stage/$name.part"
  mkdir -p "$stage"
  printf 'repo=%s\npath=%s\nsize=%s\nsha=%s\npid=%s\nstarted=%s\nstart_bytes=%s\nstatus=running\n' \
    "$repo" "$path" "$size" "$sha" "$$" "$(date +%s)" "$(dl_bytes "$stage")" >"$stage/state"
  set_status() {   # the message as text: &, \ and | in curl's error would mean something to sed
    local m=${1//\\/\\\\}; m=${m//&/\\&}; m=${m//|/ }; m=${m//$'\n'/ }
    sed -i "s|^status=.*|status=$m|" "$stage/state"; }
  tok="${HF_TOKEN:-$(cat "${HF_HOME:-$HOME/.cache/huggingface}/token" 2>/dev/null)}"
  if [[ -n "$tok" ]]; then        # a header file, so the token never shows in the process list
    ( umask 077; printf 'Authorization: Bearer %s\n' "$tok" >"$stage/.auth" ); hdr=(-H "@$stage/.auth")
  fi
  local url="https://huggingface.co/$repo/resolve/main/$path"
  if ! curl -fSL --retry 10 --retry-delay 5 --retry-all-errors -C - "${hdr[@]}" -o "$part" "$url" 2>"$stage/log"; then
    rm -f "$stage/.auth"; set_status "failed: $(tr '\r' '\n' <"$stage/log" | grep -v '^\s*$' | tail -n1 | cut -c1-70 | tr '|' ' ')"; return 1
  fi
  rm -f "$stage/.auth"
  [[ "$(stat -c %s "$part")" == "$size" ]] || { set_status "failed: size differs from the repo's"; return 1; }
  if [[ -n "$sha" ]]; then
    set_status verifying
    [[ "$(sha256sum "$part" | cut -d' ' -f1)" == "$sha" ]] || { rm -f "$part"; set_status "failed: checksum differs; resume downloads it again"; return 1; }
  fi
  if [[ -n "$upd" && -e "$upd" ]]; then dest=$upd       # an update replaces its file (unless it moved meanwhile)
  else
    mkdir -p "$MODELS/${repo%%/*}"          # in its maker's folder, named maker/model by the server (Shockem/X)
    dest="$MODELS/${repo%%/*}/$name"
    [[ -e "$dest" ]] && dest="$MODELS/${repo%%/*}/$(basename "$name" .basalt)-${repo#*/}.basalt"
    [[ -e "$dest" ]] && { set_status "failed: both names taken"; return 1; }
  fi
  mv -f "$part" "$dest"
  origin_set "$dest" "$repo" "$path" "$sha"
  printf '%s\t%s\t%s\n' "$(date +%s)" "$repo" "$dest" >>"$INCOMING/done"
  rm -rf "$stage"
}

dl_list() {       # stage<US>one display line (the stage is empty for a finished one), for every download under way or stopped
  local st now bytes size started sb rate eta pct name status line
  now=$(date +%s)
  for st in "$INCOMING"/*/; do
    st=${st%/}; [[ -f "$st/state" ]] || continue
    name=$(basename "$(dl_get "$st" path)"); size=$(dl_get "$st" size); bytes=$(dl_bytes "$st")
    (( bytes > size )) && bytes=$size
    pct=$(( size > 0 ? bytes * 100 / size : 0 ))
    status=$(dl_get "$st" status)
    if dl_alive "$st"; then
      started=$(dl_get "$st" started); sb=$(dl_get "$st" start_bytes)
      rate=$(( (bytes - sb) / (now - started > 0 ? now - started : 1) ))
      eta=""; (( rate > 100000 )) && eta="  ~$(( (size - bytes) / rate / 60 ))m left"
      [[ "$status" == verifying ]] && eta="  verifying the checksum"
      line="${C}↓${R} $(printf '%-40s' "$name") ${B}$(printf '%3d%%' "$pct")${R}  ${D}$(gb "$bytes") / $(gb "$size")  $(( rate / 1000000 )) MB/s$eta${R}"
    elif [[ "$status" == running ]]; then
      line="${Y}‖${R} $(printf '%-40s' "$name") $(printf '%3d%%' "$pct")  ${Y}interrupted${R}"
    else
      line="${E}✗${R} $(printf '%-40s' "$name") $(printf '%3d%%' "$pct")  ${E}${status}${R}"
    fi
    printf '%s\x1f%s\n' "$st" "$line"
  done
  local t repo dest up=0                 # a download the running server started after is served: not listed
  service_on && up=$(date -d "$(systemctl --user show "$UNIT" -p ActiveEnterTimestamp --value 2>/dev/null)" +%s 2>/dev/null || echo 0)
  [[ -f "$INCOMING/done" ]] && while IFS=$'\t' read -r t repo dest; do
    (( now - t < 3600 && t > up )) && printf '\x1f%s\n' "${G}✓${R} $(printf '%-40s' "$(basename "$dest")") ${G}saved${R}  ${D}$(( (now - t) / 60 ))m ago${R}"
  done < "$INCOMING/done"
  return 0
}

downloads() {     # basalt downloads [cancel NAME]
  if [[ "${1:-}" == cancel ]]; then
    local st; for st in "$INCOMING"/*"${2:?usage: basalt downloads cancel FILE}"*/; do dl_cancel "${st%/}"; done; return 0
  fi
  local any=0 st line
  while IFS=$'\x1f' read -r st line; do any=1; echo "  $line"; done < <(dl_list)
  (( any )) || echo "  ${D}no downloads${R}"
}

dl_cancel() {     # stop a download and delete what it fetched
  local pid; pid=$(dl_get "$1" pid)
  dl_alive "$1" && kill -- -"$pid" 2>/dev/null; sleep 0.5
  say "cancelled $(basename "$(dl_get "$1" path)"), partial file deleted"; rm -rf "$1"
}

dl_resume() { pull_file "$(dl_get "$1" repo)" "$(dl_get "$1" path)"; }

dl_pending_any() { local st; for st in "$INCOMING"/*/; do dl_alive "${st%/}" && { echo 1; return; }; done; }

dl_menu() {       # the downloads, each cancellable or resumable; Esc back
  local sts lines st line
  while true; do
    sts=(); lines=()
    while IFS=$'\x1f' read -r st line; do sts+=("$st"); lines+=("$line"); done < <(dl_list)
    (( ${#lines[@]} )) || { say "no downloads"; pause; return; }
    PICK_REFRESH=2 pick "${A}${B}Downloads${R}  ${D}$(gb "$(free_bytes)") free${R}" "${lines[@]}"
    (( PICKED == -2 )) && continue
    (( PICKED < 0 )) && return
    st=${sts[PICKED]}; [[ -n "$st" ]] || continue          # a finished one: nothing to do
    if dl_alive "$st"; then
      pick "$(basename "$(dl_get "$st" path)")" "Cancel it (deletes the partial file)"
      (( PICKED == 0 )) && { ( dl_cancel "$st" ); pause; }
    else
      pick "$(basename "$(dl_get "$st" path)")" "Resume" "Cancel it (deletes the partial file)"
      case $PICKED in 0) ( dl_resume "$st" ); pause ;; 1) ( dl_cancel "$st" ); pause ;; esac
    fi
  done
}

pull() {          # pull: browse (in a terminal); pull REPO: its files; pull REPO FILE: download it
  command -v curl >/dev/null || die "curl is not installed"
  local repo=${1:-} file=${2:-}
  if [[ -z "$repo" ]]; then
    [[ -t 0 && -t 1 ]] || die "usage: basalt pull REPO [FILE.basalt]"
    pull_browse; return
  fi
  if [[ -z "$file" ]]; then
    local any=0 size path mark sha here
    say ".basalt files in $repo (fit for $(machine), a rough guide):"
    GPU_B=$(gpu_bytes) RAM_B=$(ram_bytes)
    while IFS=$'\t' read -r size path sha; do
      any=1; mark="$(fit "$size")"; here=$(local_state "$size" "$path" "$sha" "$repo") && mark=$here
      printf '  %-48s %s%9s%s   %s\n' "$path" "$D" "$(gb "$size")" "$R" "$(fit_shown "$mark")"
    done < <(repo_files "$repo")
    (( any )) || die "none (or no repo $repo)"
    say "'basalt pull $repo FILE' downloads one; $(gb "$(free_bytes)") free"
    return 0
  fi
  pull_file "$repo" "$file"
}

pause() { printf '\n  %sany key to go back%s' "$D" "$R"; read -rsn1 _; echo; }

pull_browse() {   # where to look -> repos -> files; Esc goes back one step
  local how q who repo id dl likes typed
  while true; do
    q="" who="" repo="" typed=0
    pick "Download a model  ($(gb "$(free_bytes)") free in $MODELS)" \
      "Official models ($OFFICIAL)" "Most downloaded Basalt models" "Trending" "Search..." "Enter a repo (owner/name)..."
    case $PICKED in
      0) how=downloads; who=$OFFICIAL ;; 1) how=downloads ;; 2) how=trendingScore ;;
      3) q=$(ask "search Basalt models for:"); [[ -n "$q" ]] || continue; how=downloads ;;
      4) repo=$(ask "repo (owner/name):"); [[ -n "$repo" ]] || continue; typed=1 ;;
      *) return 0 ;;
    esac
    local ids=() rows=()
    if (( ! typed )); then
      echo "  looking up Hugging Face..."
      while IFS=$'\t' read -r id dl likes; do
        [[ -n "$id" ]] || continue
        ids+=("$id"); rows+=("$(printf '%-52s %s%9s dl  %4s likes%s' "$id" "$D" "$dl" "$likes" "$R")")
      done < <(hub_repos "$how" "$q" "$who")
      (( ${#ids[@]} )) || { say "nothing found"; pause; continue; }
    fi
    while true; do
      if (( ! typed )); then
        pick "Basalt models on Hugging Face" "${rows[@]}"
        (( PICKED >= 0 )) || break
        repo=${ids[PICKED]}
      fi
      local sizes=() paths=() files=() size path mark sha here listing
      echo "  listing $repo..."
      GPU_B=$(gpu_bytes) RAM_B=$(ram_bytes)
      listing=$(repo_files "$repo")
      while true; do                  # the files; after a download (or a message) back here, Esc to the repos
        sizes=(); paths=(); files=()
        while IFS=$'\t' read -r size path sha; do
          [[ -n "$path" ]] || continue
          mark="$(fit "$size")"; here=$(local_state "$size" "$path" "$sha" "$repo") && mark=$here
          dl_alive "$(stage_of "$repo" "$path")" && mark="downloading"
          sizes+=("$size"); paths+=("$path"); files+=("$(printf '%-48s %s%9s%s   %s' "$path" "$D" "$(gb "$size")" "$R" "$(fit_shown "$mark")")")
        done <<<"$listing"
        if (( ! ${#paths[@]} )); then say "no .basalt files in $repo"; pause; break; fi
        pick "$repo
$(machine); $(gb "$(free_bytes)") free on disk. Fit is a rough guide from the size." "${files[@]}"
        (( PICKED < 0 )) && break
        ( pull_file "$repo" "${paths[PICKED]}" "${sizes[PICKED]}" )
        pause
      done
      (( typed )) && break
    done
  done
}

key() {
  case "${1:-}" in
    "")   if [[ -s "$KEY_FILE" ]]; then say "api key on ($KEY_FILE); 'basalt key show' prints it"; else say "api key off; 'basalt key new' makes one"; fi ;;
    new)  mkdir -p "$(dirname "$KEY_FILE")"
          ( umask 077; python3 -c 'import secrets; print("bk-" + secrets.token_urlsafe(32))' >"$KEY_FILE" )
          say "new api key (also in $KEY_FILE):"; head -n1 "$KEY_FILE"
          say "clients send it as  Authorization: Bearer <key>"
          server_pids >/dev/null && say "'basalt restart' to require it" ;;
    show) [[ -s "$KEY_FILE" ]] || die "no api key; 'basalt key new' makes one"; head -n1 "$KEY_FILE" ;;
    off)  [[ -f "$KEY_FILE" ]] || { say "already off"; return 0; }
          mv "$KEY_FILE" "$KEY_FILE.off"; say "api key off (kept as $KEY_FILE.off)"
          server_pids >/dev/null && say "'basalt restart' to stop requiring it" ;;
    *)    die "usage: basalt key [new|show|off]" ;;
  esac
  return 0
}

# ---- menu ---------------------------------------------------------------------------------------------------------

pick() {      # an arrow-key menu: $1 the header, then the items; sets PICKED to the chosen index, or -1 for Esc
  local header=$1; shift
  local items=("$@") n=$# sel=${PICK_SEL:-0} key rest i rc
  (( sel < n )) || sel=0
  tput civis 2>/dev/null
  while true; do
    printf '\e[H\e[J%s\n\n' "$header"
    for i in "${!items[@]}"; do
      if (( i == sel )); then printf '  %s%s▸ %s%2d%s  %s%s%s\n' "$A" "$B" "$R$D" $((i + 1)) "$R" "$B" "${items[i]}" "$R"
      else printf '    %s%2d%s  %s\n' "$D" $((i + 1)) "$R" "${items[i]}"; fi
    done
    printf '\n  %s↑↓ or a number · Enter to choose · Esc to %s%s\n' "$D" "${PICK_ESC:-go back}" "$R"
    if [[ -n "${PICK_REFRESH:-}" ]]; then IFS= read -rsn1 -t "$PICK_REFRESH" key; else IFS= read -rsn1 key; fi
    rc=$?
    (( rc > 128 )) && { PICKED=-2; PICK_SEL=$sel; break; }      # timed out: the caller redraws
    (( rc )) && { PICKED=-1; break; }
    if [[ $key == $'\e' ]]; then read -rsn2 -t 0.05 rest; key+=$rest; fi
    case "$key" in
      $'\e[A'|k) (( sel = (sel + n - 1) % n )) ;;
      $'\e[B'|j) (( sel = (sel + 1) % n )) ;;
      "") PICKED=$sel; break ;;
      q|Q|$'\e') PICKED=-1; break ;;
      [1-9]) (( key <= n )) && { PICKED=$((key - 1)); break; } ;;
    esac
  done
  (( PICKED != -2 )) && PICK_SEL=0
  tput cnorm 2>/dev/null
  (( PICKED != -2 )) && clear
  return 0
}

ask() { local a; read -rp "  $1 " a; printf '%s' "$a"; }

menu() {
  trap 'tput cnorm 2>/dev/null' EXIT
  trap ':' INT                  # Ctrl-C ends the action it interrupts (logs, a build), not the menu
  local header items acts
  while true; do
    header="${A}${B}Basalt+${R}  ${D}$(git -C "$BASALT_HOME" rev-parse --abbrev-ref HEAD 2>/dev/null)${R}

$(status 2>&1)"
    items=(); acts=()
    if server_pids >/dev/null; then
      items+=("Restart" "Stop" "Follow the log"); acts+=(restart stop logs)
    else
      items+=("Start" "Serve here (foreground)"); acts+=(start serve)
    fi
    items+=("Download a model"); acts+=(pull)
    local nd; nd=$(dl_list | wc -l)
    (( nd )) && { items+=("Downloads ($nd)"); acts+=(downloads); }
    items+=("Models here" "Update from upstream" "Build" "API key")
    acts+=(models update build key)
    if systemctl --user is-active --quiet "$AGENT_UNIT" 2>/dev/null; then items+=("Agent: running (stop)"); acts+=(agent_stop)
    else items+=("Agent: stopped (start)"); acts+=(agent_start); fi
    if service_on; then items+=("Start at boot: on (turn off)"); acts+=(disable)
    else items+=("Start at boot: off (turn on)"); acts+=(enable); fi
    items+=("Check the setup (doctor)" "Quit"); acts+=(doctor quit)
    local refresh=""; [[ -n "$(dl_pending_any)" ]] && refresh=2
    PICK_REFRESH=$refresh PICK_ESC=quit pick "$header" "${items[@]}"
    (( PICKED == -2 )) && continue
    (( PICKED < 0 )) && break
    local act=${acts[PICKED]}
    case "$act" in
      quit) break ;;
      pull) ( pull_browse ); continue ;;
      downloads) ( dl_menu ); continue ;;
      models) ( model_menu ); continue ;;
      build)
        local names; read -ra names <<<"$(builtin_models)"
        pick "Build which models?  (last build: $(built_models | tr ';' ' '))" "All models" "${names[@]}" "Type a list..."
        if (( PICKED == 0 )); then ( build )
        elif (( PICKED > 0 && PICKED <= ${#names[@]} )); then ( build "${names[PICKED - 1]}" )
        elif (( PICKED == ${#names[@]} + 1 )); then
          local list; list=$(ask "models, separated by spaces ($(builtin_models)):")
          [[ -n "$list" ]] && ( build $list )
        else continue; fi ;;
      key)
        pick "API key: $( [[ -s "$KEY_FILE" ]] && echo on || echo off )  ($KEY_FILE)" \
          "Make a new key" "Show the key" "Turn the key off"
        case $PICKED in 0) ( key new ) ;; 1) ( key show ) ;; 2) ( key off ) ;; *) continue ;; esac ;;
      serve)
        echo "Ctrl-C stops the server and comes back here."; ( serve serve ) ;;
      agent_start) ( agent start ) ;;
      agent_stop) ( agent stop ) ;;
      *) ( "$self" "$act" ) ;;     # the same command as on the command line
    esac
    echo; pause
  done
}

usage() { sed -n '2,/^here=/p' "$self" | sed '$d' | sed 's/^# \{0,1\}//'; }
if [[ $# -eq 0 ]]; then
  if [[ -t 0 && -t 1 ]]; then menu; else usage; fi
  exit 0
fi
cmd=$1; shift
case "$cmd" in
  start)   start "$@" ;;
  stop)    stop ;;
  restart) stop && start "$@" ;;
  status)  status ;;
  logs)    [[ -f "$LOG" ]] || die "no log yet at $LOG"; exec tail -n 50 -f "$LOG" ;;
  build)   build "$@" ;;
  update)  update ;;
  sync)    sync ;;
  enable)  enable "$@" ;;
  disable) disable ;;
  pull)    pull "$@" ;;
  models)  models_list ;;
  set)     set_model "$@" ;;
  downloads) downloads "$@" ;;
  _download) _download "$@" ;;
  key)     key "$@" ;;
  agent)   agent "$@" ;;
  serve|doctor) serve "$cmd" "$@" ;;
  help|-h|--help) usage ;;
  *)       need_engine; exec "$exe" "$cmd" "$@" ;;
esac
