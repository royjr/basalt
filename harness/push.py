"""Phone notifications, by Web Push: a turn that finished, a prompt that waits for the user, a routine that ran. Each device
the user turned them on for keeps a subscription here (~/.basalt/agent/push/); a notification is signed with this server's
own key (VAPID) and encrypted for that device (RFC 8291, aes128gcm), so the push service carrying it (Apple's, Google's,
Mozilla's) sees only that something was sent, never what. A chat the user has on screen gets none."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from harness.store import HOME

DIR = HOME / "push"
KEY = DIR / "vapid.pem"
SUBS = DIR / "subscriptions.json"
_lock = threading.Lock()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _key():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    with _lock:
        if not KEY.exists():
            DIR.mkdir(parents=True, exist_ok=True)
            k = ec.generate_private_key(ec.SECP256R1())
            pem = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
            fd = os.open(KEY, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(pem)
        return serialization.load_pem_private_key(KEY.read_bytes(), None)


def public_key() -> str:
    """This server's key, as the page hands it to the browser's pushManager.subscribe."""
    from cryptography.hazmat.primitives import serialization
    raw = _key().public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return _b64(raw)


def _subs() -> list[dict]:
    try:
        return json.loads(SUBS.read_text())
    except (OSError, ValueError):
        return []


def _save(subs: list[dict]):
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = SUBS.with_name(".subscriptions.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(subs, indent=2))
    tmp.replace(SUBS)


def devices() -> list[dict]:
    """The devices notifications go to, for the page: no keys."""
    return [{"id": s["id"], "name": s.get("name", ""), "added": s.get("added"), "host": urllib.parse.urlsplit(s["endpoint"]).netloc}
            for s in _subs()]


# where browsers' push services are (Chrome/Edge/Android, Firefox, Safari/iOS, Windows): notifications go there only
PUSH_HOSTS = ("fcm.googleapis.com", "android.googleapis.com", "push.services.mozilla.com", "push.apple.com",
              "notify.windows.com")


def subscribe(sub: dict, name: str) -> str:
    ep = str(sub.get("endpoint") or "")
    keys = sub.get("keys") or {}
    if not ep.startswith("https://") or not keys.get("p256dh") or not keys.get("auth"):
        raise ValueError("not a push subscription")
    host = (urllib.parse.urlsplit(ep).hostname or "").lower()
    if not any(host == d or host.endswith("." + d) for d in PUSH_HOSTS):   # a browser's own push service, nowhere else
        raise ValueError(f"{host} is not a browser push service")
    sid = hashlib.sha256(ep.encode()).hexdigest()[:10]
    with _lock:
        subs = [s for s in _subs() if s["id"] != sid]
        subs.append({"id": sid, "endpoint": ep, "keys": {"p256dh": keys["p256dh"], "auth": keys["auth"]},
                     "name": name[:60], "added": time.time()})
        _save(subs)
    return sid


def unsubscribe(sid: str):
    with _lock:
        _save([s for s in _subs() if s["id"] != sid])


def _encrypt(sub: dict, payload: bytes) -> bytes:
    """RFC 8291: the payload encrypted for one subscription, as an aes128gcm body."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    ua_pub = _unb64(sub["keys"]["p256dh"])
    auth = _unb64(sub["keys"]["auth"])
    eph = ec.generate_private_key(ec.SECP256R1())
    as_pub = eph.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    secret = eph.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub))
    ikm = HKDF(hashes.SHA256(), 32, auth, b"WebPush: info\x00" + ua_pub + as_pub).derive(secret)
    salt = os.urandom(16)
    cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\x00").derive(ikm)
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)          # \x02: the last (and only) record
    return salt + struct.pack(">IB", 4096, len(as_pub)) + as_pub + body


def _vapid(endpoint: str) -> str:
    """The Authorization header: a JWT for the push service's origin, signed with this server's key (ES256)."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    u = urllib.parse.urlsplit(endpoint)
    head = _b64(json.dumps({"typ": "JWT", "alg": "ES256"}).encode())
    claims = _b64(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600,
                              "sub": "mailto:basalt-agent@example.com"}).encode())
    r, s = decode_dss_signature(_key().sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
    jwt = f"{head}.{claims}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    return f"vapid t={jwt}, k={public_key()}"


def _send_one(sub: dict, payload: bytes, retry: bool = True) -> bool:
    """False when the device is gone for good (the subscription is dropped). A network error or a busy push service
    (429, 5xx) gets one more try a few seconds later; after that the notification is lost (it is word of a chat, which
    stays on the server)."""
    req = urllib.request.Request(sub["endpoint"], data=_encrypt(sub, payload), method="POST", headers={
        "Authorization": _vapid(sub["endpoint"]), "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
        "TTL": "86400", "Urgency": "high"})
    try:
        with urllib.request.urlopen(req, timeout=15):
            return True
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            return False
        try:
            why = e.read(300).decode("utf-8", "replace")
        except OSError:
            why = ""
        print(f"push: HTTP {e.code} from {urllib.parse.urlsplit(sub['endpoint']).netloc} {why}".rstrip(), flush=True)
        if retry and (e.code == 429 or e.code >= 500):
            time.sleep(5)
            return _send_one(sub, payload, False)
    except (urllib.error.URLError, OSError) as e:
        print(f"push: {e}", flush=True)
        if retry:
            time.sleep(5)
            return _send_one(sub, payload, False)
    return True


def notify(title: str, body: str, url: str = "/agent", tag: str = "", news: str = "", act: dict | None = None) -> int:
    """To every device, in the background; returns how many it is going to. Each carries the home-screen badge (how
    many chats wait for you, counting news, the chat this is about) and, for a prompt, the buttons that answer it."""
    subs = _subs()
    if not subs:
        return 0
    d = {"title": title[:80], "body": body[:180], "url": url, "tag": tag, "badge": waiting(news)}
    if act:
        d["act"] = act
    payload = json.dumps(d).encode()

    def run():
        gone = [s["id"] for s in subs if not _send_one(s, payload)]
        if gone:
            with _lock:
                _save([s for s in _subs() if s["id"] not in gone])
    threading.Thread(target=run, daemon=True, name="push").start()
    return len(subs)


# ---- the badge: chats that finished or wait for you since you last had them open (the page's dots, harness/web/app.js) ----
_store = None


def attach(store):
    """Where the chats are: set once at start (harness/server.py)."""
    global _store
    _store = store


def waiting(news: str = "") -> int:
    if _store is None:
        return 1 if news else 0
    ids = {news} if news else set()
    for s in _store.list():
        if s.get("archived") or s.get("parent") or (s.get("state") != "idle" and not s.get("waiting")):
            continue
        if (s.get("updated") or 0) > (s.get("seen") or 0):
            ids.add(s["id"])
    return len(ids)


# ---- which chat the user has on screen: none of its news is pushed ----
_viewing: dict[str, float] = {}


def viewing(sid: str, on: bool):
    if on:
        _viewing[sid] = time.time()
    else:
        _viewing.pop(sid, None)


def on_screen(sid: str) -> bool:
    return time.time() - _viewing.get(sid, 0) < 45


# ---- what is worth a notification ----
def _last_words(session) -> str:
    for e in reversed(session.events):
        if e["kind"] == "user":
            break
        if e["kind"] == "assistant":
            from harness.prompts import unsaid
            t = unsaid(" ".join(b.get("text", "") for b in e.get("content", []) if b.get("type") == "text")).strip()
            if t and t != "(interrupted by the user)":
                return " ".join(t.split())
    return ""


def turn_ended(agent):
    """Manager.on_turn_end: a chat's turn finished. Not for a subagent (its chat's card says it), a stop the user made,
    or a chat on screen."""
    s = agent.session
    if agent.kind != "main" or s.meta.get("parent") or s.meta.get("daydream") or on_screen(s.id) or agent.cancel.is_set():
        return
    if s.meta.get("waiting"):
        return                                   # the prompt already sent its own
    title = s.meta.get("title") or "Chat"
    notify(f"{title} is done", _last_words(s)[:180] or "Finished", f"/agent/{s.id}", tag=f"agent-{s.id}", news=s.id)


def asking(session, payload: dict, ask_id: str = ""):
    """A prompt waits for the user: a question, a plan, a permission."""
    if session.meta.get("parent") or on_screen(session.id):
        return
    kind = payload.get("type")
    what = {"question": "has a question", "plan": "has a plan for you to approve"}.get(kind, "needs your permission")
    detail = ""
    if kind == "question":
        detail = ((payload.get("questions") or [{}])[0].get("question") or "")
    elif kind == "permission":
        detail = f"{payload.get('tool', '')}: {payload.get('summary', '')}"
    # buttons where the phone shows them (Android, desktop; not iOS, where a tap opens the chat at the prompt): the
    # worker posts the answer the page's own buttons would (harness/web/sw.js)
    act = None
    if ask_id and kind == "permission":
        act = {"session": session.id, "ask": ask_id, "buttons": [
            {"action": "allow", "title": "Allow", "answer": {"allow": True}},
            {"action": "deny", "title": "Deny", "answer": {"allow": False, "message": ""}}]}
    elif ask_id and kind == "plan":
        act = {"session": session.id, "ask": ask_id, "buttons": [
            {"action": "approve", "title": "Approve", "answer": {"approve": True, "mode": "default"}},
            {"action": "reject", "title": "Reject", "answer": {"approve": False, "message": ""}}]}
    notify(f"{session.meta.get('title') or 'Chat'} {what}", detail[:180], f"/agent/{session.id}", tag=f"agent-{session.id}",
           news=session.id, act=act)
