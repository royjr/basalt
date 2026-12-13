"""Holds the agent's one connection to your Chrome, in a process of its own, so a restart of the agent doesn't make
Chrome ask you to allow it again: Chrome asks for every new debugging connection, and this one lasts until Chrome itself
closes or restarts.

Run by the agent (python -m harness.chrome_relay), detached. It connects to Chrome (the moment Chrome asks you), then
listens on a Unix socket only you can open, one agent at a time. Each line is one DevTools message, as JSON. Message
ids are renumbered both ways, so an answer meant for an agent that went away never reaches the next one."""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
from pathlib import Path

from harness.store import HOME

SOCK = HOME / "chrome-relay.sock"
LOG = HOME / "chrome-relay.log"


def main():
    from harness.browser import CHROME_DIR, _WS
    if running():                            # another relay already holds the connection: never a second one (or a second ask)
        print("connected (another relay)", flush=True)
        return
    port, path = (CHROME_DIR / "DevToolsActivePort").read_text().split()[:2]
    ws = _WS(f"ws://127.0.0.1:{port}{path}", timeout=120)      # Chrome asks you now, on this machine's screen
    ws.sock.settimeout(None)
    try:
        SOCK.unlink()
    except FileNotFoundError:
        pass
    old = os.umask(0o177)
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(str(SOCK))
    os.umask(old)
    srv.listen(4)
    lock = threading.Lock()
    state = {"client": None, "n": 0, "ids": {}, "tabs": {}}   # ids: our id -> (client, its id, method); tabs: client -> its tabs

    def from_chrome():
        try:
            while True:
                msg = ws.recv()
                try:
                    m = json.loads(msg)
                except ValueError:
                    continue
                with lock:
                    c = state["client"]
                    if "id" in m:
                        to = state["ids"].pop(m["id"], None)
                        if not to or to[0] is not c:         # for an agent that has gone: a tab it was opening is closed
                            tid = (m.get("result") or {}).get("targetId")
                            if to and to[2] == "Target.createTarget" and tid:
                                state["n"] += 1
                                ws.send(json.dumps({"id": state["n"], "method": "Target.closeTarget", "params": {"targetId": tid}}))
                            continue
                        m["id"] = to[1]
                        if to[2] == "Target.createTarget" and (m.get("result") or {}).get("targetId"):
                            state["tabs"].setdefault(c, set()).add(m["result"]["targetId"])   # closed if the agent dies
                    if c is None:
                        continue
                    try:                             # a time limit: an agent that stops reading can't stall Chrome's side
                        c.sendall((json.dumps(m) + "\n").encode())
                    except OSError:
                        try:
                            c.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass
        except Exception as e:
            print(f"Chrome closed the connection ({e})", flush=True)
        finally:                                             # Chrome went: so does the relay; the agent starts a new one
            try:
                SOCK.unlink()
            except FileNotFoundError:
                pass
            os._exit(0)

    threading.Thread(target=from_chrome, daemon=True).start()
    print("connected", flush=True)
    def serve(c):
        buf, took, born = b"", False, time.monotonic()
        def take():                          # its first message: this agent takes over (a probe that only connects never does)
            old, state["client"] = state["client"], c
            if old is not None and old is not c:
                try:
                    old.shutdown(socket.SHUT_RDWR)           # the newest agent wins: the old one is gone or going
                except OSError:
                    pass
        try:
            while True:
                try:
                    chunk = c.recv(65536)
                except socket.timeout:               # the limit is for sends: an agent idle a while is still here,
                    if not took and time.monotonic() - born > 60:
                        break                                # but one that never says anything in a minute is let go
                    continue
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    try:
                        m = json.loads(line)
                    except ValueError:
                        continue
                    with lock:
                        if not took:
                            take(); took = True
                        elif state["client"] is not c:
                            return                           # a newer agent took over
                        state["n"] += 1
                        if "id" in m:
                            state["ids"][state["n"]] = (c, m["id"], m.get("method"))
                            m["id"] = state["n"]
                        if m.get("method") == "Target.closeTarget":
                            state["tabs"].get(c, set()).discard((m.get("params") or {}).get("targetId"))
                        ws.send(json.dumps(m))
        except OSError:
            pass
        finally:
            with lock:
                if state["client"] is c:
                    state["client"] = None
                state["ids"] = {k: (v if v[0] is not c else (None, v[1], v[2])) for k, v in state["ids"].items()
                                if v[0] is not c or v[2] == "Target.createTarget"}   # a tab still opening: closed when it answers
                for t in state["tabs"].pop(c, ()):            # tabs it left open (it crashed, or was killed): closed now
                    state["n"] += 1
                    try:
                        ws.send(json.dumps({"id": state["n"], "method": "Target.closeTarget", "params": {"targetId": t}}))
                    except OSError:
                        pass
            try:
                c.close()
            except OSError:
                pass

    while True:                              # each agent in a thread of its own; it takes over with its first message
        c, _ = srv.accept()
        c.settimeout(10)                     # for sends: one that can't finish in 10 s drops that agent, not the relay
        threading.Thread(target=serve, args=(c,), daemon=True).start()


class Client:
    """The agent's end: what browser.py's _WS offers (send, recv, close, a sock with timeouts), over the relay."""

    def __init__(self, timeout: float = 10):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(timeout)
        self.sock.connect(str(SOCK))
        self.buf = b""

    def send(self, text: str):
        self.sock.sendall(text.encode() + b"\n")

    def recv(self) -> str:
        from harness.browser import BrowserError
        while b"\n" not in self.buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise BrowserError("the connection to your Chrome went")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return line.decode()

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def running() -> bool:
    try:
        Client(2).close()
        return True
    except OSError:
        return False


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"could not connect: {type(e).__name__}: {e}", flush=True)
        sys.exit(1)
