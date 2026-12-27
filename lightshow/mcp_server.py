"""MCP server (stdio, JSON-RPC 2.0): lets any connected model read tracks and propose shows.

    python -m lightshow.mcp_server

The model gets a guide (agent_words.GUIDE), what the program itself knows about the music, and a measurement of what it
proposed. It can only write proposals (never the owner's show, never their sections) and switch the preview of one in the
running program, and not even that while the real lamps are on. No access to smoke, lasers or safety limits.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

from .agent import SILENT, STEP, Agent
from .agent_words import FILM, GUIDE
from .audio import compute_energy, load_energy
from .hearing import compute_heard
from .proposals import Library, by_agent, vocabulary

PROTOCOL = "2024-11-05"
LIVE_URL = os.environ.get("LIGHTSHOW_URL", "http://127.0.0.1:8765")
MOST = 40                   # tracks in one answer
ENOUGH = 1.5                # a drop this many times brighter than the quiet part before it is a real contrast

_PATH = {"type": "string", "description": "the track's path exactly as list_tracks gives it"}
_BAR = {"type": ["number", "string"], "description": "a bar, or a time of their file: \"1:32\""}
_ITEMS = {"type": "array", "description": "accents and changes on top of the automation; parameters and examples: `vocabulary`", "items": {
    "type": "object", "required": ["effect", "start_bar", "end_bar"], "properties": {
        "effect": {"type": "string"}, "start_bar": _BAR, "end_bar": _BAR, "params": {"type": "object"}}}}
TOOLS = [
    {"name": "guide", "description": "READ FIRST: how to work out the music, what a good show is for this owner, the order of work and the rules. "
                                     "topic \"film\": how to make a show after a film they give a link to.",
     "inputSchema": {"type": "object", "properties": {"topic": {"type": "string", "enum": ["film"]}}}},
    {"name": "list_tracks", "description": "Find tracks in the VirtualDJ library by words of the name, in any order, or list a playlist. "
                                           "`plays` and `last_played` say what they really play, `status` whether they have a saved show. Of several versions "
                                           "take the one they name; otherwise the first in the answer (the most played) and tell them which you took.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}, "playlist": {"type": "string", "description": "a name from list_playlists"}}}},
    {"name": "list_playlists", "description": "The owner's VirtualDJ playlists.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "describe_track", "description": "Everything known about a track and its present show. Music: bpm, length, sections with their `time` in the file and where they come from, "
                                              "parts_from_bass (parts by the returning bass), bass_per_bar and loudness_per_bar (0-100, the first is bar 1), warnings where they "
                                              "disagree; `singing` = stretches of bars [first, first after] where somebody sings (null: not listened to), melody_per_4_bars, key; per section `sounds` in "
                                              "words and `same_music_as` = the start bar of an earlier section with the same notes. Show: style, per section the loops, loop_starts, brightness (0-100) and colours, the owner's own blocks, automatic strobes. "
                                              "Listens to the file first if nobody has (about five seconds).",
     "inputSchema": {"type": "object", "properties": {"path": _PATH}, "required": ["path"]}},
    {"name": "vocabulary", "description": "Styles, loops with their colours and energy, effects with parameters and a working example each, limits.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "propose_show", "description": "Write a proposal for a track. It starts from the owner's current show and REPLACES your previous proposal, so send everything "
                                            "again each time. It never changes their show; they preview and accepts it. The answer has `check`: how bright each section is, how much "
                                            "brighter every drop is than the quiet part before it, repeated loops and warnings. Read it and improve.",
     "inputSchema": {"type": "object", "required": ["path", "note"], "properties": {
         "path": _PATH, "note": {"type": "string", "description": "one plain Polish sentence for the owner: what you changed and why"},
         "style": {"type": "string", "description": "for the whole track; leave out to keep their"},
         "style_blocks": {"type": "array", "description": "other styles for parts of the track; the loops start anew at both ends, so read loop_starts again", "items": {"type": "object", "required": ["style", "start_bar", "end_bar"], "properties": {
             "style": {"type": "string"}, "start_bar": _BAR, "end_bar": _BAR}}},
         "contrast": {"type": "number", "description": "0-1, usually 0.5: how much darker the automation's quiet moments are"},
         "sections": {"type": "array", "description": "the whole track without gaps, from bar 1; end_bar is the first bar after", "items": {
             "type": "object", "required": ["kind", "start_bar", "end_bar"], "properties": {
                 "kind": {"type": "string", "enum": ["intro", "groove", "break", "build", "drop", "outro"]}, "start_bar": _BAR, "end_bar": _BAR}}},
         "loops": {"type": "array", "description": "another loop for the automatic block that starts at start_bar; how bright it gets depends on the section (an intro or break dims every loop, a drop does not) (see loop_starts; they move when style or sections change); "
                                                   "with end_bar for every block that starts before it", "items": {"type": "object", "required": ["start_bar", "loop"], "properties": {
             "start_bar": _BAR, "end_bar": _BAR, "loop": {"type": "string"}}}},
         "items": _ITEMS}}},
    {"name": "get_proposal", "description": "The waiting proposal of a track as it would play: the same description as describe_track, with your items.",
     "inputSchema": {"type": "object", "properties": {"path": _PATH}, "required": ["path"]}},
    {"name": "preview_proposal", "description": "While the program runs as a simulator and this track plays: show the proposal instead of the owner's show (on=true) or stop "
                                                "(on=false). Refused while the real lamps are connected; there only the owner starts a preview.",
     "inputSchema": {"type": "object", "properties": {"path": _PATH, "on": {"type": "boolean"}}, "required": ["path"]}},
]


def _live(action: str, body: dict) -> dict:
    req = urllib.request.Request(f"{LIVE_URL}/editor/{action}", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=5).read())
    except urllib.error.HTTPError as error:
        return {"ok": False, "error": json.loads(error.read() or b"{}").get("error", str(error))}
    except OSError:
        return {"ok": False, "error": "program świateł nie działa (uruchom python -m lightshow.live --vdj)"}


def _lamps_on() -> bool:
    try:
        with urllib.request.urlopen(f"{LIVE_URL}/live/lines", timeout=3) as reply:
            return bool(json.loads(reply.read()).get("lamps"))
    except (OSError, ValueError, AttributeError):
        return False


def _described(agent: Agent, path: str, proposal: bool = False) -> dict:
    lib = agent.lib
    path = lib._canon(path)
    track = lib._track(path)
    if load_energy(lib.analysis_dir, track) is None:
        compute_energy(lib.analysis_dir, track)              # about a second or two, kept for later
    compute_heard(lib.analysis_dir, track)                   # about five, kept too
    out = agent.describe(path, proposal=proposal, bars=True)
    for name in ("bass_per_4_bars", "loudness_per_4_bars"):
        out.pop(name, None)
    show = lib.proposal_show(path) if proposal else lib.current_show(path)
    if energy := load_energy(lib.analysis_dir, track):
        from .audio import per_bar
        out["loudness_per_bar"] = [round(100 * v) for v in per_bar(energy, "rms")]
    else:
        out["bass_per_bar"] = out["loudness_per_bar"] = None
        out["no_audio"] = "the file could not be read (its drive may be off); the sections are only markers or guesses"
    from .editor import _label
    out["path"] = path
    out["contrast"] = show.track.get("contrast", 0.5)
    out["owner_blocks"] = [{"start_bar": i.start_bar, "end_bar": i.end_bar, "effect": i.effect, "what": _label(i)}
                           for i in show.items if i.layer == "reczne" and not by_agent(i)]
    out["automatic_lasers"] = _lasers(show)
    out["automatic_strobes"] = [[i.start_bar, i.end_bar] for i in show.items if i.layer == "auto" and i.effect == "strobe"]
    if proposal:
        out["proposal"] = show.track.get("proposal")
        out["agent_items"] = [{"effect": i.effect, "start_bar": i.start_bar, "end_bar": i.end_bar,
                               "params": {k: v for k, v in i.params.items() if k not in ("lane", "by", "only", "par_colors", "head_colors", "par_level", "head_level")}}
                              for i in show.items if by_agent(i)]
    else:
        out["proposal"] = lib.proposal(path)
        out.pop("agent_items", None)
    return out


def _lasers(show) -> list[dict]:
    return [{"start_bar": i.start_bar, "end_bar": i.end_bar, "laser": i.params["laser"]} for i in show.items if i.layer == "auto" and i.effect == "laser"]


def _over_time(agent: Agent, show) -> list[int]:
    """How bright the stage is (0-100), every 4 bars."""
    from .engine import render
    rig, end = agent.lib.rig, max((s["end_bar"] for s in show.track.get("sections", [])), default=1)
    lamps = [k for k, f in rig.fixtures.items() if f.kind in ("par", "par_uv", "head", "cob")]
    out = []
    for bar in range(1, int(end), 4):
        frames = [render(show, rig, show.grid.seconds_at(bar + (n + 0.5) * STEP)) for n in range(round(4 / STEP)) if bar + (n + 0.5) * STEP < end]
        out.append(round(100 * sum(f[k].intensity for f in frames for k in lamps) / len(frames) / len(lamps)))
    return out


def measured(agent: Agent, path: str) -> dict:
    """What a proposal looks like in numbers, and what is still odd about it."""
    now = agent.describe(path, proposal=True)
    before = set(agent.describe(path)["warnings"])
    drops, quiet = [], None
    warnings = [w for w in now["warnings"]]
    for part in now["sections"]:
        if part["kind"] in ("intro", "break"):
            quiet = part
        elif part["kind"] == "drop" and quiet is not None and part.get("loudness", 100) >= SILENT:
            times = round(part["brightness"] / max(1, quiet["brightness"]), 2)
            drops.append({"start_bar": part["start_bar"], "time": part["time"].split("-")[0], "times_brighter_than_the_quiet_part_before": times})
            if times < ENOUGH:
                warnings.append(f"the drop at bar {part['start_bar']} is only {times} times brighter than the {quiet['kind']} at {quiet['start_bar']}: aim for {ENOUGH} or more")
    for a, b in zip(ds := [p for p in now["sections"] if p["kind"] == "drop"], ds[1:]):
        if a["loops"] and a["loops"] == b["loops"]:
            warnings.append(f"the drops at bars {a['start_bar']} and {b['start_bar']} play the same loops")
    whole = sum(p["end_bar"] - p["start_bar"] for p in now["sections"])
    share = sum(p["end_bar"] - p["start_bar"] for p in now["sections"] if p["kind"] == "drop") / max(1, whole)
    if share > 0.4:
        warnings.append(f"{share:.0%} of the track is drop: then nothing stands out, and lasers fire on every one")
    show = agent.lib.proposal_show(path)
    count: dict[str, int] = {}
    for part in now["sections"]:
        for loop in set(part["loops"]):
            count[loop] = count.get(loop, 0) + 1
    return {"sections": [{k: p[k] for k in ("kind", "start_bar", "end_bar", "time", "loops", "loop_starts", "brightness", "colours", "sounds", "same_music_as") if k in p} for p in now["sections"]],
            "brightness_per_4_bars": _over_time(agent, show), "automatic_lasers": _lasers(show),
            "drops": drops, "loops_repeated": {k: n for k, n in count.items() if n > 2},
            "warnings": [w + ("" if w not in before else " (was there before you)") for w in warnings]}


def call(lib: Library, name: str, args: dict, agent: Agent | None = None):
    agent = agent or Agent(lib)
    if name == "guide":
        if (topic := args.get("topic")) not in (None, "", "film"):
            raise ValueError(f"no topic „{topic}”; there is: film")
        return {"guide": FILM if topic else GUIDE}
    if name == "list_tracks":
        found = agent.find(args.get("playlist") or None, str(args.get("query", "")))
        words = str(args.get("query", "")).strip()
        for t in found["tracks"][:MOST] if not words else found["tracks"]:
            seconds = agent.lib._track(t["path"]).length_s or 0
            t["length"] = f"{int(seconds // 60)}:{int(seconds % 60):02d}" if seconds else None
        if words:                                            # the versions they play first; a playlist without words keeps its order
            found["tracks"].sort(key=lambda t: (-t["plays"], t["last_played"] is None, t["name"]))
        return {"total": len(found["tracks"]), "tracks": found["tracks"][:MOST]} | ({"not_analysed_in_virtualdj": found["without_grid"][:MOST]} if found["without_grid"] else {}) \
            | ({"versions": "several tracks fit: the first has the most plays"} if 1 < len(found["tracks"]) <= 8 and words else {}) | ({"hint": f"only the first {MOST}; add words"} if len(found["tracks"]) > MOST else {}) | ({"hint": "nothing: try fewer words"} if words and not found["tracks"] else {})
    if name == "list_playlists":
        return agent.lists()
    if name == "describe_track":
        return _described(agent, str(args["path"]))
    if name == "vocabulary":
        return vocabulary(lib.bank, lib.rig)
    if name == "propose_show":
        path = lib._canon(str(args["path"]))
        done = lib.propose(path, str(args.get("note", "")), args.get("style"), args.get("sections"), args.get("items"), args.get("loops"),
                           args.get("contrast"), args.get("style_blocks"))
        return done | {"check": measured(agent, path)} if done["ok"] else done
    if name == "get_proposal":
        return _described(agent, str(args["path"]), proposal=True) if lib.proposal(str(args["path"])) else None
    if name == "preview_proposal":
        on = bool(args.get("on", True))
        if on and _lamps_on():
            return {"ok": False, "error": "the real lamps are connected: only the owner starts a preview there (button „Podgląd” in Edycja)"}
        return _live("proposal/preview", {"path": str(args["path"]), "on": on})
    raise LookupError(f"no tool „{name}”; there are: {', '.join(t['name'] for t in TOOLS)}")


def handle(lib: Library, request: dict, agent: Agent | None = None) -> dict | None:
    method, rid = request.get("method"), request.get("id")
    if rid is None:                                   # a notification: no answer
        return None
    if method == "initialize":
        result = {"protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "lightshow", "version": "2.0"}, "instructions": GUIDE}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "ping":
        result = {}
    elif method == "tools/call":
        params = request.get("params") or {}
        try:
            data = call(lib, params.get("name"), params.get("arguments") or {}, agent)
            result = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]}
        except KeyError as error:
            result = {"content": [{"type": "text", "text": f"missing parameter: {error}"}], "isError": True}
        except (ValueError, TypeError, LookupError, OSError) as error:
            result = {"content": [{"type": "text", "text": str(error)}], "isError": True}
        except Exception as error:                    # noqa: BLE001 — one bad request never ends the model's session
            result = {"content": [{"type": "text", "text": f"the program failed on this request: {error!r}"}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"nieznana metoda {method}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def answer(lib: Library, line: str, agent: Agent | None = None) -> str | None:
    """The reply to one line of the client; whatever the line holds, the server goes on."""
    rid = None
    try:
        request = json.loads(line)
        rid = request.get("id")
        reply = handle(lib, request, agent)
    except json.JSONDecodeError:
        reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "zły JSON"}}
    except Exception as error:                        # noqa: BLE001 — e.g. a list instead of a request
        reply = {"jsonrpc": "2.0", "id": rid, "error": {"code": -32600, "message": f"złe zapytanie: {error!r}"}}
    return None if reply is None else json.dumps(reply, ensure_ascii=False)


def main() -> None:
    from .agent import open_library
    from .vdj_library import databases, load_library
    lib = open_library()
    agent = Agent(lib, rows=load_library(databases()))
    stdin = open(sys.stdin.fileno(), encoding="utf-8", closefd=False)
    stdout = open(sys.stdout.fileno(), "w", encoding="utf-8", closefd=False)
    for line in stdin:
        if not line.strip():
            continue
        reply = answer(lib, line, agent)
        if reply is not None:
            stdout.write(reply + "\n")
            stdout.flush()


if __name__ == "__main__":
    main()
