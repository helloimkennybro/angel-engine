#!/usr/bin/env python3
"""Fetch a Blue Archive memorial-lobby Spine rig (.skel/.json + .atlas + pages).

Blue Archive's own lobbies live in Unity AssetBundles named
``assets-_mx-spinelobbies-<dev>_home-_mxdependency-<date>_assets_all_<hash>.bundle``.
Unpacking those needs UnityPy, which this project does not install, so this tool
reads already-extracted files from public community mirrors instead:

  * SunsetMkt/blue-archive-spine-production (branch ``jp``)
      assets/spine/<folder>/<Name>.skel|.atlas|<page>.png
      data/models.json maps model keys to paths.
  * asdfdsa12/BA-Spine-Viewer-Asset (branch ``main``)
      memorial/assets/<Name>.skel|.atlas|<page>.png (flat)
      memorial/Characters.json holds Korean display names.

Names are resolved through the community character index
(Agent-0808/BA-characters-internal-id): a query such as "yuuka pajama" is matched
against English/Japanese/Korean/Chinese names, skins and dev names; the matching
page's spine IDs give the asset names (CH0284_home, ...).  ``--id`` skips the
lookup when you already know the asset name.

Usage:
  python3 tools/fetch_lobby.py "yuuka pajama" characters/yuuka_pajama/rig
  python3 tools/fetch_lobby.py "CH0284_home" characters/yuuka_pajama/rig --id
  python3 tools/fetch_lobby.py "shiroko" /tmp/shiroko_rig --dry-run

Only stdlib + requests + Pillow are used.  Downloads are sequential and small.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote

import requests

TIMEOUT = 60
UA = {"User-Agent": "lobby-rig-fetcher/1.0 (local, non-commercial)"}
PAUSE = 0.25  # seconds between requests, be polite

STUDENTS_JSON = "https://agent-0808.github.io/BA-characters-internal-id/data/students.json"
SPINES_JSON = "https://agent-0808.github.io/BA-characters-internal-id/data/spines.json"

# name -> (repo, branch, folder pattern, flat?)
SOURCES = {
    "sunset": {
        "repo": "SunsetMkt/blue-archive-spine-production",
        "branch": "jp",
        "models": "data/models.json",
    },
    "viewer": {
        "repo": "asdfdsa12/BA-Spine-Viewer-Asset",
        "branch": "main",
        "flat": "memorial/assets",
    },
}

STOPWORDS = {"home", "lobby", "memorial", "spine", "rig", "ba", "blue", "archive"}


def get(session: requests.Session, url: str, **kw) -> requests.Response:
    r = session.get(url, timeout=TIMEOUT, headers=UA, **kw)
    time.sleep(PAUSE)
    return r


def raw_url(repo: str, branch: str, path: str) -> str:
    return f"https://raw.githubusercontent.com/{repo}/{branch}/{quote(path)}"


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def tokens_of(query: str) -> list[str]:
    toks = [t for t in norm(query).split() if t and t not in STOPWORDS]
    return toks or [norm(query)]


def token_hit(tok: str, hay: str) -> bool:
    """Prefix match both ways: 'pajama' matches 'pajamas', 'yuuka' 'yuuka'."""
    if tok in hay:
        return True
    return any(w.startswith(tok) or tok.startswith(w) for w in hay.split() if len(w) >= 3)


def load_index(session: requests.Session) -> tuple[list[dict], dict[int, str]]:
    r = get(session, STUDENTS_JSON)
    r.raise_for_status()
    students = r.json()
    students = students if isinstance(students, list) else list(students.values())
    r = get(session, SPINES_JSON)
    r.raise_for_status()
    spines = {int(s["id"]): s["name"] for s in r.json()}
    return students, spines


def page_haystack(student: dict, page: dict, spine_names: list[str]) -> str:
    bits = []
    for key in ("family_name", "given_name", "family_name_en", "given_name_en",
                "family_name_jp", "given_name_jp", "family_name_kr", "given_name_kr",
                "family_name_cn", "given_name_cn", "family_name_tw", "given_name_tw"):
        bits.append(str(student.get(key) or ""))
    for key in ("skin", "skin_jp", "skin_kr", "skin_en", "skin_tw", "skin_cn", "dev_name"):
        bits.append(str(page.get(key) or ""))
    bits.extend(spine_names)
    return norm(" ".join(bits))


def resolve(query: str, students: list[dict], spines: dict[int, str]) -> list[str]:
    """Return candidate asset names (most likely first)."""
    toks = tokens_of(query)
    scored: list[tuple[int, int, str]] = []
    for student in students:
        for order, page in enumerate(student.get("pages") or []):
            ids = page.get("spines") or []
            names = [spines[i] for i in ids if i in spines]
            hay = page_haystack(student, page, names)
            if not all(token_hit(t, hay) for t in toks):
                continue
            dev = str(page.get("dev_name") or "")
            score = 0
            if norm(dev) and all(t in norm(dev + " " + " ".join(names)) for t in toks):
                score += 10
            if norm(str(page.get("skin_en") or "")) and all(t in norm(page.get("skin_en")) for t in toks):
                score += 5
            if norm(str(page.get("skin_jp") or "")) and any(t in norm(page.get("skin_jp")) for t in toks):
                score += 4
            score -= order  # prefer the base skin on a bare name
            base = [n for n in names if n.lower().endswith("_home")]
            if dev and "default" not in dev.lower():
                base.append(f"{dev}_home")
            seen = {s[2].lower() for s in scored}
            for name in base:
                if name and name.lower() not in seen:
                    seen.add(name.lower())
                    scored.append((score, order, name))
    scored.sort(key=lambda s: (-s[0], s[1]))
    out = [name for _, _, name in scored]
    if not out:
        # Let a literal asset name through ("Yuuka_home", "CH0284_home").
        lit = query.strip()
        out = [lit] if lit else []
    return out


def sunset_models(session: requests.Session) -> dict[str, str]:
    src = SOURCES["sunset"]
    try:
        r = get(session, raw_url(src["repo"], src["branch"], src["models"]))
        r.raise_for_status()
        return {k.lower(): v for k, v in r.json().items()}
    except Exception:
        return {}


def source_paths(session: requests.Session, name: str, models: dict[str, str]) -> list[tuple[str, str, str]]:
    """[(source_label, skeleton_path, repo)] for a candidate asset name."""
    out = []
    mapped = models.get(name.lower())
    if mapped and mapped.lower().endswith(".skel"):
        out.append(("sunset", mapped, SOURCES["sunset"]["repo"]))
    else:
        out.append(("sunset", f"assets/spine/{name.lower()}/{name}.skel", SOURCES["sunset"]["repo"]))
    out.append(("viewer", f"{SOURCES['viewer']['flat']}/{name}.skel", SOURCES["viewer"]["repo"]))
    return out


def parse_atlas_pages(text: str) -> list[str]:
    """Page file names in a Spine atlas (both modern xy/… and legacy bounds/… format)."""
    pages = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if not line or line[0].isspace() or ":" in line:
            continue
        low = line.lower()
        nxt = next((l for l in lines[i + 1:] if l.strip()), "")
        if low.endswith((".png", ".jpg", ".jpeg", ".webp")) or nxt.strip().lower().startswith("size"):
            pages.append(line.strip())
    return pages


def read_version(blob: bytes) -> str | None:
    """Spine skeleton header: a hash, then the version string (binary 4.x uses an
    8-byte hash + varint length; 3.8 uses a longer textual hash). Fall back to a
    scan of the first bytes."""
    if not blob:
        return None
    if blob[:1] == b"{":
        try:
            return json.loads(blob.decode("utf-8"))["skeleton"]["spine"]
        except Exception:
            return None
    for start in (4, 8):
        pos, length, shift = start, 0, 0
        while pos < len(blob):
            b = blob[pos]
            pos += 1
            length |= (b & 0x7F) << shift
            if not b & 0x80:
                break
            shift += 7
        if 1 < length < 64 and pos + length <= len(blob):
            raw = blob[pos:pos + length].split(b"\x00")[0]
            try:
                text = raw.decode("ascii")
            except UnicodeDecodeError:
                continue
            if re.fullmatch(r"\d+\.\d+\.\d+", text):
                return text
    m = re.search(rb"(\d+\.\d+\.\d+)", blob[:80])
    return m.group(1).decode("ascii") if m else None


def fetch_rig(session: requests.Session, name: str, out: Path, force: bool) -> bool:
    models = session._sunset_models  # type: ignore[attr-defined]
    for label, path, repo in source_paths(session, name, models):
        branch = SOURCES[label]["branch"]
        skel_url = raw_url(repo, branch, path)
        print(f"  trying {skel_url}")
        r = get(session, skel_url)
        if r.status_code != 200 or not r.content:
            continue
        skel = r.content
        atlas_url = skel_url[:-5] + ".atlas"
        r = get(session, atlas_url)
        if r.status_code != 200 or not r.content:
            print("    no atlas next to it, skipping")
            continue
        atlas_bytes = r.content
        pages = parse_atlas_pages(atlas_bytes.decode("utf-8", "replace"))
        if not pages:
            print("    atlas names no pages, skipping")
            continue
        bad = [p for p in pages if Path(p).name != p or p in (".", "..")]
        if bad:                                  # page names come from the internet: plain file names only
            print(f"    atlas page names are not plain file names {bad}, skipping")
            continue

        base = path.rsplit("/", 1)[-1][:-5]
        files = [out / f"{base}.skel", out / f"{base}.atlas"] + [out / p for p in pages]
        existing = [f.name for f in files if f.exists()]
        if existing and not force:               # never mix a new skeleton with old pages, never replace a rig silently
            print(f"    {out} already has {existing}; use --force to replace that rig")
            return False
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{base}.skel").write_bytes(skel)
        (out / f"{base}.atlas").write_bytes(atlas_bytes)
        for page in pages:
            dest = out / page
            page_url = atlas_url.rsplit("/", 1)[0] + "/" + quote(page)
            pr = get(session, page_url)
            if pr.status_code != 200 or not pr.content:
                print(f"    page {page} missing ({pr.status_code})")
                return False
            dest.write_bytes(pr.content)
        print(f"  ok from {repo}@{branch}:{path}")
        return True
    return False


def verify(out: Path) -> None:
    skels = sorted(out.glob("*.skel")) + sorted(out.glob("*.json"))
    if not skels:
        print("verify: no skeleton found")
        return
    skel = skels[0]
    blob = skel.read_bytes()
    version = read_version(blob)
    print(f"\nverify")
    print(f"  skeleton : {skel.name} ({len(blob):,} bytes)")
    print(f"  version  : {version or 'unknown'}")
    if version and not version.startswith("3.8"):
        print(f"  NOTE     : this rig is Spine {version}; the app supports 3.8 and 4.2.")
    if skel.suffix == ".json":
        try:
            data = json.loads(blob.decode("utf-8"))
            anims = [a.get("name") for a in data.get("animations", [])]
            print(f"  slots    : {len(data.get('slots', []))}")
            print(f"  anims    : {len(anims)} ({', '.join(anims[:12])}{' ...' if len(anims) > 12 else ''})")
        except Exception as exc:
            print(f"  json parse failed: {exc}")

    atlas = skel.with_suffix(".atlas")
    if not atlas.exists():
        print("  no atlas")
        return
    try:
        from PIL import Image
    except ImportError:
        print("  Pillow not installed, cannot check pages")
        return
    for page in parse_atlas_pages(atlas.read_text(encoding="utf-8", errors="replace")):
        p = out / page
        if not p.exists():
            print(f"  page {page}: MISSING")
            continue
        try:
            with Image.open(p) as im:
                print(f"  page {page}: {im.width}x{im.height} {im.mode}, {p.stat().st_size:,} bytes")
        except Exception as exc:
            print(f"  page {page}: cannot open ({exc})")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("query", help="character name / skin or (with --id) exact asset name")
    ap.add_argument("out", type=Path, help="output folder (e.g. characters/yuuka_pajama/rig)")
    ap.add_argument("--id", action="store_true", help="treat query as the exact asset name (e.g. CH0284_home)")
    ap.add_argument("--dry-run", action="store_true", help="only print the candidates")
    ap.add_argument("--force", action="store_true", help="replace a rig already in the output folder")
    args = ap.parse_args(argv)

    session = requests.Session()
    session._sunset_models = {}  # type: ignore[attr-defined]

    if args.id:
        candidates = [args.query.strip()]
    else:
        students, spines = load_index(session)
        candidates = resolve(args.query, students, spines)
        if not candidates:
            print(f"no character matched {args.query!r}", file=sys.stderr)
            return 1
        print("candidates: " + ", ".join(candidates[:8]))

    if args.dry_run:
        return 0

    session._sunset_models = sunset_models(session)  # type: ignore[attr-defined]
    for name in candidates:
        print(f"asset {name}")
        if fetch_rig(session, name, args.out, args.force):
            verify(args.out)
            return 0
    print("no source had this rig", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
