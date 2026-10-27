#!/usr/bin/env python3
"""Imports a YouTube playlist into library/: downloads each new video's audio,
catalogs it (creator / game folder, release-order numbering) with Claude, and
optionally syncs the result to the Pi.

Runs on the desktop only (needs ffmpeg and network). Uses its own venv,
.venv-importer, and re-executes itself inside it if started with another Python.

Usage:
    scripts/import_playlist.py <playlist-url>          # plan, preview, confirm, apply
    scripts/import_playlist.py <playlist-url> --yes    # skip the confirmation prompt
    scripts/import_playlist.py <playlist-url> --sync [HOST]
    scripts/import_playlist.py --relayout              # re-apply naming after hand-editing the index

State lives in state/library_index.yaml: one entry per imported video (creator,
group, title, upload date, current path) plus which groups are numbered series.
File names are always derived from it, so editing it and running --relayout
renames/moves files to match.
"""

import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
VENV = REPO / ".venv-importer"

# Re-exec inside the importer venv before importing third-party packages
if Path(sys.prefix).resolve() != VENV.resolve():
    venv_python = VENV / "bin" / "python"
    if not venv_python.exists():
        sys.exit(f"Missing {VENV}. Create it with:\n"
                 f"  python3 -m venv .venv-importer && "
                 f".venv-importer/bin/pip install -r scripts/importer-requirements.txt")
    os.execv(venv_python, [str(venv_python), *sys.argv])

import argparse
import json
import random
import re
import shutil
import subprocess
import tempfile
import time
from collections import defaultdict

import yaml
import yt_dlp

LIBRARY = REPO / "library"
STATE = REPO / "state"
INDEX_FILE = STATE / "library_index.yaml"
DOWNLOADS = STATE / "downloads"
# Netscape-format cookies for a logged-in YouTube account, used only to retry
# age-restricted videos (export from a private window, see README)
COOKIES_FILE = STATE / "youtube_cookies.txt"
RELAYOUT_TMP = STATE / "relayout"

# Cataloging runs through the Claude Code CLI in headless mode, so it uses the
# Claude subscription you're logged in with rather than a paid API key.
# Override the binary with SLEEPCAST_CLAUDE=/path/to/claude if needed.
CLAUDE_TIMEOUT = 600        # seconds per request
CLASSIFY_CHUNK = 40         # new videos per Claude request
DESCRIPTION_CHARS = 800     # descriptions are mostly links/sponsors past this point
# Random pauses (seconds) between YouTube requests, so a big import doesn't look
# like a bot and get the connection blocked ("Sign in to confirm you're not a bot")
METADATA_PAUSE = (2, 6)
DOWNLOAD_PAUSE = (10, 30)
MISC_FOLDER = "Misc"

# deno (yt-dlp's JS runtime for YouTube) is installed into the venv's bin/
os.environ["PATH"] = f"{VENV / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}"


# ---------------------------------------------------------------- index

def load_index():
    if not INDEX_FILE.exists():
        return {"groups": {}, "videos": {}}
    data = yaml.safe_load(INDEX_FILE.read_text()) or {}
    return {"groups": data.get("groups") or {}, "videos": data.get("videos") or {}}


def save_index(index):
    STATE.mkdir(exist_ok=True)
    INDEX_FILE.write_text(yaml.safe_dump(index, sort_keys=False, allow_unicode=True, width=200))


def group_key(creator, group):
    return f"{creator}/{group}"


# ---------------------------------------------------------------- naming

UNSAFE_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def clean_name(name):
    """Makes a title safe as a file/folder name and drops characters the HAT font can't draw."""
    name = UNSAFE_CHARS.sub("", name)
    name = "".join(c for c in name if ord(c) < 0x10000)  # emoji etc.
    name = re.sub(r"\s+", " ", name).strip().rstrip(".")
    return name[:150] or "untitled"


def compute_layout(videos, groups):
    """Returns {video_id: path relative to library/} for every video.

    - creator/title.ext, or creator/group/title.ext once a creator has two or more
      groups (its ungrouped videos then go in Misc/); a lone group is pointless nesting
    - videos in a numbered group get a zero-padded release-order prefix
    """
    creator_groups = defaultdict(set)
    buckets = defaultdict(list)
    for vid, v in videos.items():
        if v.get("group"):
            creator_groups[v["creator"]].add(v["group"])
        buckets[(v["creator"], v.get("group") or "")].append(vid)

    layout = {}
    used = defaultdict(set)  # file stems per folder
    for (creator, group), ids in sorted(buckets.items()):
        numbered = bool(group) and groups.get(group_key(creator, group), {}).get("numbered", False)
        ids.sort(key=lambda i: (videos[i].get("upload_date") or "", i))
        width = max(2, len(str(len(ids))))
        if len(creator_groups[creator]) >= 2:
            folder = Path(clean_name(creator), clean_name(group or MISC_FOLDER))
        else:
            folder = Path(clean_name(creator))
        for n, vid in enumerate(ids, start=1):
            v = videos[vid]
            stem = clean_name(v["title"])
            if numbered:
                stem = f"{n:0{width}d} - {stem}"
            if stem.lower() in used[folder]:
                stem = f"{stem} [{vid}]"
            used[folder].add(stem.lower())
            layout[vid] = str(folder / f"{stem}.{v.get('ext', 'm4a')}")
    return layout


# ---------------------------------------------------------------- youtube

YDL_BASE = {"quiet": True, "no_warnings": True}
UNAVAILABLE_TITLES = {"[Private video]", "[Deleted video]"}


class BotCheckError(Exception):
    """YouTube has flagged this connection; further requests would only fail too."""


def pause(seconds_range):
    time.sleep(random.uniform(*seconds_range))


def check_bot_block(error):
    if "not a bot" in str(error):
        raise BotCheckError("YouTube is blocking this connection as a bot. "
                            "Wait a few hours (or restart the router for a new IP) and run again.") from error


def run_ydl(opts, action):
    """Runs action(ydl), retrying once with the YouTube login if the video is age-restricted."""
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            return action(ydl)
    except yt_dlp.utils.DownloadError as e:
        if "confirm your age" not in str(e):
            raise
        if not COOKIES_FILE.exists():
            raise yt_dlp.utils.DownloadError(
                f"age-restricted; add a YouTube login as {COOKIES_FILE.relative_to(REPO)} to import it") from e
        print(f"    age-restricted, retrying with the YouTube login", flush=True)
        with yt_dlp.YoutubeDL({**opts, "cookiefile": str(COOKIES_FILE)}) as ydl:
            return action(ydl)


def list_playlist(url):
    with yt_dlp.YoutubeDL({**YDL_BASE, "extract_flat": "in_playlist"}) as ydl:
        info = ydl.extract_info(url, download=False)
    entries = info.get("entries") or [info]
    return [e for e in entries if e and e.get("id") and e.get("title") not in UNAVAILABLE_TITLES]


def fetch_metadata(video_ids):
    """Full metadata per video, skipping live/upcoming streams and failures."""
    result = {}
    for i, vid in enumerate(video_ids, start=1):
        if i > 1:
            pause(METADATA_PAUSE)
        print(f"  [{i}/{len(video_ids)}] fetching metadata for {vid}", flush=True)
        url = f"https://www.youtube.com/watch?v={vid}"
        try:
            info = run_ydl(YDL_BASE, lambda ydl: ydl.extract_info(url, download=False))
        except yt_dlp.utils.DownloadError as e:
            check_bot_block(e)
            print(f"    skipped: {e}")
            continue
        if info.get("live_status") in ("is_live", "is_upcoming"):
            print(f"    skipped: live/upcoming stream")
            continue
        result[vid] = {
            "channel": info.get("channel") or info.get("uploader") or "Unknown",
            "title": info.get("title") or vid,
            "upload_date": info.get("upload_date") or "",
            "tags": (info.get("tags") or [])[:15],
            "description": (info.get("description") or "")[:DESCRIPTION_CHARS],
        }
    return result


def download_audio(vid):
    """Downloads one video's audio as .m4a into DOWNLOADS. Returns the file path or None."""
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    opts = {
        **YDL_BASE,
        "noprogress": False,
        "quiet": False,
        # Logged-in (age-restricted) requests only get format 18, a 360p mp4 with AAC audio,
        # because the audio-only streams need a PO token; its audio is extracted without re-encoding
        "format": "bestaudio[ext=m4a]/bestaudio/best[acodec!=none]",
        "outtmpl": str(DOWNLOADS / "%(id)s.%(ext)s"),
        # Copies the AAC stream as-is when YouTube already serves m4a; only re-encodes otherwise
        "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}],
    }
    try:
        run_ydl(opts, lambda ydl: ydl.download([f"https://www.youtube.com/watch?v={vid}"]))
    except yt_dlp.utils.DownloadError as e:
        check_bot_block(e)
        print(f"  download failed for {vid}: {e}")
        return None
    path = DOWNLOADS / f"{vid}.m4a"
    return path if path.exists() else None


# ---------------------------------------------------------------- classification

def _object(**props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


CATALOG_SCHEMA = _object(
    videos={"type": "array", "items": _object(
        id={"type": "string"}, creator={"type": "string"}, group={"type": "string"}, title={"type": "string"})},
    groups={"type": "array", "items": _object(
        creator={"type": "string"}, group={"type": "string"}, numbered={"type": "boolean"})},
)


def find_claude():
    """The claude CLI: $SLEEPCAST_CLAUDE, then PATH, then the newest copy bundled with the VS Code extension."""
    if os.environ.get("SLEEPCAST_CLAUDE"):
        return os.environ["SLEEPCAST_CLAUDE"]
    if shutil.which("claude"):
        return shutil.which("claude")
    bundled = Path.home().glob(".vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude")
    version = lambda p: tuple(int(x) for x in re.findall(r"\d+", p.parts[-4].split("claude-code-")[1])[:3])
    bundled = sorted(bundled, key=version)
    if bundled:
        return str(bundled[-1])
    sys.exit("Could not find the claude CLI. Install Claude Code or set SLEEPCAST_CLAUDE=/path/to/claude.")


def ask_claude(claude, prompt):
    """One headless Claude Code request with no tools, returning the structured output or None."""
    cmd = [claude, "-p", "--output-format", "json",
           "--json-schema", json.dumps(CATALOG_SCHEMA),
           "--system-prompt", SYSTEM_PROMPT,
           "--tools", "", "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence"]
    # Run from an empty folder so no project CLAUDE.md or memory leaks into the request
    with tempfile.TemporaryDirectory(prefix="sleepcast-classify-") as cwd:
        try:
            proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, cwd=cwd, timeout=CLAUDE_TIMEOUT)
        except subprocess.TimeoutExpired:
            print(f"  claude timed out after {CLAUDE_TIMEOUT}s")
            return None
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError:
        print(f"  claude failed (exit {proc.returncode}): {(proc.stderr or proc.stdout).strip()[:500]}")
        return None
    if result.get("is_error") or not isinstance(result.get("structured_output"), dict):
        print(f"  claude returned no catalog: {str(result.get('result'))[:500]}")
        return None
    return result["structured_output"]


SYSTEM_PROMPT = """\
You catalog YouTube videos into an audio library that is browsed on a tiny 240x240 screen \
as folders of files. For each new video, decide where it goes:

- creator: the folder for the person or group who makes the video. Usually that is the channel \
name, with two exceptions. A creator's secondary channels go under the main creator \
(e.g. "DougDougDoug" is DougDoug's second channel, so use "DougDoug"). When a company or \
network channel publishes a host's own show, use the host's name instead (e.g. Polygon's \
"Unraveled" series is by Brian David Gilbert, so use "Brian David Gilbert"). If the library \
already has a folder for that creator (even spelled slightly differently), reuse it exactly.
- group: a subfolder named after the game (or show/topic) when the creator has two or more \
videos about the same game, counting both the existing library and the new videos. Use a short, \
plain name: "Stardew" or "Slay The Spire", not the full video title. Use an empty string when \
the video is the creator's only one about that game. Reuse existing group names exactly. \
If a creator has a multi-part series inside a game alongside standalone videos of that game, \
make the series its own group named after the series (e.g. "Impossible Farm") and leave the \
standalone videos ungrouped.
- title: the video title, cleaned up for a file name. Keep it close to the original wording. \
Remove emoji, hashtags, and channel/series branding that adds nothing \
(e.g. a trailing "| Channel Name"). Do not add episode numbers; numbering is added automatically.

Also report every group you assigned (new or existing) with numbered=true when the videos \
form an ordered series that should be listened to in release order (parts or episodes of \
the same playthrough, e.g. "Part 2", "Episode 5", a continuing save file, a Let's Play \
spread over several videos), and numbered=false when they are standalone videos that \
merely share a game (separate challenge runs, unrelated one-offs).

When a new video creates a group together with an existing video that is currently \
ungrouped, also include that existing video in "videos" with its new group (keep its \
current title). Only include existing videos when their group changes.

Return every new video exactly once."""


def classify(new_meta, index):
    """Asks Claude to assign creator/group/title to new videos. Returns (assignments, groups, moved_existing)."""
    claude = find_claude()
    videos = {vid: dict(v) for vid, v in index["videos"].items()}
    groups = {k: dict(v) for k, v in index["groups"].items()}
    assigned = {}
    regrouped = {}

    ids = list(new_meta)
    for start in range(0, len(ids), CLASSIFY_CHUNK):
        chunk = ids[start:start + CLASSIFY_CHUNK]
        print(f"  classifying videos {start + 1}-{start + len(chunk)} of {len(ids)} via Claude Code", flush=True)
        library_view = {
            "existing_videos": [
                {"id": vid, "creator": v["creator"], "group": v.get("group", ""),
                 "title": v["title"], "upload_date": v.get("upload_date", "")}
                for vid, v in videos.items()
            ],
            "existing_groups": [
                {"creator": k.split("/", 1)[0], "group": k.split("/", 1)[1], "numbered": g.get("numbered", False)}
                for k, g in groups.items()
            ],
            "new_videos": [{"id": vid, **new_meta[vid]} for vid in chunk],
        }
        catalog = ask_claude(claude, json.dumps(library_view, ensure_ascii=False, indent=1))
        if catalog is None:
            print("  falling back to channel name and raw title for this chunk")
            catalog = {"videos": [], "groups": []}

        for g in catalog["groups"]:
            groups[group_key(g["creator"], g["group"])] = {"numbered": g["numbered"]}
        for a in catalog["videos"]:
            if a["id"] in chunk:
                assigned[a["id"]] = {"creator": a["creator"], "group": a["group"], "title": a["title"]}
                videos[a["id"]] = {**new_meta[a["id"]], **assigned[a["id"]]}
            elif a["id"] in index["videos"]:
                regrouped[a["id"]] = {"creator": a["creator"], "group": a["group"]}
                videos[a["id"]].update(regrouped[a["id"]])
        for vid in chunk:
            if vid not in assigned:
                print(f"  classifier skipped {vid}; using channel name and raw title")
                assigned[vid] = {"creator": new_meta[vid]["channel"], "group": "", "title": new_meta[vid]["title"]}
                videos[vid] = {**new_meta[vid], **assigned[vid]}

    # Keep only groups something is actually in
    used = {group_key(v["creator"], v["group"]) for v in videos.values() if v.get("group")}
    groups = {k: g for k, g in groups.items() if k in used}
    return assigned, groups, regrouped


# ---------------------------------------------------------------- plan / preview

def build_plan(new_meta, assigned, groups, regrouped):
    """The editable plan: what the new videos and any regrouped existing ones should become."""
    return {
        "new": {vid: {"creator": a["creator"], "group": a["group"], "title": a["title"],
                      "upload_date": new_meta[vid]["upload_date"]}
                for vid, a in assigned.items()},
        "regroup_existing": regrouped,
        "groups": groups,
    }


def merged_index(index, plan):
    """The index as it would look after applying the plan (without touching paths)."""
    videos = {vid: dict(v) for vid, v in index["videos"].items()}
    for vid, change in (plan.get("regroup_existing") or {}).items():
        if vid in videos:
            videos[vid].update(change)
    for vid, a in plan["new"].items():
        videos[vid] = {"creator": a["creator"], "group": a.get("group") or "", "title": a["title"],
                       "upload_date": str(a.get("upload_date") or ""), "ext": "m4a"}
    return {"groups": plan.get("groups") or {}, "videos": videos}


def print_preview(index, target_index):
    layout = compute_layout(target_index["videos"], target_index["groups"])
    new_lines, move_lines = [], []
    for vid, rel in sorted(layout.items(), key=lambda kv: kv[1]):
        if vid not in index["videos"]:
            new_lines.append(f"  NEW   {rel}")
        elif index["videos"][vid].get("path") != rel:
            move_lines.append(f"  MOVE  {index['videos'][vid].get('path')}\n     -> {rel}")
    print()
    print("\n".join(new_lines + move_lines) or "  (nothing to do)")
    print(f"\n{len(new_lines)} new, {len(move_lines)} moved/renamed")
    return bool(new_lines or move_lines)


def edit_plan(plan):
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", prefix="sleepcast-plan-", delete=False) as f:
        f.write("# Edit creator / group / title for each video, or which groups are numbered.\n"
                "# Delete a video's entry under `new` to skip it this time.\n")
        yaml.safe_dump(plan, f, sort_keys=False, allow_unicode=True, width=200)
        path = f.name
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "nano"
    subprocess.run([*editor.split(), path], check=False)
    try:
        edited = yaml.safe_load(Path(path).read_text()) or {}
    finally:
        os.unlink(path)
    edited.setdefault("new", {})
    edited.setdefault("regroup_existing", {})
    edited.setdefault("groups", {})
    return edited


# ---------------------------------------------------------------- apply

def relayout(index, staged=None):
    """Moves every file (and freshly downloaded ones in `staged`) to the path the layout gives it."""
    staged = staged or {}
    layout = compute_layout(index["videos"], index["groups"])
    moves = []
    for vid, rel in layout.items():
        src = staged.get(vid) or LIBRARY / index["videos"][vid]["path"]
        if src != LIBRARY / rel:
            if not src.exists():
                print(f"  missing file for {vid}: {src}")
                continue
            moves.append((vid, src, LIBRARY / rel))

    # Two phases so renames inside a folder (e.g. renumbering) can't collide
    RELAYOUT_TMP.mkdir(parents=True, exist_ok=True)
    parked = []
    for vid, src, dst in moves:
        tmp = RELAYOUT_TMP / f"{vid}{src.suffix}"
        shutil.move(src, tmp)
        parked.append((vid, tmp, dst))
    for vid, tmp, dst in parked:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(tmp, dst)
    for vid, rel in layout.items():
        if (LIBRARY / rel).exists():
            index["videos"][vid]["path"] = rel

    # Remove folders emptied by the moves
    for folder in sorted((p for p in LIBRARY.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        if not any(folder.iterdir()):
            folder.rmdir()
    if RELAYOUT_TMP.exists() and not any(RELAYOUT_TMP.iterdir()):
        RELAYOUT_TMP.rmdir()
    return len(moves)


def apply_plan(index, plan):
    target = merged_index(index, plan)
    staged = {}
    new_ids = list(plan["new"])
    blocked = False
    for i, vid in enumerate(new_ids, start=1):
        if blocked:
            del target["videos"][vid]
            continue
        if i > 1:
            pause(DOWNLOAD_PAUSE)
        print(f"\n[{i}/{len(new_ids)}] downloading {plan['new'][vid]['title']}")
        try:
            path = download_audio(vid)
        except BotCheckError as e:
            # Keep what's downloaded so far; the rest is picked up by the next run
            print(f"\n{e}")
            blocked, path = True, None
        if path:
            staged[vid] = path
        else:
            del target["videos"][vid]

    used = {group_key(v["creator"], v["group"]) for v in target["videos"].values() if v.get("group")}
    target["groups"] = {k: g for k, g in target["groups"].items() if k in used}
    moved = relayout(target, staged)
    save_index(target)
    print(f"\nImported {len(staged)} of {len(new_ids)} new videos, {moved} files placed/moved.")
    if DOWNLOADS.exists() and not any(DOWNLOADS.iterdir()):
        DOWNLOADS.rmdir()
    return target


def sync(host):
    cmd = [str(REPO / "scripts" / "sync_library.sh"), host, "--delete"]
    print(f"\nRunning {' '.join(cmd)}")
    subprocess.run(cmd, check=True)


# ---------------------------------------------------------------- main

def check_tools():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        sys.exit("ffmpeg is not installed. Install it with: sudo dnf install ffmpeg-free")


def main():
    parser = argparse.ArgumentParser(description="Import a YouTube playlist into the sleepcast library.")
    parser.add_argument("url", nargs="?", help="YouTube playlist URL")
    parser.add_argument("--yes", action="store_true", help="apply without asking for confirmation")
    parser.add_argument("--sync", nargs="?", const="rpz-cable", metavar="HOST",
                        help="sync the library to the Pi afterwards (default host: rpz-cable)")
    parser.add_argument("--relayout", action="store_true",
                        help="re-apply folders/names from state/library_index.yaml after hand-editing it")
    args = parser.parse_args()
    if not args.url and not args.relayout:
        parser.error("give a playlist URL, or --relayout")

    LIBRARY.mkdir(exist_ok=True)
    if RELAYOUT_TMP.exists() and any(RELAYOUT_TMP.iterdir()):
        sys.exit(f"{RELAYOUT_TMP} has files left from an interrupted run; move them back into library/ first.")
    index = load_index()

    if args.relayout:
        print(f"Re-applying layout from {INDEX_FILE.relative_to(REPO)}")
        if not print_preview(index, index):
            return
        if not args.yes and input("\nApply? [y/N] ").strip().lower() != "y":
            return
        relayout(index)
        save_index(index)
    else:
        check_tools()
        try:
            import_playlist(args, index)
        except BotCheckError as e:
            sys.exit(str(e))

    if args.sync:
        sync(args.sync)


def import_playlist(args, index):
    """Imports the playlist's new videos: metadata, cataloging, preview/confirm, download."""
    print("Reading playlist...")
    entries = list_playlist(args.url)
    new_ids = [e["id"] for e in entries if e["id"] not in index["videos"]]
    new_ids = list(dict.fromkeys(new_ids))
    print(f"{len(entries)} videos in playlist, {len(new_ids)} not imported yet.")
    if not new_ids:
        return

    new_meta = fetch_metadata(new_ids)
    if not new_meta:
        return
    assigned, groups, regrouped = classify(new_meta, index)
    plan = build_plan(new_meta, assigned, groups, regrouped)

    while True:
        if not print_preview(index, merged_index(index, plan)):
            return
        if args.yes:
            break
        answer = input("\nApply? [y]es / [e]dit / [N]o: ").strip().lower()
        if answer == "y":
            break
        if answer == "e":
            plan = edit_plan(plan)
            continue
        print("Nothing changed.")
        return
    apply_plan(index, plan)


if __name__ == "__main__":
    main()
