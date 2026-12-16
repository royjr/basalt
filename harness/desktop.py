"""The user's whole desktop, for the Desktop tool: a virtual mouse and keyboard made through /dev/uinput (the kernel's
input, so it reaches every window, Chrome's own bubbles and dialogs included), and the screen seen by pressing GNOME's
Shift+PrtSc, which saves a full screenshot to ~/Pictures/Screenshots without asking: read, then deleted.

The mouse is an absolute pointer (like a virtual machine's tablet): 0..65535 across the whole screen, so a point in a
screenshot maps straight to the pointer, whatever the scaling."""
from __future__ import annotations

import fcntl
import os
import re
import struct
import threading
import time
from pathlib import Path

UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_RELBIT, UI_SET_ABSBIT = 0x40045564, 0x40045565, 0x40045566, 0x40045567
UI_DEV_CREATE, UI_DEV_DESTROY = 0x5501, 0x5502
EV_SYN, EV_KEY, EV_REL, EV_ABS = 0, 1, 2, 3
REL_WHEEL, REL_HWHEEL, ABS_X, ABS_Y = 8, 6, 0, 1
BTN = {"left": 0x110, "right": 0x111, "middle": 0x112}
ABS_MAX = 65535
SHOTS = Path.home() / "Pictures" / "Screenshots"


def _codes() -> dict[str, int]:
    """KEY_* names from the kernel's header (KEY_ENTER -> "enter"), else the few a desktop step needs most."""
    out = {}
    try:
        for m in re.finditer(r"#define\s+KEY_(\w+)\s+(0x[0-9a-fA-F]+|\d+)\b", Path("/usr/include/linux/input-event-codes.h").read_text()):
            out.setdefault(m.group(1).lower(), int(m.group(2), 0))
    except OSError:
        pass
    if not out:
        out = {"esc": 1, "enter": 28, "leftctrl": 29, "leftshift": 42, "leftalt": 56, "space": 57, "tab": 15,
               "backspace": 14, "sysrq": 99, "up": 103, "down": 108, "left": 105, "right": 106, "leftmeta": 125, "delete": 111}
        out.update({c: n for c, n in zip("1234567890", range(2, 12))})
        out.update({c: n for c, n in zip("qwertyuiop", range(16, 26))})
        out.update({c: n for c, n in zip("asdfghjkl", range(30, 39))})
        out.update({c: n for c, n in zip("zxcvbnm", range(44, 51))})
    return out


K = _codes()
NAMES = {"ctrl": "leftctrl", "control": "leftctrl", "shift": "leftshift", "alt": "leftalt", "super": "leftmeta",
         "meta": "leftmeta", "win": "leftmeta", "cmd": "leftmeta", "escape": "esc", "return": "enter", "del": "delete",
         "printscreen": "sysrq", "print": "sysrq", "prtsc": "sysrq", "pgup": "pageup", "pgdn": "pagedown",
         "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right"}
# a character typed: its key, and whether Shift is held (a US layout)
SHIFTED = dict(zip('!@#$%^&*()_+{}|:"<>?~', "1234567890-=[]\\;'./`"))
PLAIN = {"-": "minus", "=": "equal", "[": "leftbrace", "]": "rightbrace", "\\": "backslash", ";": "semicolon",
         "'": "apostrophe", ",": "comma", ".": "dot", "/": "slash", "`": "grave", " ": "space", "\n": "enter", "\t": "tab"}


def key_of(name: str) -> int:
    n = name.strip().lower()
    n = NAMES.get(n, n)
    if n in K:
        return K[n]
    raise ValueError(f"no key named {name!r}")


def char_key(c: str) -> tuple[int, bool]:
    if c.isalpha() and c.isascii():
        return K[c.lower()], c.isupper()
    if c.isdigit():
        return K[c], False
    if c in PLAIN:
        return K[PLAIN[c]], False
    if c in SHIFTED:
        return char_key(SHIFTED[c])[0], True
    raise ValueError(f"can't type {c!r} with the keyboard (a US layout): paste it, or type it another way")


class Desktop:
    _one: "Desktop | None" = None
    _lock = threading.Lock()

    @classmethod
    def get(cls) -> "Desktop":
        with cls._lock:
            if cls._one is None:
                cls._one = Desktop()
            return cls._one

    def __init__(self):
        try:
            self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        except OSError as e:
            raise RuntimeError(f"no virtual mouse and keyboard here (/dev/uinput: {e.strerror})")
        for ev in (EV_KEY, EV_REL, EV_ABS, EV_SYN):
            fcntl.ioctl(self.fd, UI_SET_EVBIT, ev)
        for code in sorted(set(K.values()) | set(BTN.values())):
            if code < 0x2ff:
                fcntl.ioctl(self.fd, UI_SET_KEYBIT, code)
        for r in (REL_WHEEL, REL_HWHEEL):
            fcntl.ioctl(self.fd, UI_SET_RELBIT, r)
        for a in (ABS_X, ABS_Y):
            fcntl.ioctl(self.fd, UI_SET_ABSBIT, a)
        absmax = [0] * 64
        absmax[ABS_X] = absmax[ABS_Y] = ABS_MAX
        dev = struct.pack("80sHHHHi", b"Basalt agent desktop", 0x06, 0x1d6b, 0x0104, 1, 0) \
            + struct.pack("64i", *absmax) + struct.pack("64i", *[0] * 64) * 3
        os.write(self.fd, dev)
        fcntl.ioctl(self.fd, UI_DEV_CREATE)
        time.sleep(0.8)                          # the desktop finds the new device
        self.lock = threading.Lock()

    def _ev(self, t: int, code: int, value: int):
        os.write(self.fd, struct.pack("llHHi", 0, 0, t, code, value))

    def _syn(self):
        self._ev(EV_SYN, 0, 0)

    def _tap(self, codes: list[int]):
        for c in codes:
            self._ev(EV_KEY, c, 1); self._syn(); time.sleep(0.01)
        for c in reversed(codes):
            self._ev(EV_KEY, c, 0); self._syn(); time.sleep(0.01)

    # ---- the pointer: x, y as fractions of the screen (0..1) ----
    def move(self, fx: float, fy: float):
        with self.lock:
            self._ev(EV_ABS, ABS_X, round(min(1, max(0, fx)) * ABS_MAX))
            self._ev(EV_ABS, ABS_Y, round(min(1, max(0, fy)) * ABS_MAX))
            self._syn()
        time.sleep(0.05)

    def click(self, fx: float, fy: float, button: str = "left", count: int = 1):
        self.move(fx, fy)
        b = BTN[button]
        with self.lock:
            for _ in range(max(1, min(3, count))):
                self._ev(EV_KEY, b, 1); self._syn(); time.sleep(0.03)
                self._ev(EV_KEY, b, 0); self._syn(); time.sleep(0.06)

    def drag(self, a: tuple[float, float], b: tuple[float, float]):
        self.move(*a)
        with self.lock:
            self._ev(EV_KEY, BTN["left"], 1); self._syn()
        for i in range(1, 11):
            self.move(a[0] + (b[0] - a[0]) * i / 10, a[1] + (b[1] - a[1]) * i / 10)
        with self.lock:
            self._ev(EV_KEY, BTN["left"], 0); self._syn()

    def scroll(self, fx: float, fy: float, down: int = 3, right: int = 0):
        self.move(fx, fy)
        with self.lock:
            for _ in range(abs(down)):
                self._ev(EV_REL, REL_WHEEL, -1 if down > 0 else 1); self._syn(); time.sleep(0.02)
            for _ in range(abs(right)):
                self._ev(EV_REL, REL_HWHEEL, 1 if right > 0 else -1); self._syn(); time.sleep(0.02)

    # ---- the keyboard ----
    def keys(self, combos: str):
        """Keys as a person presses them: "Enter", "ctrl+l", "alt+Tab", "super", several split by spaces."""
        for combo in combos.split():
            codes = [key_of(p) for p in combo.split("+") if p]
            with self.lock:
                self._tap(codes)
            time.sleep(0.05)

    def type(self, text: str):
        shift = K["leftshift"]
        with self.lock:
            for c in text:
                code, up = char_key(c)
                self._tap([shift, code] if up else [code])

    # ---- the screen ----
    def screenshot(self, timeout: float = 6) -> bytes:
        """The whole screen as PNG, through GNOME's Shift+PrtSc (saved, read, deleted: GNOME also puts it on the
        clipboard)."""
        SHOTS.mkdir(parents=True, exist_ok=True)
        before = {p.name for p in SHOTS.iterdir()}
        self.keys("shift+sysrq")
        end = time.time() + timeout
        while time.time() < end:
            new = [p for p in SHOTS.iterdir() if p.name not in before and p.suffix.lower() == ".png"]
            if new:
                f = max(new, key=lambda p: p.stat().st_mtime)
                size = -1
                while time.time() < end:             # written whole: the same size twice
                    s = f.stat().st_size
                    if s and s == size:
                        break
                    size = s
                    time.sleep(0.15)
                data = f.read_bytes()
                try:
                    f.unlink()
                except OSError:
                    pass
                return data
            time.sleep(0.1)
        raise RuntimeError("the screen wasn't captured (is the screen locked, or Shift+PrtSc set to something else?)")
