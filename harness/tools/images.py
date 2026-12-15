"""ImageSearch: real photos for the user, from Openverse (openly licensed images), saved into the chat's folder so a
reply can show them inline with ![caption](path). The page loads pictures only from the chat's own files, never from the
web, so nothing the user's phone opens reaches another site."""
from __future__ import annotations

import html
import json
import os
import re
import urllib.parse
import urllib.request

from harness.tools.base import Context, Result, Tool, ToolError, schema

UA = {"User-Agent": "Mozilla/5.0 (basalt-agent image search)"}
KINDS = {b"\xff\xd8\xff": ".jpg", b"\x89PNG": ".png", b"GIF8": ".gif", b"RIFF": ".webp"}


def _get(url: str, limit: int, timeout: int = 20) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read(limit)


def _searx(q: str, n: int) -> list[dict]:
    base = os.environ.get("BASALT_SEARXNG", "").rstrip("/")
    if not base:
        return []
    data = json.loads(_get(f"{base}/search?" + urllib.parse.urlencode({"q": q, "format": "json", "categories": "images"}), 3_000_000))
    return [{"url": r.get("img_src"), "thumbnail": r.get("thumbnail_src"), "title": r.get("title"), "creator": "",
             "page": r.get("url"), "credit": f"from {urllib.parse.urlsplit(r.get('url') or '').netloc}"}
            for r in data.get("results", []) if r.get("img_src")][:n]


def _bing(q: str, n: int) -> list[dict]:
    page = _get("https://www.bing.com/images/search?" + urllib.parse.urlencode({"q": q, "form": "HDRSC2", "first": 1}), 3_000_000).decode("utf-8", "replace")
    out = []
    for m in re.finditer(r'class="iusc"[^>]*\sm="([^"]+)"', page):
        try:
            d = json.loads(html.unescape(m.group(1)))
        except ValueError:
            continue
        if d.get("murl"):
            out.append({"url": d["murl"], "thumbnail": d.get("turl"), "title": d.get("t") or "", "creator": "",
                        "page": d.get("purl"), "credit": f"from {urllib.parse.urlsplit(d.get('purl') or d['murl']).netloc}"})
        if len(out) >= n:
            break
    return out


def _openverse(q: str, n: int) -> list[dict]:
    api = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode({"q": q, "page_size": min(n, 20), "mature": "false"})
    return [{"url": h.get("url"), "thumbnail": h.get("thumbnail"), "title": h.get("title"), "page": h.get("foreign_landing_url"),
             "credit": f"by {h.get('creator') or 'unknown'}, {(h.get('license') or '').upper()} {h.get('license_version') or ''}".strip()}
            for h in json.loads(_get(api, 2_000_000)).get("results") or []]


class ImageSearch(Tool):
    name = "ImageSearch"
    kind = "exec"
    description = """Find real photos or pictures of something and save them into this chat's folder, ready to show. Use it
whenever the user wants to see what something looks like (a product, place, animal, device), rather than drawing one or
searching the web for pages. Results come from a web image search (Openverse's openly licensed images when that finds
nothing); each comes back with its saved path and where it came from. Show them on their cards ("image": path) when your reply has a ui block with cards, else as Markdown images: ![caption](path), one per line, with the credit under each.
query: what to look for, plainly (a product's maker and name helps: "comma 4 driving device", not "comma 4").
count: how many (1 to 6, default 4).
queries: instead of query, several things at once (up to 8): one best picture of each, in one call. Use it for a reply
with a card per product, place or thing: one picture for every card."""
    schema = schema({"query": {"type": "string"}, "count": {"type": "integer"},
                     "queries": {"type": "array", "items": {"type": "string"}}}, [])

    def summary(self, inp):
        return inp.get("query", "") or " · ".join(str(x) for x in (inp.get("queries") or [])[:8])

    def run(self, ctx: Context, inp: dict) -> Result:
        many = [str(x).strip() for x in (inp.get("queries") or []) if str(x).strip()][:8]
        if many:                                   # a picture for each card: one each, every result listed together
            out, got = [], 0
            for q in many:
                try:
                    r = self.run(ctx, {"query": q, "count": 1})
                    lines = [l for l in str(r.content).splitlines() if "  |  " in l]
                    if lines:
                        got += 1
                        out.append(f"{q}: {lines[0]}")
                    else:
                        out.append(f"{q}: no picture found")
                except ToolError as e:
                    out.append(f"{q}: {e}")
            return Result(f"One picture each for {len(many)} things ({got} found; path | credit | source):\n" + "\n".join(out) +
                          "\n\nPut each on its own card as \"image\": \"<path>\" and don't show them again below. These are "
                          "search results: one that may not be the exact model is better left off its card.",
                          display={"images": got})
        q = (inp.get("query") or "").strip()
        if not q:
            raise ToolError("a query is needed")
        n = min(max(int(inp.get("count") or 4), 1), 6)
        hits, errs = [], []
        for engine in (_searx, _bing, _openverse):
            try:
                hits = engine(q, n * 2)
            except Exception as e:                   # noqa: BLE001 - the next engine
                errs.append(f"{engine.__name__.strip('_')}: {e}")
                continue
            if hits:
                break
        if not hits and errs:
            raise ToolError("the image search failed: " + "; ".join(errs))
        if not hits:
            return Result(f"No pictures found for \"{q}\". Try other words: the maker's name, or a plainer description.")
        folder = ctx.path("images")
        folder.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^a-z0-9]+", "-", q.lower()).strip("-")[:40] or "image"
        saved, lines = 0, []
        for h in hits:
            if saved >= n:
                break
            data = b""
            for url in (h.get("url"), h.get("thumbnail")):   # the picture itself; its thumbnail when that won't load
                if not url:
                    continue
                from harness.permissions import private_url
                if private_url(url):                 # a result pointing into this machine or its network: never fetched
                    continue
                try:
                    data = _get(url, 8_000_000)
                except Exception:                    # noqa: BLE001 - try the next source
                    data = b""
                if any(data.startswith(m) for m in KINDS):
                    break
                data = b""
            if not data:
                continue
            ext = next(e for m, e in KINDS.items() if data.startswith(m))
            saved += 1
            f = folder / f"{slug}-{saved}{ext}"
            f.write_bytes(data)
            credit = f"\"{(h.get('title') or 'untitled')[:80]}\" {h.get('credit') or ''}".strip()
            lines.append(f"{ctx.shown(f)}  |  {credit}  |  source: {h.get('page') or h.get('url')}")
        if not saved:
            return Result(f"Found results for \"{q}\" but none could be downloaded; try other words.")
        return Result(f"Saved {saved} picture(s) for \"{q}\" (path | credit | source):\n" + "\n".join(lines) +
                      "\n\nIf your reply opens with a ui block about these things, put each thing's best picture on its own card "
                      "as \"image\": \"<path>\" (credit in that card's \"body\") and don't show it again below. Otherwise show "
                      "them in your reply as ![caption](path), each with its credit. These are search results: "
                      "say so if they may not be exactly what was asked for.", display={"images": saved})
