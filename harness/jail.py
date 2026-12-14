"""Basalt+: the last layer of a walled command (harness/access.py, harness/sandbox.py), run inside bubblewrap just before
it: Landlock, the kernel's own sandbox, which the command and everything it starts (scripts, servers, build steps) can't
leave or loosen. It

  - refuses TCP connections to the ports this machine's own services listen on (the agent's and Basalt's servers, the
    browser's remote control, the model server, ...), passed in by the harness; ports the chat's own servers use, and
    the public internet, stay open
  - keeps the command from abstract unix sockets outside it (the desktop's bus, the display) and from signalling
    processes outside it

    python3 -I -c "$(cat jail.py)" PORT,PORT,... -- command args...   (harness/access.py: jailed)

It refuses to run the command when the kernel lacks Landlock, rather than run it with less than it was promised."""
import ctypes
import os
import sys

CREATE, ADD, RESTRICT = 444, 445, 446          # x86_64 syscall numbers
NET_CONNECT_TCP = 1 << 1
SCOPE = (1 << 0) | (1 << 1)                    # abstract unix sockets, signals
RULE_NET_PORT = 2


class Ruleset(ctypes.Structure):
    _fields_ = [("fs", ctypes.c_uint64), ("net", ctypes.c_uint64), ("scoped", ctypes.c_uint64)]


class NetPort(ctypes.Structure):
    _fields_ = [("access", ctypes.c_uint64), ("port", ctypes.c_uint64)]


def main():
    if len(sys.argv) < 4 or sys.argv[2] != "--":
        sys.exit("jail.py: PORTS -- command")
    deny = {int(p) for p in sys.argv[1].split(",") if p.strip().isdigit()}
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    if libc.syscall(CREATE, None, ctypes.c_size_t(0), ctypes.c_uint32(1)) < 6:
        sys.exit("blocked: this kernel's Landlock is too old to wall the command in (needs ABI 6)")
    attr = Ruleset(0, NET_CONNECT_TCP, SCOPE)
    fd = libc.syscall(CREATE, ctypes.byref(attr), ctypes.c_size_t(ctypes.sizeof(attr)), ctypes.c_uint32(0))
    if fd < 0:
        sys.exit(f"blocked: Landlock refused the ruleset ({os.strerror(ctypes.get_errno())})")
    rule = NetPort(NET_CONNECT_TCP, 0)
    ref, add = ctypes.byref(rule), libc.syscall
    for port in range(1, 65536):
        if port not in deny:
            rule.port = port
            if add(ADD, fd, RULE_NET_PORT, ref, 0) < 0:
                sys.exit(f"blocked: Landlock refused a rule ({os.strerror(ctypes.get_errno())})")
    if libc.prctl(38, 1, 0, 0, 0) < 0 or libc.syscall(RESTRICT, fd, ctypes.c_uint32(0)) < 0:   # PR_SET_NO_NEW_PRIVS
        sys.exit(f"blocked: Landlock couldn't take hold ({os.strerror(ctypes.get_errno())})")
    os.close(fd)
    os.execvp(sys.argv[3], sys.argv[3:])


main()
