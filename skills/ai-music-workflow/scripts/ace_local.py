"""ACE Music Flash on this computer only. Never starts a service or contacts a cloud provider."""

import argparse
import http.client
import importlib.util
import json
from pathlib import Path
import re
import sys
import tempfile


# Load only the project's fixed sibling, also when invoked with python -I -S.
path = Path(__file__).resolve().with_name("project.py")
p = importlib.util.module_from_spec(importlib.util.spec_from_file_location("_ace_project", path))
exec(compile(path.read_bytes(), str(path), "exec"), p.__dict__)
require, Error = p._require, p.ProjectError
PORT = 23765
STATUS = {"queued", "running", "pausing", "paused", "stopping", "stopped", "failed", "complete"}


def api(path, data=None, *, destination=None):
    """One loopback request, no proxy, redirect, cookies, credentials or retry."""
    limit = 200 * 1024 * 1024 if destination else 20 * 1024 * 1024
    body = None if data is None else json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=120 if destination or body else 12)
    try:
        connection.request("GET" if body is None else "POST", "/api/" + path, body,
                           headers={"Content-Type":"application/json", "Connection":"close"})
        reply = connection.getresponse()
        require(200 <= reply.status < 300, "ace_http", f"Local ACE returned HTTP {reply.status}; no retry.")
        expected = reply.length
        require(expected is None or 0 <= expected <= limit, "ace_response", "Response exceeds local limits.")
        if destination:
            size = 0
            while chunk := reply.read(1024 * 256):
                size += len(chunk)
                require(size <= limit, "ace_response", "Unexpected audio size.")
                destination.write(chunk)
            require(size > 0 and expected in (None, size), "ace_response", "Incomplete audio response.")
            return
        raw = reply.read(limit + 1)
        require(len(raw) <= limit and expected in (None, len(raw)), "ace_response", "Incomplete local reply.")
        result = json.loads(raw)
        require(isinstance(result, dict), "ace_response", "Local ACE did not return an object.")
        return result
    except (OSError, http.client.HTTPException) as exc:
        raise Error("ace_connection", "Local ACE unavailable or interrupted; check status before continuing.") from exc
    except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
        raise Error("ace_response", "Unexpected local response format.") from exc
    finally:
        connection.close()


def identity():
    data = api("identity")
    require(data.get("service") == "acemusic" and data.get("version") == "0.1.2",
            "ace_identity", "Expected local ACE Music 0.1.2 on loopback port 23765.")
    return data["version"]


def health():
    version = identity()
    info = api("info")
    require(info.get("readiness") in ("ready","warming","failed","cold") and type(info.get("busy")) is bool
            and isinstance(info.get("running"), list) and isinstance(info.get("queued"), list),
            "ace_response", "Incomplete ACE status.")
    return dict(platform="ace_local", version=version, port=PORT, readiness=info["readiness"],
                busy=bool(info["busy"] or info.get("current") or info["running"] or info["queued"]),
                device=info.get("audio_device"))


def workspace_id_valid(value):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{12}", value),
            "workspace", "Expected a dedicated ACE workspace ID.")
    return value


def session_id(value):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{32}", value),
            "identity", "Expected a local ACE session ID.")
    return value


def workspace(root=None, *, create=False, workspace_id=None, name=None):
    require((root is not None) != (name is not None) and (not create or root is not None),
            "workspace", "Select a project, or look up a workspace by exact name without creating it.")
    state = p._load(p._root(root)) if root is not None else None
    title = p._clean(state["title"] if state else name).strip()
    pinned = p._ace_workspace(state) if state else None
    if workspace_id is not None:
        workspace_id_valid(workspace_id)
        require(pinned in (None, workspace_id), "workspace", "Use this project's original ACE workspace.")
    else:
        workspace_id = pinned
    identity()

    def find():
        rows = api("library").get("workspaces")
        require(isinstance(rows,list) and all(isinstance(w,dict) and isinstance(w.get("name"), str)
                and isinstance(w.get("id"),str) for w in rows), "workspace", "Incomplete ACE library.")
        return [w for w in rows if w["name"] == title and (workspace_id is None or w["id"] == workspace_id)]

    matches = find()
    if not matches and create and workspace_id is None:
        require(not any(b["submission_status"] in ("prepared", "uncertain") for b in state["batches"]),
                "pending", "Resolve pending batches before creating a workspace.")
        api("library", {"action":"create_workspace", "name":title})
        matches = find()
    require(matches, "workspace_missing", "No exact ACE workspace match. Check the original name and ID.")
    if len(matches) > 1:
        ids = [workspace_id_valid(w["id"]) for w in matches]
        raise Error("workspace_ambiguous", "Check --workspace-id. Matching IDs: " + ", ".join(ids))
    return dict(platform="ace_local", workspace_id=workspace_id_valid(matches[0]["id"]), name=title)


def songs(workspace_id, offset=0, *, titles=False):
    ws = workspace_id_valid(workspace_id)
    require(type(offset) is int and offset >= 0, "input", "Invalid page offset.")
    identity()
    page = api(f"sessions?workspace={ws}&sort=newest&offset={offset}")
    rows = page.get("sessions")
    require(isinstance(rows, list) and type(page.get("more")) is bool, "ace_response", "Incomplete song list.")
    result = []
    for row in rows:
        require(isinstance(row, dict) and row.get("workspace") == ws, "workspace", "Unexpected workspace.")
        item = dict(id=session_id(row.get("id")), status=row.get("status"), seed=row.get("seed"),
                    seconds=row.get("seconds"), rating=row.get("rating"))
        # A local title can be the first line of a private lyric.
        if titles:
            item["title"] = p._clean(row.get("title"), empty=True)
        result.append(item)
    return dict(workspace_id=ws, sessions=result, more=page["more"])


def _session(sid, workspace_id):
    row = api("sessions/" + session_id(sid))
    require(row.get("id") == sid and isinstance(row.get("song"), dict)
            and row["song"].get("workspace") == workspace_id and row.get("status") in STATUS
            and isinstance(row.get("options"),dict), "identity", "Session or workspace mismatch.")
    return row


def show(workspace_id, sid, *, score=False, include_text=False, save_score_in=None):
    identity()
    row = _session(sid, workspace_id_valid(workspace_id))
    opts = row["options"]
    result = dict(id=sid, workspace_id=workspace_id, status=row["status"], rating=row["song"].get("rating"),
                  controls={k:opts[k] for k in ("duration","bpm","seed","timesignature","keyscale")
                            if opts.get(k) is not None})
    if include_text:
        result.update(title=p._clean(row["song"].get("title"), empty=True),
                      caption=p._clean(opts.get("caption"), empty=True),
                      lyrics=p._clean(opts.get("lyrics"), empty=True))
    if score or save_score_in is not None:
        require(row["status"] == "complete" and opts.get("abc") is True, "score", "No finished native score.")
        abc = _score(sid)
        result["score_check"] = p._score_check(abc, result["controls"])
        if score:
            result["score"] = abc
        if save_score_in is not None:
            root = p._root(save_score_in)
            workspace(root, workspace_id=workspace_id)
            relative = f"scores/{sid}.abc"
            target = p._path(root, relative)
            if not target.exists():
                p._write_new(root, relative, abc)
            require(p._text(target) == abc, "integrity", "Existing ABC differs; keeping both sources unchanged.")
            result["score_file"] = dict(path=relative, sha256=p._digest(target))
    return result


def _matching(sid, payload):
    row = _session(sid, payload["workspace"])
    options = row["options"]
    for key, requested in payload.items():
        if key in ("workspace", "batch", "seed"):
            continue
        value = options.get(key)
        if key in ("caption", "lyrics", "score"):
            # ACE strips only edge whitespace; keep the unmodified approved file in the project.
            value = p._clean(value, empty=True).strip()
            requested = requested.strip()
        elif key == "timesignature":
            value, requested = str(value), str(requested)
        require(value == requested and isinstance(value,bool) == isinstance(requested,bool),
                "identity", f"Session differs from approved ACE input: {key}.")
    seed = options.get("seed")
    require(type(seed) is int and payload["seed"] <= seed < payload["seed"] + payload["batch"],
            "identity", "Unexpected seed for this local batch.")
    return row


def _batch(root, bid):
    batch = p._find(p._load(root)["batches"], bid)
    require(p._is_local(batch.get("context")), "context", "Not a local ACE batch.")
    return batch


def _ids(values, count):
    require(isinstance(values,list) and len(values) == count
            and len({session_id(i) for i in values}) == count, "identity", "Incomplete local receipt.")
    return values


def submit(root, bid, library_root=None):
    root = p._root(root)
    batch = _batch(root,bid)
    check = p.check_generation(root,bid,library_root)
    workspace(root,workspace_id=batch["context"]["workspace_id"])
    info = health()
    require(info["readiness"] == "ready" and not info["busy"], "ace_busy", "ACE must be ready and idle.")
    # Only the process that durably claimed prepared -> uncertain may perform the single POST.
    with p._reference_guard(root,library_root,bid) as ref, p._edit(root) as state:
        row = p._find(state["batches"],bid)
        require(row == batch and row.get("reference_id") == ref and check["context"] == row["context"],
                "changed", "Batch changed during validation.")
        p._generation_ready(root,state,row)
        payload = p._ace_payload(root,row)
        row["submission_status"] = "uncertain"
        row["ace_request_sha256"] = p._io.content_hash(payload)
        p._append_evidence(row,"uncertain","Local ACE generation claimed. Reconcile this batch; do not resubmit.")
    result = api("sessions",payload)
    ids = _ids(result.get("batch"), payload["batch"])
    require(result.get("id") in ids, "identity", "Missing primary ACE session.")
    with p._edit(root) as state:
        row = p._find(state["batches"],bid)
        require(row["submission_status"] == "uncertain" and not row.get("ace_receipt")
                and row.get("ace_request_sha256") == p._io.content_hash(payload),
                "changed", "Request changed after submission; reconcile without resubmitting.")
        row["ace_receipt"] = ids
    return sync(root,bid)


def sync(root, bid, song_ids=None):
    """GET only: preserve uncertainty until every identity, seed and input agrees."""
    root = p._root(root)
    previous = _batch(root,bid)
    require(previous["submission_status"] in ("uncertain","submitted"),
            "state", "Cannot reconcile an unstarted batch.")
    payload = p._ace_payload(root,previous)
    require(previous.get("ace_request_sha256") == p._io.content_hash(payload),
            "integrity", "Input differs from the original local request.")
    received = previous.get("ace_receipt") or previous["song_ids"]
    ids = _ids(song_ids or received,payload["batch"])
    require(not received or set(ids) == set(received), "identity", "Different ACE receipt.")
    identity()
    tracks = sorted((_matching(sid,payload) for sid in ids), key=lambda r:r["options"]["seed"])
    require([r["options"]["seed"] for r in tracks] == list(range(payload["seed"],payload["seed"]+len(ids))),
            "identity", "Missing or duplicated seed; verify the original receipt.")
    ordered = [r["id"] for r in tracks]
    labels = dict(zip("AB",ordered))
    if previous["submission_status"] == "uncertain":
        with p._edit(root) as state:
            row = p._find(state["batches"],bid)
            require(row == previous and not any(set(ordered).intersection(b["song_ids"]) for b in state["batches"]),
                    "identity", "Batch changed or a song is already registered.")
            row.update(submission_status="submitted",song_ids=ordered,variants=labels,
                       workspace_verified=True,ace_receipt=ids)
            p._append_evidence(row,"submitted","ACE local session IDs, seeds, inputs and workspace verified.")
    else:
        require(previous["variants"] == labels, "identity", "Stored labels conflict with ACE.")
    return dict(batch_id=bid, workspace_id=payload["workspace"], variants=labels,
                sessions=[dict(id=r["id"],status=r["status"],seed=r["options"]["seed"]) for r in tracks])


def resolve_absent(root, bid, evidence_file, *, confirmed):
    """Close a lost-receipt claim only after manual confirmation AND an idle workspace check."""
    root = p._root(root)
    previous = _batch(root, bid)
    require(confirmed and previous["submission_status"] == "uncertain" and not previous.get("ace_receipt"),
            "state", "Requires explicit confirmation of no submission and no existing receipt.")
    evidence = p._text(evidence_file).strip()
    require(0 < len(evidence) <= 1000, "evidence", "Supply brief redacted evidence, not a raw log.")
    payload = p._ace_payload(root, previous)
    require(previous.get("ace_request_sha256") == p._io.content_hash(payload), "integrity", "Request changed.")
    info = health()
    require(info["readiness"] == "ready" and not info["busy"], "ace_busy", "Check only when ready and idle.")
    ws = payload["workspace"]
    workspace(root, workspace_id=ws)
    seen = set()
    for _ in range(100):
        page = songs(ws, len(seen))
        for item in page["sessions"]:
            require(item["id"] not in seen and type(item["seed"]) is int, "identity",
                    "Incomplete or changing list; keep this batch unresolved.")
            require(item["seed"] not in range(payload["seed"], payload["seed"] + payload["batch"]),
                    "identity", "Possible session found. Inspect the original submission and sync.")
            seen.add(item["id"])
        if not page["more"]:
            break
        require(page["sessions"], "ace_response", "Cannot check all entries.")
    else:
        raise Error("ace_response", "Too many entries; cannot establish absence.")
    with p._edit(root) as state:
        row = p._find(state["batches"], bid)
        require(row == previous and not row.get("ace_receipt"), "changed", "Reconcile the updated claim.")
        row["submission_status"] = "not_submitted"
        p._append_evidence(row, "not_submitted", evidence)
    return dict(batch_id=bid, status="not_submitted")


def _score(sid):
    # /score may invoke a separate transcription model. Only replay the native score events.
    since, text = 0, None
    for _ in range(64):
        page = api(f"sessions/{sid}/events?since={since}")
        events = page.get("events")
        require(isinstance(events,list) and events, "score", "No complete native score in this session.")
        for e in events:
            require(isinstance(e,dict) and e.get("id") == sid and type(e.get("seq")) is int and e["seq"] > since,
                    "score", "Invalid local score event stream.")
            since = e["seq"]
            if e.get("event") == "abc_final":
                return p._ace_score(e.get("text"))
            if e.get("event") == "abc":
                text = e.get("text")
            if e.get("event") == "stage_end" and e.get("stage") == "abc" and e.get("reason") in ("given","stop"):
                return p._ace_score(text)
    raise Error("score","No complete native score within the local limit.")


def _save_score(root, bid, sid, text):
    with p._edit(root) as state:
        batch = p._find(state["batches"],bid)
        require(p._is_local(batch.get("context")) and sid in batch["song_ids"],"identity","Wrong score batch.")
        records = batch.setdefault("scores",{})
        relative = f"batches/{bid}/{sid}.abc"
        target = p._path(root,relative)
        if sid in records:
            p._verify(root,records[sid])
        if not target.exists():
            p._write_new(root,relative,text)
        require(p._text(target) == text, "integrity", "Different existing score; preserving file.")
        records[sid] = dict(path=relative,sha256=p._digest(target))
        return records[sid]


def export(root, bid, sid, formats):
    root = p._root(root)
    batch = _batch(root,bid)
    session_id(sid)
    require(batch["submission_status"] == "submitted" and sid in batch["song_ids"]
            and batch.get("workspace_verified"), "identity", "Use an observed song in this ACE batch.")
    require(formats and set(formats) <= {"abc","mp3","wav"}, "formats", "Choose ABC, MP3 or WAV.")
    payload = p._ace_payload(root,batch)
    require(batch.get("ace_request_sha256") == p._io.content_hash(payload), "integrity", "Request changed.")
    require(payload["music"] or set(formats) == {"abc"}, "formats", "Score-only sessions have no audio.")
    identity()
    row = _matching(sid,payload)
    require(row["options"]["seed"] == payload["seed"]+batch["song_ids"].index(sid),
            "identity","Song differs from the recorded take.")
    require(row["status"] == "complete", "ace_pending", "Only completed local songs may be exported.")
    files = {}
    for ext in dict.fromkeys(formats):
        if ext == "abc":
            score = _score(sid)
            require("score" not in payload or score == payload["score"],"score","Returned score changed.")
            files[ext] = dict(_save_score(root,bid,sid,score), score_check=p._score_check(score, payload))
        else:
            folder = p._path(root,f"batches/{bid}")
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                source = Path(tmp)/("export."+ext)
                with source.open("xb") as stream:
                    api(f"sessions/{sid}/{ext}",destination=stream)
                files[ext] = p.add_candidate(root,bid,sid,source,"ace-local://sessions/"+sid)
    return dict(song_id=sid,files=files)


def main(argv=None):
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,"reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = p._Parser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    descriptions = {
        "health": "Read local service and queue status without starting a job.",
        "workspace": "Find the exact project workspace; creation requires --project and --create.",
        "list": "Inspect a workspace page without lyric-derived titles by default.",
        "show": "Read one session; text, score display and saving are opt-in.",
        "submit": "Claim and send one approved prepared batch, never retry.",
        "sync": "Reconcile the original batch without sending a create request.",
        "resolve-absent": "Close an unsubmitted lost-receipt claim only after explicit human verification.",
        "export": "Save selected formats from a verified completed session.",
    }
    for name, description in descriptions.items():
        cmd = commands.add_parser(name, allow_abbrev=False, help=description, description=description)
        if name in ("submit","sync","export","resolve-absent"):
            cmd.add_argument("--project",type=Path,required=True)
            cmd.add_argument("--batch-id",type=str,required=True)
        if name in ("workspace","list","show"):
            cmd.add_argument("--workspace-id",required=name != "workspace")
        if name == "workspace":
            group = cmd.add_mutually_exclusive_group(required=True)
            group.add_argument("--project",type=Path)
            group.add_argument("--name")
            cmd.add_argument("--create",action="store_true")
        if name == "show":
            cmd.add_argument("--song-id",required=True)
            cmd.add_argument("--score",action="store_true",help="Display native ABC text.")
            cmd.add_argument("--include-text",action="store_true",help="Display title, caption and lyrics.")
            cmd.add_argument("--save-score-in",type=Path,metavar="PROJECT",help="Save ABC in the matching project.")
        if name == "list":
            cmd.add_argument("--offset",type=int,default=0)
            cmd.add_argument("--titles",action="store_true",help="Titles may reveal the first lyric line.")
        if name == "resolve-absent":
            cmd.add_argument("--evidence-file",type=Path,required=True)
            cmd.add_argument("--confirm-not-submitted",action="store_true",required=True)
        if name == "submit":
            cmd.add_argument("--library",type=Path)
        if name == "sync":
            cmd.add_argument("--song-id",action="append")
        if name == "export":
            cmd.add_argument("--song-id",required=True)
            cmd.add_argument("--formats",nargs="+",choices=["mp3","wav","abc"],required=True)
    try:
        args = parser.parse_args(argv)
        actions = {
            "health":health,
            "workspace":lambda:workspace(args.project,create=args.create,workspace_id=args.workspace_id,name=args.name),
            "show":lambda:show(args.workspace_id,args.song_id,score=args.score,include_text=args.include_text,
                               save_score_in=args.save_score_in),
            "list":lambda:songs(args.workspace_id,args.offset,titles=args.titles),
            "resolve-absent":lambda:resolve_absent(args.project,args.batch_id,args.evidence_file,
                                                   confirmed=args.confirm_not_submitted),
            "submit":lambda:submit(args.project,args.batch_id,args.library),
            "sync":lambda:sync(args.project,args.batch_id,args.song_id),
            "export":lambda:export(args.project,args.batch_id,args.song_id,args.formats),
        }
        print(json.dumps(actions[args.command](),ensure_ascii=False))
        return 0
    except Error as exc:
        error = dict(error=exc.code,message=str(exc))
    except (OSError, UnicodeError, ValueError, http.client.HTTPException):
        error = dict(error="ace_io",message="Local I/O failed. Inspect project status before any further action.")
    if getattr(locals().get("args"),"command",None) == "submit":
        error["next"] = "Check project status. If uncertain use sync; never automatically resubmit."
    print(json.dumps(error,ensure_ascii=False),file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
