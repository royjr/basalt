"""Where the user is: the device each message came from, so the agent knows whether they are at this machine's own screen
(where its Chrome, its windows and its speakers are) or on another device, where none of that reaches them."""
from __future__ import annotations

import ipaddress
import json
import re
import socket
import subprocess
import time

_names: dict[str, tuple[float, str, str]] = {}


def _own(ip: str) -> bool:
    try:
        if ipaddress.ip_address(ip).is_loopback:
            return True
    except ValueError:
        return False
    try:
        mine = {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None)}
    except OSError:
        mine = set()
    try:
        mine |= set(subprocess.run(["tailscale", "ip"], capture_output=True, text=True, timeout=3).stdout.split())
    except (OSError, subprocess.SubprocessError):
        pass
    return ip in mine


def _whois(ip: str) -> tuple[str, str]:
    """The tailnet's name for the device and its system, ("", "") when it isn't one."""
    hit = _names.get(ip)
    if hit and time.time() - hit[0] < 600:
        return hit[1], hit[2]
    name = os_ = ""
    try:
        r = subprocess.run(["tailscale", "whois", "--json", ip], capture_output=True, text=True, timeout=3)
        n = json.loads(r.stdout).get("Node") or {}
        name = (n.get("ComputedName") or n.get("Name") or "").split(".")[0]
        os_ = (n.get("Hostinfo") or {}).get("OS") or ""
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        pass
    _names[ip] = (time.time(), name, os_)
    return name, os_


def _kind(ua: str, os_: str) -> str:
    u = ua or ""
    if "iPhone" in u: return "an iPhone"
    if "iPad" in u or ("Macintosh" in u and "Mobile/" in u): return "an iPad"
    if "Android" in u: return "an Android phone" if "Mobile" in u else "an Android tablet"
    if "Macintosh" in u or os_.lower() == "macos": return "a Mac"
    if "Windows" in u or os_.lower() == "windows": return "a Windows PC"
    if os_.lower() == "ios": return "an iPhone or iPad"
    return "another computer"


def describe(ip: str, ua: str) -> str:
    """"here", or a few words for the device: 'a Mac ("alexs-macbook-air")'."""
    ip = (ip or "").strip()
    if not ip or _own(ip):
        return "here"
    name, os_ = _whois(ip)
    kind = _kind(ua, os_)
    return f'{kind} ("{name}")' if name and re.fullmatch(r"[\w.-]+", name) else kind


def line(device: str) -> str:
    """The environment line for the system prompt."""
    if not device:
        return ""
    if device == "here":
        return ("- Where the user is: at this computer's own screen, so its windows, its Chrome and its speakers reach "
                "them.")
    return (f"- Where the user is: on {device}, not at this computer. Nothing shown, opened or played on this machine "
            "reaches them: not its Chrome (the Browser tool's tabs, even in the user's own Chrome, are on this "
            "machine's screen), not its windows, not its speakers. To give them something, put it in the chat: link a "
            "file you made as [name](path), and sound and video play right there; or open it in their Files panel with "
            "OpenFile. Use the Browser to read and work on pages, not to show or play something to them.")
