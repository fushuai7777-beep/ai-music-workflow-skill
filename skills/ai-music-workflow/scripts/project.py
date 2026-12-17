"""Local project records. No network, model, or browser dependencies."""

from __future__ import annotations

import argparse
import hashlib
import secrets
from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import re
import shutil
import sys
from typing import Any
from urllib.parse import urlsplit
import wave


SKILL_ROOT = Path(__file__).resolve().parents[1]
def _sibling(name):
    import importlib.util
    module_name = "_ai_music_" + name
    path = Path(__file__).resolve().with_name(name + ".py")
    cached = sys.modules.get(module_name)
    if cached is not None and Path(cached.__file__).resolve() == path:
        return cached
    spec = importlib.util.spec_from_file_location(module_name, path)
    result = importlib.util.module_from_spec(spec)
    # Fixed sibling code only; never write runtime caches into the installed Skill.
    exec(compile(path.read_bytes(), str(path), "exec"), result.__dict__)
    sys.modules[module_name] = result
    return result


_io = _sibling("record_io")
ProjectError = _io.RecordError
MAX_TEXT_BYTES = _io.MAX_TEXT_BYTES
SECRET = _io.SECRET
_require, _now, _id = _io.require, _io.now, _io.new_id
_clean, _text, _json = _io.clean, _io.read_text, _io.read_json
_path, _digest = _io.inside, _io.digest
_atomic_move, _write_new = _io.atomic_move, _io.write_new


def _root(root: Path) -> Path:
    root = _io.root(root)
    _require(not root.is_relative_to(SKILL_ROOT), "path", "Project must be outside the Skill directory.")
    _require(not any((parent / "library.json").exists() for parent in (root, *root.parents)),
             "path", "Project must be outside the producer library.")
    return root


def _load(root: Path) -> dict[str, Any]:
    data = _json(_path(root, "project.json"))
    _require(type(data.get("schema_version")) is int and data["schema_version"] == 1,
             "schema", "Unsupported project schema.")
    for name in ("lyrics", "batches", "candidates", "reviews", "final_selection", "archives"):
        _require(isinstance(data.get(name), list), "schema", "Invalid project collection.")
    _fields(data, dict(project_id=str, title=str, created_at=str, updated_at=str))
    _path(root, data.get("brief_path"))
    fields = {
        "lyrics": dict(path=str, sha256=str, approval=(dict, type(None))),
        "batches": dict(lyrics_id=(str, type(None)), package_path=str, package_sha256=str,
                        authorization=dict, submission_status=str, song_ids=list, evidence=list),
        "candidates": dict(batch_id=str, song_id=str, source_page=str, path=str, sha256=str, media_check=dict),
        "archives": dict(path=str, manifest_sha256=str, selected_ids=list, created_at=str),
    }
    for collection, required in fields.items():
        identities = set()
        for row in data[collection]:
            _fields(row, dict(id=str, **required))
            _require(row["id"] not in identities, "schema", "Duplicate project identity.")
            identities.add(row["id"])
            _path(root, row["package_path"] if collection == "batches" else row["path"])
    for lyric in data["lyrics"]:
        if lyric["approval"] is not None:
            _fields(lyric["approval"], dict(text=str, sha256=str, at=str))
        for role, suffix in (("display", ".display.txt"), ("pronunciation", ".cues.json")):
            if role in lyric:
                _fields(lyric[role], dict(path=str, sha256=str))
                _require(lyric[role]["path"] == f"lyrics/{lyric['id']}{suffix}", "integrity", "Invalid lyric role path.")
    _require(isinstance(data.get("listening", []), list), "schema", "Invalid listening records.")
    for item in data.get("listening", []):
        _fields(item, dict(id=str, song_id=str, path=str, batch_id=str, sha256=str, at=str,
                           checklist_path=str, checklist_sha256=str))
        _identities([item["id"],item["song_id"]])
        _require(item["path"] == f"listening/{item['id']}.json"
                 and item["checklist_path"] == f"listening/{item['id']}.md", "integrity", "Invalid review path.")
    deliveries = data.get("deliveries", [])
    _require(isinstance(deliveries,list) and isinstance(data.get("split_pending",{}),dict),
             "schema", "Invalid delivery records.")
    tracked = set()
    for item in deliveries:
        _fields(item, dict(id=str, archive_id=str, path=str, created_at=str, sha256=str, request_hash=str,
                           song_ids=list, events=list, events_sha256=str))
        _identities(item["song_ids"])
        _identities([item["id"]])
        _require(item["path"] == f"delivery/{item['id']}" and item["archive_id"] not in tracked
                 and any(a["id"] == item["archive_id"] for a in data["archives"]),
                 "schema","Duplicate delivery or unknown archive.")
        tracked.add(item["archive_id"])
    for batch in data["batches"]:
        _require(batch["submission_status"] in ("prepared", "uncertain", "submitted", "not_submitted"),
                 "schema", "Unknown submission state; generation is blocked.")
        _identities(batch["song_ids"])
        if "context" in batch:
            _require(_context(batch["context"]) == batch["context"]
                     and batch.get("context_sha256") == _io.content_hash(batch["context"]),
                     "integrity", "Generation context changed after preparation.")
        if "variants" in batch:
            _require(batch["variants"] == _labels(batch["variants"], batch["song_ids"]),
                     "identity", "Non-canonical variant labels.")
        if "workspace_verified" in batch:
            _require(batch["workspace_verified"] is True and "context" in batch and batch["song_ids"],
                     "schema", "Workspace verification requires an observed result.")
        _require(bool(batch["song_ids"]) == (batch["submission_status"] == "submitted"),
                 "schema", "Song identities do not match submission state.")
        if _is_local(batch.get("context")):
            _check_ace_records(batch)
        _fields(batch["authorization"], dict(approval=str, max_generation_clicks=int))
        _require(type(batch["authorization"]["max_generation_clicks"]) is int
                 and batch["authorization"]["max_generation_clicks"] == 1,
                 "schema", "Invalid stored generation scope.")
        for evidence in batch["evidence"]:
            _fields(evidence, dict(at=str, status=str, text=str))
    _identities(data["final_selection"])
    _formats(data.get("required_formats", []))
    for row in data["reviews"]:
        _fields(row, dict(at=str, notes=str, rejected_ids=list))
        _identities(row["rejected_ids"])
        if "selected_ids" in row:
            _identities(row["selected_ids"])
        if "identity_confirmations" in row:
            _confirmations(data, row["identity_confirmations"], row.get("selected_ids", []))
    for row in data["archives"]:
        _identities(row["selected_ids"])
    references = data.get("references", [])
    _require(isinstance(references, list), "schema", "Invalid reference collection.")
    seen = set()
    for row in references:
        _fields(row, dict(id=str, path=str, sha256=str))
        _identities([row["id"]])
        _require(row["id"] not in seen and row["path"] == f"references/{row['id']}.json",
                 "schema", "Duplicate reference identity or invalid path.")
        seen.add(row["id"])
        _path(root, row["path"])
    for ref_id in [data.get("active_reference_id")] + [b.get("reference_id") for b in data["batches"]]:
        _require(ref_id is None or (isinstance(ref_id, str) and ref_id in seen),
                 "schema", "Reference identity is not tracked by this project.")
    events = data.get("reference_events", [])
    _require(isinstance(events, list), "schema", "Invalid reference event collection.")
    for event in events:
        _fields(event, dict(at=str, action=str, reason=str))
        _require(set(event) == {"at", "action", "reason", "reference_id"} and event["action"] == "clear",
                 "schema", "Invalid reference event fields.")
        ref_id = event["reference_id"]
        _require(ref_id is None or (isinstance(ref_id, str) and ref_id in seen),
                 "schema", "Unknown reference in project history.")
    return data


def _fields(row: Any, fields: dict) -> None:
    _require(isinstance(row, dict) and all(key in row and isinstance(row[key], kind)
             and (not isinstance(row[key], str) or bool(row[key].strip())) for key, kind in fields.items()),
             "schema", "Missing or invalid project record fields.")


def _identities(values: Any) -> None:
    _require(isinstance(values, list) and all(isinstance(value, str)
             and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value) for value in values),
             "schema", "Invalid project identity list.")


def _formats(values: Any) -> list[str]:
    _require(isinstance(values, list) and all(value in ("mp3", "wav") for value in values),
             "formats", "Required formats must be a list containing mp3 and/or wav.")
    return sorted(set(values))


def _missing_formats(state: dict[str, Any]) -> dict[str, list[str]]:
    selected = [_find(state["candidates"], identity) for identity in state["final_selection"]]
    missing = {}
    for song_id in {row["song_id"] for row in selected}:
        present = {Path(row["path"]).suffix.lower()[1:] for row in selected if row["song_id"] == song_id}
        needed = sorted(set(state.get("required_formats", [])) - present)
        if needed:
            missing[song_id] = needed
    return missing


def _save(root: Path, data: dict[str, Any]) -> None:
    data["updated_at"] = _now()
    _io.atomic_json(root, "project.json", data)


@contextmanager
def _project_lock(root: Path):
    lock = _path(root, ".skill-project.lock")
    token = _id()
    try:
        with lock.open("x", encoding="ascii") as handle:
            handle.write(token)
    except FileExistsError as exc:
        raise ProjectError("locked", "Project is locked; verify the existing writer before recovery.") from exc
    try:
        yield
    except OSError as exc:
        raise ProjectError("io", "File operation failed; project completion was not recorded.") from exc
    finally:
        if lock.exists() and lock.read_text(encoding="ascii") == token:
            lock.unlink()


@contextmanager
def _edit(root: Path, initial: dict[str, Any] | None = None):
    with _project_lock(root):
        data = _load(root) if initial is None else initial
        yield data
        _save(root, data)





def _find(rows: list[dict[str, Any]], identity: str) -> dict[str, Any]:
    matches = [row for row in rows if row["id"] == identity]
    _require(len(matches) == 1, "identity", "Record not found or ambiguous.")
    return matches[0]


def _verify(root: Path, row: dict[str, Any], field: str = "path", hash_field: str = "sha256") -> Path:
    path = _path(root, row.get(field))
    _require(path.is_file() and _digest(path) == row.get(hash_field),
             "integrity", "Referenced file is missing or changed; restore or create a new version.")
    return path


def init_project(root: Path, title: str, brief_file: Path) -> dict[str, Any]:
    root = _root(root)
    title, brief = _clean(title), _text(brief_file)
    _require(not root.exists() or (root.is_dir() and not any(root.iterdir())),
             "exists", "Project directory must be new or empty.")
    root.mkdir(parents=True, exist_ok=True)
    state = dict(schema_version=1, project_id=_id(), title=title, created_at=_now(),
                 updated_at=_now(), brief_path="brief.md", lyrics=[], batches=[],
                 candidates=[], reviews=[], final_selection=[], archives=[])
    with _edit(root, state):
        _write_new(root, "brief.md", brief)
    return state


def _lyric_roles(root, row, check_approval=True):
    sung = _text(_verify(root, row))
    if check_approval:
        approval = row.get("approval")
        _require(approval and approval.get("sha256") == row["sha256"], "approval", "Select approved lyrics.")
        for key in ("display", "pronunciation"):
            _require(approval.get(key+"_sha256") == row.get(key,{}).get("sha256"),
                     "approval", "Lyric roles differ from the approved pair.")
    display = _text(_verify(root, row["display"])) if "display" in row else None
    cue = _json(_verify(root, row["pronunciation"])) if "pronunciation" in row else {"items":[]}
    return sung, display, cue


def add_lyrics(root: Path, source_file: Path, *, display_file=None, pronunciation_file=None) -> dict[str, Any]:
    root, content = _root(root), _text(source_file)
    display = _text(display_file) if display_file is not None else None
    cue = _json(pronunciation_file) if pronunciation_file is not None else {"items":[]}
    if display is not None or pronunciation_file is not None:
        _sibling("song_review").pair(content, display, cue)
    with _edit(root) as state:
        identity = _id()
        relative = f"lyrics/{identity}.txt"
        path = _write_new(root, relative, content)
        row = dict(id=identity, path=relative, sha256=_digest(path), approval=None)
        if display is not None:
            relative = f"lyrics/{identity}.display.txt"
            row["display"] = dict(path=relative, sha256=_digest(_write_new(root, relative, display)))
        if pronunciation_file is not None:
            relative = f"lyrics/{identity}.cues.json"
            path = _write_new(root, relative, json.dumps(cue, ensure_ascii=False, indent=2) + "\n")
            row["pronunciation"] = dict(path=relative, sha256=_digest(path))
        state["lyrics"].append(row)
    return row


def approve_lyrics(root: Path, lyrics_id: str, approval_file: Path) -> dict[str, Any]:
    root, approval = _root(root), _text(approval_file)
    with _edit(root) as state:
        row = _find(state["lyrics"], lyrics_id)
        _lyric_roles(root, row, check_approval=False)
        row["approval"] = dict(text=approval, sha256=row["sha256"], at=_now())
        for key in ("display", "pronunciation"):
            if key in row:
                row["approval"][key+"_sha256"] = row[key]["sha256"]
    return row


def _is_local(context):
    return isinstance(context, dict) and context.get("platform") == "ace_local"


def _only_score(batch):
    ctx = batch.get("context")
    return _is_local(ctx) and ctx["operation"] == "score_only"


def _ace_workspace(state):
    prior = {b["context"]["workspace_id"] for b in state["batches"]
             if _is_local(b.get("context")) and b["submission_status"] != "not_submitted"}
    _require(len(prior) <= 1, "workspace", "Conflicting ACE project workspaces; check the original batches.")
    return next(iter(prior), None)


def _ace_context(data):
    score = data.get("operation") == "score"
    _require(set(data) == ({"platform", "workspace_id", "operation", "controls"} |
                           ({"score_sha256"} if score else set()))
             and data["operation"] in ("compose", "score", "score_only")
             and isinstance(data["workspace_id"], str) and re.fullmatch("[0-9a-f]{12}", data["workspace_id"]),
             "context", "Use a dedicated ACE local workspace and a supported local operation.")
    if score:
        _require(isinstance(data["score_sha256"], str) and re.fullmatch("[0-9a-f]{64}", data["score_sha256"]),
                 "context", "Missing approved ABC score digest.")
    c = data["controls"]
    _require(isinstance(c, dict) and set(c) <= {"duration", "max_duration", "seed", "bpm",
                                               "keyscale", "timesignature", "batch"}
             and type(c.get("seed")) is int and 0 <= c["seed"] <= 2147483646
             and type(c.get("batch", 1)) is int and c.get("batch", 1) in (1, 2),
             "context", "Specify a fixed seed and one or two local takes.")
    for k, limit in (("duration", 600), ("max_duration", 600), ("bpm", 300)):
        if k in c:
            _require(type(c[k]) in (int, float) and 1 <= c[k] <= limit, "context", "Invalid ACE timing.")
    _require(c.get("duration", 1) <= c.get("max_duration", 600)
             and type(c.get("timesignature", 4)) is int and 2 <= c.get("timesignature", 4) <= 12,
             "context", "Check the target duration, limit and beats per bar.")
    if "keyscale" in c:
        _require(isinstance(c["keyscale"], str) and re.fullmatch(r"[A-G][#b♭]? (major|minor)", c["keyscale"]),
                 "context", "Use a key such as D minor.")
    return data


def _ace_score(text):
    score = _clean(text).strip()
    _require(len(score.encode("utf-8")) <= 65536 and re.search(r"(?m)^K:\s*\S+", score)
             and score.endswith("|") and "\x00" not in score,
             "score", "Expected a complete UTF-8 ABC score with a key and final bar line.")
    return score


def _score_check(score, controls):
    """Compare the ABC header with intent, not measured audio or a server echo."""
    header = {}
    for line in score.splitlines():
        field = line.partition("%")[0].strip()
        meter = re.fullmatch(r"M:\s*(\d{1,2})/[1-9]\d?", field)
        if meter:
            header["timesignature"] = int(meter[1])
        tempo = re.fullmatch(r"Q:\s*(?:(\d{1,2})/([1-9]\d?)\s*=\s*)?(\d{1,4}(?:\.\d{1,4})?)", field)
        if tempo:
            header["bpm"] = round(float(tempo[3]) * 4 * int(tempo[1] or 1) / int(tempo[2] or 4), 4)
        if field.startswith("K:"):
            key = re.fullmatch(r"K:\s*([A-G][#b♭]?)\s*(m|min|minor|maj|major)?", field)
            if key:
                mode = "minor" if key[2] in ("m", "min", "minor") else "major"
                header["keyscale"] = key[1].replace("♭", "b") + " " + mode
            break
    mismatches, missing = [], []
    for k in ("bpm", "timesignature", "keyscale"):
        if k not in controls:
            continue
        if k not in header:
            missing.append(k)
        elif (float(header[k]) != float(controls[k]) if k != "keyscale"
              else header[k] != str(controls[k]).replace("♭", "b")):
            mismatches.append(k)
    return dict(header=header, mismatches=mismatches, missing=missing)


def _score_input(root, batch):
    context = batch.get("context")
    if _is_local(context) and context["operation"] == "score":
        return _verify(root, dict(path=f"batches/{batch['id']}/input.abc", sha256=context["score_sha256"]))


def _ace_payload(root, batch):
    context = batch.get("context")
    _require(_is_local(context), "context", "This is not a local ACE batch.")
    package = _json(_verify(root, batch, "package_path", "package_sha256"))
    caption, lyrics = _clean(package["style"]), _clean(package["lyrics"], empty=True)
    _require(len(caption) + len(lyrics) <= 4096, "size", "ACE caption and lyrics exceed 4096 characters.")
    payload = dict(caption=caption, lyrics=lyrics, workspace=context["workspace_id"],
                   abc=True, music=context["operation"] != "score_only", streaming=False,
                   concurrency=1, **context["controls"])
    payload.setdefault("batch", 1)
    path = _score_input(root, batch)
    if path:
        payload["score"] = _ace_score(_text(path))
    return payload


def _check_ace_records(batch):
    expected = batch["context"]["controls"].get("batch", 1)
    ids = batch["song_ids"]
    if ids:
        _require(batch.get("workspace_verified") and len(ids) == len(set(ids)) == expected
                 and all(re.fullmatch("[0-9a-f]{32}", sid) for sid in ids)
                 and batch.get("variants") == dict(zip("AB", ids)),
                 "identity", "Incomplete or conflicting ACE identities.")
    status = batch["submission_status"]
    receipt = batch.get("ace_receipt")
    if status in ("uncertain", "submitted"):
        _require(isinstance(batch.get("ace_request_sha256"), str)
                 and re.fullmatch("[0-9a-f]{64}", batch["ace_request_sha256"]),
                 "integrity", "Missing claim for a local ACE batch.")
    if receipt is not None or ids:
        _identities(receipt)
        _require(status in ("uncertain", "submitted") and len(receipt) == len(set(receipt)) == expected
                 and all(re.fullmatch("[0-9a-f]{32}", sid) for sid in receipt)
                 and (not ids or set(receipt) == set(ids)),
                 "identity", "Inconsistent ACE receipt.")
    _require(isinstance(batch.get("scores", {}), dict), "schema", "Invalid local score index.")
    for sid, record in batch.get("scores", {}).items():
        _fields(record, dict(path=str, sha256=str))
        _require(sid in ids and record["path"] == f"batches/{batch['id']}/{sid}.abc",
                 "integrity", "Unexpected local output score.")


def _context(data):
    if _is_local(data):
        return _ace_context(data)
    keys = {"platform", "workspace_id", "operation", "source_id", "voice_id", "controls"}
    _require(isinstance(data, dict) and set(data) <= keys and data.get("platform") == "suno"
             and data.get("operation") in ("custom", "cover", "extend", "add_vocals", "add_instrumental")
             and "workspace_id" in data, "context", "Expected a Suno work area and an explicit operation.")
    _identities([data[k] for k in ("workspace_id", "source_id", "voice_id") if k in data])
    _require(("source_id" in data) == (data["operation"] != "custom"),
             "context", "Non-Custom requests require a source; Custom must not carry a source.")
    controls = data.get("controls", {})
    _require(isinstance(controls, dict) and set(controls) <= {"audio_influence", "style_influence", "weirdness"}
             and all(type(v) in (float, int) and 0 <= v <= 1 for v in controls.values()),
             "context", "Use 0-1 fractions for the specified sliders only.")
    return data


def _labels(values, ids):
    _require(isinstance(values, dict) and ids and len(values) == len(ids)
             and all(isinstance(k, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,24}", k)
                     and isinstance(v, str) for k, v in values.items())
             and len({k.upper() for k in values}) == len(ids) and set(values.values()) == set(ids),
             "identity", "Variant labels must uniquely cover this batch's observed IDs.")
    return {k.upper(): v for k, v in values.items()}


def _bind_observation(row, obs):
    if "variants" in obs:
        _require(row.get("variants", obs["variants"]) == obs["variants"],
                 "identity", "Variant labels conflict with the existing receipt.")
        row["variants"] = obs["variants"]
    if "workspace_id" in obs:
        _require(row.get("context", {}).get("workspace_id") == obs["workspace_id"],
                 "identity", "Observed workspace differs from the approved batch.")
        row["workspace_verified"] = True


def _receipt_labels(batch, receipt_file):
    receipt = _json(receipt_file)
    _require(receipt.get("batch_id") == batch["id"], "identity", "Receipt belongs to a different batch.")
    arrays = [receipt[k] for k in ("clips","songs","results") if receipt.get(k)]
    _require(len(arrays) == 1 and isinstance(arrays[0],list) and len(arrays[0]) == len(batch["song_ids"]),
             "identity", "Expected one complete set of labelled songs.")
    labels = {}
    for clip in arrays[0]:
        _require(isinstance(clip,dict), "identity", "Invalid song evidence.")
        variants = [clip[k] for k in ("version","label") if clip.get(k)]
        ids = [clip[k] for k in ("id","song_id") if clip.get(k)]
        _require(variants and ids and all(isinstance(v,str) for v in variants+ids)
                 and len(set(variants)) == len(set(ids)) == 1, "identity", "Conflicting label or song ID.")
        labels[variants[0]] = ids[0]
    result = _labels(labels, batch["song_ids"])
    _require(batch.get("variants",result) == result, "identity", "Receipt disagrees with recorded labels.")
    return result


def resolve_version(root, batch_id, label, receipt_file=None):
    state = _load(_root(root))
    batch = _find(state["batches"], batch_id)
    labels = _receipt_labels(batch, receipt_file) if receipt_file else batch.get("variants", {})
    song = labels.get(_clean(label).strip().upper())
    _require(song and sum(song in b["song_ids"] for b in state["batches"]) == 1,
             "identity", "No unique evidenced label in this batch; check the original receipt.")
    return dict(batch_id=batch_id, song_id=song, label=label.upper(), context=batch.get("context"),
                workspace_verified=batch.get("workspace_verified", False),
                candidate_ids=[c["id"] for c in state["candidates"] if c["batch_id"] == batch_id and c["song_id"] == song])


def prepare_batch(root: Path, package_file: Path, authorization_file: Path, *, library_root=None,
                  context_file=None, from_approved=False, score_file=None) -> dict[str, Any]:
    return _create_batch(root, package_file, authorization_file, library_root=library_root,
                         context_file=context_file, from_approved=from_approved, score_file=score_file)


def import_existing_batch(root: Path, package_file: Path, authorization_file: Path,
                          observation_file: Path, *, context_file=None) -> dict[str, Any]:
    observation = _observation(observation_file)
    _require(observation["status"] == "submitted", "observation", "Import requires an already observed result.")
    return _create_batch(root, package_file, authorization_file, observation, context_file=context_file)


def _create_batch(root: Path, package_file: Path, authorization_file: Path,
                  observation: dict[str, Any] | None = None, *, library_root=None, context_file=None,
                  from_approved=False, score_file=None) -> dict[str, Any]:
    root, package, authorization = _root(root), _json(package_file), _json(authorization_file)
    context = _json(context_file) if context_file is not None else None
    local = _is_local(context)
    _require(not (local and observation), "context", "Reconcile local sessions with ace_local.py sync.")
    _require((score_file is not None) == (local and context.get("operation") == "score"),
             "score", "Only the ACE score operation requires --score-file.")
    if local:
        _require("score_sha256" not in context and isinstance(context.get("controls", {}), dict),
                 "context", "Specify local controls; the score digest is computed from the file.")
        context.setdefault("controls", {}).setdefault("seed", secrets.randbelow(2147483647))
        if score_file is not None:
            score = _ace_score(_text(score_file))
            context["score_sha256"] = hashlib.sha256(score.encode("utf-8")).hexdigest()
    if context is not None:
        context = _context(context)
    if score_file is not None:
        conflicts = _score_check(score, context["controls"])["mismatches"]
        _require(not conflicts, "score", "ABC header conflicts with controls: " + ", ".join(conflicts))
    if from_approved:
        _require("lyrics" not in package and package.get("instrumental") is False, "package",
                 "With --from-approved supply a vocal package without the lyrics field.")
        package["lyrics"] = ""
    _require(set(package) == {"title", "style", "lyrics_id", "lyrics", "instrumental"},
             "package", "Unexpected or missing package fields.")
    package["title"], package["style"] = _clean(package["title"]), _clean(package["style"])
    package["lyrics"] = _clean(package["lyrics"], empty=True)
    _require(type(package["instrumental"]) is bool, "package", "Instrumental mode must be a boolean.")
    _require(set(authorization) == {"approval", "max_generation_clicks"},
             "authorization", "Expected approval and max_generation_clicks.")
    authorization["approval"] = _clean(authorization["approval"])
    _require(type(authorization["max_generation_clicks"]) is int
             and authorization["max_generation_clicks"] == 1,
             "authorization", "One explicitly approved generation click per batch.")
    guard = _reference_guard(root, library_root, local=local) if observation is None else nullcontext(None)
    with guard as reference_id, _edit(root) as state:
        if observation is None:
            _require(state.get("active_reference_id") == reference_id, "changed", "References changed; recheck before preparing.")
            _require(not any(b["submission_status"] in ("prepared", "uncertain") for b in state["batches"]),
                     "pending", "Resolve the existing prepared or uncertain batch before creating another.")
        if package["instrumental"]:
            _require(package["lyrics_id"] is None and package["lyrics"] == "",
                     "package", "Instrumental packages must have no lyrics or lyric reference.")
        else:
            lyric = _find(state["lyrics"], package["lyrics_id"])
            approved, _, _ = _lyric_roles(root, lyric)
            if from_approved:
                package["lyrics"] = approved
            _require(package["lyrics"] == approved, "package", "Lyrics differ from the approved version.")
        if observation is not None:
            overlaps = [b for b in state["batches"] if set(b["song_ids"]) & set(observation["song_ids"])]
            if overlaps:
                _require(len(overlaps) == 1, "identity", "Observed songs span existing batches.")
                existing = overlaps[0]
                _require(not _is_local(existing.get("context")), "identity", "Only sync may reconcile an ACE batch.")
                saved = _verify(root, existing, "package_path", "package_sha256")
                _require(set(existing["song_ids"]) == set(observation["song_ids"]) and _json(saved) == package
                         and (context is None or context == existing.get("context"))
                         and existing["authorization"] == authorization,
                         "identity", "Observed result conflicts with an existing batch.")
                _bind_observation(existing, observation)
                _append_evidence(existing, "submitted", observation["evidence"])
                return existing
        if local:
            _require(_ace_workspace(state) in (None, context["workspace_id"]), "workspace",
                     "Use the original ACE workspace for this project.")
            _require(package["title"] == state["title"], "context", "Use the approved local project title.")
            _require(len(package["lyrics"])+len(package["style"]) <= 4096,
                     "size", "ACE caption and lyrics exceed 4096 characters.")
        identity = _id()
        relative = f"batches/{identity}/package.json"
        if observation and "workspace_id" in observation:
            _require(context and context["workspace_id"] == observation["workspace_id"],
                     "identity", "Observed workspace differs from the supplied context.")
        if score_file is not None:
            _write_new(root, f"batches/{identity}/input.abc", score)
        path = _write_new(root, relative, json.dumps(package, ensure_ascii=False, indent=2) + "\n")
        row = dict(id=identity, lyrics_id=package["lyrics_id"], package_path=relative,
                   package_sha256=_digest(path), authorization=authorization,
                   submission_status="prepared", song_ids=[], evidence=[])
        if context is not None:
            row.update(context=context, context_sha256=_io.content_hash(context))
        if reference_id is not None:
            row["reference_id"] = reference_id
        if observation is not None:
            row.update(origin="existing_result", submission_status="submitted", song_ids=observation["song_ids"])
            _bind_observation(row, observation)
            _append_evidence(row, "submitted", observation["evidence"])
        state["batches"].append(row)
    return row


def _observation(observation_file: Path) -> dict[str, Any]:
    observation = _json(observation_file)
    _require(set(observation) - {"variants", "workspace_id"} == {"status", "song_ids", "evidence"},
             "observation", "Expected status, song_ids and evidence.")
    status = observation["status"]
    _require(status in ("uncertain", "submitted", "not_submitted"), "state", "Invalid submission status.")
    evidence = _clean(observation["evidence"])
    ids = observation["song_ids"]
    _require(isinstance(ids, list) and all(isinstance(s, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", s)
                                        for s in ids), "identity", "Invalid observed song identities.")
    ids = list(dict.fromkeys(ids))
    _require(bool(ids) if status == "submitted" else not ids,
             "observation", "Only submitted observations must include song identities.")
    result = dict(status=status, song_ids=ids, evidence=evidence)
    if "variants" in observation:
        result["variants"] = _labels(observation["variants"], ids)
    if "workspace_id" in observation:
        _require(status == "submitted", "identity", "Only submitted songs can have a verified workspace.")
        _identities([observation["workspace_id"]])
        result["workspace_id"] = observation["workspace_id"]
    return result


def _append_evidence(row: dict[str, Any], status: str, evidence: str) -> None:
    if not any(item["status"] == status and item["text"] == evidence for item in row["evidence"]):
        row["evidence"].append(dict(at=_now(), status=status, text=evidence))


def record_submission(root: Path, batch_id: str, observation_file: Path, *, library_root=None) -> dict[str, Any]:
    root, observation = _root(root), _observation(observation_file)
    status, ids, evidence = observation["status"], observation["song_ids"], observation["evidence"]
    prior = _find(_load(root)["batches"], batch_id)
    starting = status == "uncertain" and prior["submission_status"] == "prepared"
    guard = _reference_guard(root, library_root, batch_id) if starting else nullcontext(None)
    with guard as reference_id, _edit(root) as state:
        row = _find(state["batches"], batch_id)
        old = row["submission_status"]
        if _is_local(row.get("context")):
            _require(old == "prepared" and status == "not_submitted" and not row.get("ace_receipt"),
                     "state", "Only unstarted ACE batches may be cancelled here. Use ace_local.py to reconcile.")
        if ids:
            _require(not any(b["id"] != batch_id and set(b["song_ids"]).intersection(ids) for b in state["batches"]),
                     "identity", "Observed song already belongs to another batch; reconcile without resubmitting.")
        if old == status and set(row["song_ids"]) == set(ids):
            _bind_observation(row, observation)
            _append_evidence(row, status, evidence)
            return row
        allowed = {"prepared": {"uncertain", "not_submitted"},
                   "uncertain": {"submitted", "not_submitted"}, "submitted": set(), "not_submitted": set()}
        _require(status in allowed.get(old, set()), "state", "Submission cannot transition or be reopened.")
        if status == "uncertain":
            _verify(root, row, "package_path", "package_sha256")
            _require(row.get("reference_id") == reference_id, "changed", "Batch references changed; recheck before submitting.")
            _generation_ready(root, state, row)
        _bind_observation(row, observation)
        row["submission_status"], row["song_ids"] = status, ids
        _append_evidence(row, status, evidence)
    return row


def _snapshot(root, state, reference_id):
    row = _find(state.get("references", []), reference_id)
    data = _json(_verify(root, row))
    _fields(data, dict(id=str, created_at=str, selection=dict, permissions=list))
    _require(data["id"] == reference_id, "integrity", "Reference snapshot identity mismatch.")
    _sibling("library").selection_shape(data["selection"])
    return data


def attach_references(root, library_root, selection_file):
    root, selection = _root(root), _json(selection_file)
    library = _sibling("library")
    library.disjoint(root, library_root)
    relative = None
    try:
        with library.validated_selection(library_root, selection, "local") as verified, _edit(root) as state:
            identity = _id()
            relative = f"references/{identity}.json"
            data = dict(verified, id=identity, created_at=_now())
            path = _write_new(root, relative, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            row = dict(id=identity, path=relative, sha256=_digest(path))
            state.setdefault("references", []).append(row)
            state["active_reference_id"] = identity
    except (ProjectError, OSError) as exc:
        error = exc if isinstance(exc, ProjectError) else ProjectError("io", "Reference save failed; completion not recorded.")
        if relative is not None:
            try:
                if _path(root, relative).exists():
                    error.residual_paths.append(relative)
            except (ProjectError, OSError):
                pass
        if error is exc:
            raise
        raise error from exc
    return row


def clear_references(root, reason_file):
    root, reason = _root(root), _text(reason_file)
    with _edit(root) as state:
        previous = state.get("active_reference_id")
        state["active_reference_id"] = None
        state.setdefault("reference_events", []).append(dict(at=_now(), action="clear", reference_id=previous, reason=reason))
    return dict(active_reference_id=None, previous_reference_id=previous)


@contextmanager
def _reference_guard(root, library_root, batch_id=None, *, local=False):
    state = _load(root)
    if batch_id is None:
        ref_id = state.get("active_reference_id")
    else:
        batch = _find(state["batches"], batch_id)
        ref_id = batch.get("reference_id")
        local = _is_local(batch.get("context"))
    if ref_id is None:
        yield None
        return
    snapshot = _snapshot(root, state, ref_id)
    _require(library_root is not None, "library", "Current library path is required for referenced generation.")
    library = _sibling("library")
    library.disjoint(root, library_root)
    # Keep the library stable until the project record is checked and saved.
    with library.validated_selection(library_root, snapshot["selection"], "local" if local else "generation"):
        yield ref_id


def _generation_ready(root, state, batch):
    _require(batch["submission_status"] == "prepared", "pending", "Only a prepared batch may start generation.")
    _require(not any(b["id"] != batch["id"] and b["submission_status"] in ("prepared", "uncertain")
                     for b in state["batches"]), "pending", "Resolve other pending batches first.")
    _clean(batch["authorization"]["approval"])
    payload = _json(_verify(root, batch, "package_path", "package_sha256"))
    _require(set(payload) == {"title", "style", "lyrics_id", "lyrics", "instrumental"}
             and payload["lyrics_id"] == batch["lyrics_id"]
             and payload["instrumental"] is (batch["lyrics_id"] is None), "integrity", "Batch package mode changed.")
    if batch["lyrics_id"] is not None:
        lyric = _find(state["lyrics"], batch["lyrics_id"])
        approved, _, _ = _lyric_roles(root, lyric)
        _require(payload["lyrics"] == approved, "approval", "Batch lyrics are no longer verifiably approved.")
    else:
        _require(payload["lyrics"] == "", "integrity", "Instrumental package contains lyrics.")
    if batch.get("reference_id"):
        _snapshot(root, state, batch["reference_id"])
    if _is_local(batch.get("context")):
        _require(payload["title"] == state["title"], "context", "Local project title changed.")
        _ace_payload(root, batch)


def check_generation(root, batch_id, library_root=None):
    root = _root(root)
    with _reference_guard(root, library_root, batch_id) as ref_id, _project_lock(root):
        state = _load(root)
        batch = _find(state["batches"], batch_id)
        _require(batch.get("reference_id") == ref_id, "changed", "Batch reference changed during validation.")
        _generation_ready(root, state, batch)
    return dict(ready=True, batch_id=batch_id, reference_id=ref_id, scope="local_preflight_only",
                context=batch.get("context"), package_sha256=batch["package_sha256"])


def _media_check(path, song_id):
    import struct
    try:
        media, embedded = _sibling("audio_probe").inspect(path)
    except (OSError, ValueError, struct.error, wave.Error, EOFError, OverflowError) as exc:
        raise ProjectError("audio", "Expected a structurally valid local MP3 or PCM WAV file.") from exc
    _require(not embedded or embedded == {song_id}, "media_mismatch",
             "Embedded song identity differs from the selected version; check the receipt.")
    media["identity"] = "matched" if embedded else "unknown"
    return media


def _media_summary(selected, checks, reviews):
    groups = {}
    for candidate in selected:
        group = groups.setdefault(candidate["song_id"], [])
        group.append(candidate["id"])
    result = {}
    for song_id, keys in groups.items():
        audio = [checks[key] for key in keys]
        times = [item["duration_ms"] for item in audio]
        _require(max(times) - min(times) <= 250, "media_mismatch",
                 "Selected files differ in duration by over 250 ms; verify both versions before archiving.")
        matched = all(item["identity"] == "matched" for item in audio)
        confirmed = any(set(x["candidate_ids"]) == set(keys) and x["song_id"] == song_id
                        for row in reviews for x in row.get("identity_confirmations", []))
        result[song_id] = dict(status="matched" if matched else "confirmed" if confirmed else "needs_review",
                               duration_gap_ms=max(times)-min(times))
    return result


def _source_page(value: str, song_id: str, batch=None) -> str:
    value = _clean(value)
    if batch and _is_local(batch.get("context")):
        _require(batch.get("workspace_verified") and batch["context"]["operation"] != "score_only"
                 and value == "ace-local://sessions/" + song_id,
                 "source", "Use the verified ACE local session identity, not a cloud link.")
        return value
    try:
        url = urlsplit(value)
        valid = (url.scheme == "https" and url.hostname in ("suno.com", "www.suno.com")
                 and url.username is None and url.password is None and url.port is None
                 and not url.query and not url.fragment
                 and re.fullmatch(r"/(?:song|s)/[A-Za-z0-9_-]+/?", url.path))
    except ValueError:
        valid = False
    _require(bool(valid), "source", "Use an observed public Suno song page without credentials or query parameters.")
    if url.path.startswith("/song/"):
        _require(url.path.rstrip("/").split("/")[-1] == song_id,
                 "source", "Source page identity differs from the observed song.")
    return value


def add_candidate(root: Path, batch_id: str, song_id: str, source_file: Path,
                  source_page: str) -> dict[str, Any]:
    root = _root(root)
    media = _media_check(source_file, song_id)
    digest = _digest(source_file)
    with _edit(root) as state:
        batch = _find(state["batches"], batch_id)
        _require(not _only_score(batch), "score", "A score-only batch cannot contain audio.")
        source_page = _source_page(source_page, song_id, batch)
        _require(batch["submission_status"] == "submitted" and song_id in batch["song_ids"],
                 "identity", "Song was not observed in this submitted batch.")
        previous = [row for row in state["candidates"] if row["song_id"] == song_id]
        _require(all(row["batch_id"] == batch_id for row in previous),
                 "identity", "Song already belongs to another batch.")
        previous = [row for row in previous if Path(row["path"]).suffix.lower() == source_file.suffix.lower()]
        if previous:
            row = previous[0]
            _require(row["batch_id"] == batch_id and row["sha256"] == digest,
                     "identity", "Song already belongs to another batch or different file content.")
            _verify(root, row)
            return row
        identity = _id()
        relative = f"audio/{identity}{source_file.suffix.lower()}"
        target = _path(root, relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        _require(not target.exists(), "exists", "Candidate target already exists.")
        shutil.copyfile(source_file, target)
        _require(_digest(target) == digest, "integrity", "Audio changed while copying.")
        row = dict(id=identity, batch_id=batch_id, song_id=song_id, source_page=source_page,
                   path=relative, sha256=digest, media_check=media)
        state["candidates"].append(row)
    return row


def _confirmations(state, entries, selected):
    _require(isinstance(entries, list) and entries, "review", "Missing audio verification evidence.")
    for item in entries:
        _fields(item, dict(song_id=str, candidate_ids=list, evidence=str))
        _identities(item["candidate_ids"])
        _require(set(item) == {"song_id", "candidate_ids", "evidence"} and item["candidate_ids"]
                 and len(item["candidate_ids"]) == len(set(item["candidate_ids"]))
                 and set(item["candidate_ids"]) == {c["id"] for c in state["candidates"]
                     if c["id"] in selected and c["song_id"] == item["song_id"]},
                 "review", "Evidence must name exactly the selected files of one song.")
        _clean(item["evidence"])


def record_review(root: Path, decision_file: Path) -> dict[str, Any]:
    root, decision = _root(root), _json(decision_file)
    _require(set(decision) <= {"notes", "selected_ids", "rejected_ids", "required_formats", "identity_confirmations"}
             and "notes" in decision,
             "review", "Expected notes and optional selected_ids/rejected_ids.")
    notes = _clean(decision["notes"])
    with _edit(root) as state:
        selected = decision.get("selected_ids", state["final_selection"])
        rejected = decision.get("rejected_ids", [])
        for ids in (selected, rejected):
            _require(isinstance(ids, list) and all(isinstance(s, str) for s in ids),
                     "review", "Candidate identities must be a list.")
            for identity in ids:
                _verify(root, _find(state["candidates"], identity))
        _require(not set(selected) & set(rejected), "review", "Selected and rejected candidates overlap.")
        row = dict(at=_now(), notes=notes, rejected_ids=list(dict.fromkeys(rejected)))
        if "identity_confirmations" in decision:
            _confirmations(state, decision["identity_confirmations"], selected)
            row.update(identity_confirmations=decision["identity_confirmations"], selected_ids=selected[:])
        if "selected_ids" in decision:
            row["selected_ids"] = list(dict.fromkeys(selected))
            state["final_selection"] = row["selected_ids"][:]
        if "required_formats" in decision:
            row["required_formats"] = _formats(decision["required_formats"])
            state["required_formats"] = row["required_formats"][:]
        state["reviews"].append(row)
    return row


def archive_project(root: Path) -> dict[str, Any]:
    root = _root(root)
    identity = _id()
    temporary_rel, final_rel = f"final/.pending-{identity}", f"final/{identity}"
    try:
        with _edit(root) as state:
            _require(bool(state["final_selection"]), "review", "No explicit final selection.")
            _require(not _missing_formats(state), "formats", "Selected songs are missing required audio formats.")
            selected = [_find(state["candidates"], identity) for identity in state["final_selection"]]
            sources = {}
            checks, versions, styles = {}, {}, {}
            for candidate in selected:
                audio = _verify(root, candidate)
                checks[candidate["id"]] = _media_check(audio, candidate["song_id"])
                sources[candidate["path"]] = (audio, candidate["sha256"])
                batch = _find(state["batches"], candidate["batch_id"])
                _source_page(candidate["source_page"], candidate["song_id"], batch)
                sid = candidate["song_id"]
                _require(sid in batch["song_ids"] and sum(sid in b["song_ids"] for b in state["batches"]) == 1,
                         "identity", "The selected song must belong to exactly one observed batch.")
                label = next((k for k,v in batch.get("variants", {}).items() if v == sid), None)
                versions[sid] = dict(label=label, batch_id=batch["id"], context=batch.get("context"),
                                     workspace_verified=batch.get("workspace_verified", False),
                                     lyrics_id=batch["lyrics_id"], package_sha256=batch["package_sha256"])
                score_file = _score_input(root, batch)
                if score_file:
                    relative = score_file.relative_to(root).as_posix()
                    versions[sid]["score_input"] = relative
                    sources[relative] = (score_file, batch["context"]["score_sha256"])
                if sid in batch.get("scores", {}):
                    score = batch["scores"][sid]
                    versions[sid]["score_output"] = score["path"]
                    sources[score["path"]] = (_verify(root, score), score["sha256"])
                _require(batch["submission_status"] == "submitted" and candidate["song_id"] in batch["song_ids"],
                         "identity", "Selected audio has inconsistent batch provenance.")
                package = _verify(root, batch, "package_path", "package_sha256")
                payload = _json(package)
                style_path = f"batches/{batch['id']}/styles.txt"
                styles[style_path] = _clean(payload.get("style"), empty=True)
                versions[sid]["style_path"] = style_path
                _require("lyrics_id" in payload and payload["lyrics_id"] == batch["lyrics_id"]
                         and payload.get("instrumental") is (batch["lyrics_id"] is None),
                         "integrity", "Package mode or lyric identity differs from its batch.")
                sources[batch["package_path"]] = (package, batch["package_sha256"])
                if batch["lyrics_id"] is not None:
                    lyric = _find(state["lyrics"], batch["lyrics_id"])
                    _lyric_roles(root, lyric)
                    roles = dict(sung=lyric["path"])
                    for key in ("display", "pronunciation"):
                        if key in lyric:
                            part = lyric[key]
                            sources[part["path"]] = (_verify(root, part), part["sha256"])
                            roles[key] = part["path"]
                    versions[sid]["lyrics"] = roles
                    lyric_path = _verify(root, lyric)
                    _require(isinstance(lyric.get("approval"), dict)
                             and lyric["approval"].get("sha256") == lyric["sha256"],
                             "approval", "Selected lyrics lack matching approval.")
                    _require(payload.get("lyrics") == _text(lyric_path),
                             "integrity", "Package lyrics differ from the approved file.")
                    sources[lyric["path"]] = (lyric_path, lyric["sha256"])
                else:
                    _require(payload.get("lyrics") == "", "integrity", "Instrumental package contains lyrics.")
            media_summary = _media_summary(selected, checks, state["reviews"])
            temporary, final = _path(root, temporary_rel), _path(root, final_rel)
            temporary.mkdir(parents=True)
            files = []
            for relative, text in styles.items():
                target = _write_new(temporary, relative, text)
                files.append(dict(path=relative, sha256=_digest(target)))
            for relative, (source, digest) in sources.items():
                target = _path(root, temporary_rel + "/" + relative)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                _require(_digest(target) == digest, "integrity", "Archive copy differs from selected content.")
                files.append(dict(path=relative, sha256=digest))
            manifest = dict(schema_version=1, project_id=state["project_id"], archive_id=identity,
                            versions=versions, audio_checks=checks, media=media_summary,
                            selected_ids=state["final_selection"], candidates=selected, files=files,
                             reviews=state["reviews"], required_formats=state.get("required_formats", []), created_at=_now())
            review = "# Final selection\n\n" + "\n".join("- " + sid for sid in versions)
            review += "\n\n## Review notes\n\n" + "\n\n".join(row["notes"] for row in state["reviews"]) + "\n"
            review_path = _write_new(root, temporary_rel + "/review.md", review)
            files.append(dict(path="review.md", sha256=_digest(review_path)))
            provenance = []
            for batch_id in sorted({row["batch_id"] for row in selected}):
                batch = _find(state["batches"], batch_id)
                if batch.get("reference_id"):
                    snapshot = _snapshot(root, state, batch["reference_id"])["selection"]
                    for item in snapshot["items"]:
                        provenance.append(dict(batch_id=batch_id, library_id=snapshot["library_id"],
                            **{k: item[k] for k in ("entry_id", "revision", "sha256", "usage")}))
            if provenance:
                path = _write_new(root, temporary_rel + "/provenance.json", json.dumps(provenance, ensure_ascii=False, indent=2) + "\n")
                files.append(dict(path="provenance.json", sha256=_digest(path)))
            _write_new(root, temporary_rel + "/manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
            manifest_hash = _digest(temporary / "manifest.json")
            _atomic_move(temporary, final)
            row = dict(id=identity, path=final_rel, manifest_sha256=manifest_hash,
                       selected_ids=state["final_selection"][:],
                       required_formats=state.get("required_formats", [])[:], created_at=_now())
            state["archives"].append(row)
    except ProjectError as exc:
        for relative in (temporary_rel, final_rel):
            try:
                if _path(root, relative).exists():
                    exc.residual_paths.append(relative)
            except (ProjectError, OSError):
                pass
        raise
    return row


def _song_batch(state, song_id):
    _identities([song_id])
    matches = [b for b in state["batches"] if song_id in b["song_ids"]]
    _require(len(matches) == 1, "identity", "Use one song with a unique observed batch.")
    return matches[0]


def record_listening(root, evidence_file):
    root, data = _root(root), _json(evidence_file)
    review = _sibling("song_review")
    with _edit(root) as state:
        batch = _song_batch(state, data.get("song_id"))
        _require(not _only_score(batch), "score", "A score-only batch has no audio to review.")
        sung, rows = "", []
        _verify(root, batch, "package_path", "package_sha256")
        if batch["lyrics_id"] is not None:
            lyric = _find(state["lyrics"], batch["lyrics_id"])
            sung, display, cue = _lyric_roles(root, lyric)
            rows = review.pair(sung, display, cue)
        report = review.report(data, rows, sung)
        report.update(batch_id=batch["id"], package_sha256=batch["package_sha256"])
        identity = _id()
        relative = f"listening/{identity}.json"
        path = _write_new(root, relative, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        checklist = f"listening/{identity}.md"
        md = _write_new(root, checklist, review.checklist(report))
        row = dict(id=identity, song_id=data["song_id"], path=relative, sha256=_digest(path),
                   checklist_path=checklist, checklist_sha256=_digest(md),
                   batch_id=batch["id"], timing=report["timing"], at=_now())
        state.setdefault("listening", []).append(row)
    return row


def _listening_report(root, state, item):
    _verify(root, item, "checklist_path", "checklist_sha256")
    data = _json(_verify(root, item))
    batch = _song_batch(state, item["song_id"])
    _require(data.get("batch_id") == item["batch_id"] == batch["id"]
             and data.get("song_id") == item["song_id"] and data.get("package_sha256") == batch["package_sha256"],
             "integrity", "Listening evidence is not for this recording.")
    return data


def compare_takes(root,batch_id,targets_file,receipt_file=None):
    root = _root(root)
    state = _load(root)
    batch = _find(state["batches"],batch_id)
    _require(batch["submission_status"] == "submitted","identity","Need an observed batch.")
    _require(not _only_score(batch), "score", "A score-only batch has no audio to compare.")
    _verify(root,batch,"package_path","package_sha256")
    review = _sibling("song_review")
    goals = review.targets(_json(targets_file))
    labels = _receipt_labels(batch,receipt_file) if receipt_file else batch.get("variants",{})
    ordered = sorted(labels.items()) if labels else [(None,s) for s in batch["song_ids"]]
    latest = {item["song_id"]:item for item in state.get("listening",[])}
    takes = []
    for label,sid in ordered:
        item = dict(label=label,song_id=sid,status="not_checked")
        if sid in latest:
            item.update(review.compare(_listening_report(root,state,latest[sid]),goals))
            item["checklist_path"] = latest[sid]["checklist_path"]
        takes.append(item)
    return dict(batch_id=batch_id,targets=goals,takes=takes)


def _pronunciation_status(root, state):
    reports, marks = {}, {}
    scores = {sid for b in state["batches"] if _only_score(b) for sid in b["song_ids"]}
    for item in state.get("listening", []):
        current = _listening_report(root, state, item)
        sid = item["song_id"]
        reports[sid] = current
        for row in current["lines"]:
            if "audition" in row:
                marks[sid, row["line"]] = row["audition"]["result"]
    result = []
    review = _sibling("song_review")
    for lyric in state["lyrics"]:
        if "display" not in lyric and "pronunciation" not in lyric:
            continue
        rows = review.pair(*_lyric_roles(root, lyric, check_approval=lyric["approval"] is not None))
        risks = review.risks(rows)
        if not risks:
            continue
        songs = [s for b in state["batches"] if b["lyrics_id"] == lyric["id"] for s in b["song_ids"]]
        for sid in songs or [None]:
            stage = "submitted_pending_listen" if sid else "not_submitted"
            if sid in scores:
                stage = "score_only_no_audio"
            if reports.get(sid,{}).get("text_status") == "match":
                stage = "text_confirmed_pending_listen"
            for n in risks:
                result.append(dict(lyrics_id=lyric["id"], song_id=sid, line=n,
                                   refs=[cue["ref"] for cue in rows[n-1].get("cues",[])],
                                   status=marks.get((sid,n), stage)))
    return result


def _current_export(root, state, archive_id):
    status = project_status(root)
    _require(not status["problems"] and status["current_archive_id"] == archive_id,
             "archive", "Use an intact current archive; review changes or a legacy handoff may require a new snapshot.")
    row = _find(state["archives"], archive_id)
    folder = _path(root, row["path"])
    manifest = _json(_verify(folder, dict(path="manifest.json", sha256=row["manifest_sha256"])))
    _require(status["media_status"] in ("matched", "confirmed"),
             "media_review", "Verify the exact selected files and archive the evidence before exporting.")
    return folder, manifest


def _archive_file(folder, manifest, relative):
    matches = [item for item in manifest["files"] if item["path"] == relative]
    _require(len(matches) == 1, "integrity", "Requested artifact not tracked in this archive.")
    return _verify(folder, matches[0])


def _copy_checked(source, target, expected):
    _require(not target.exists(), "exists", "Never overwrite a handoff.")
    shutil.copyfile(source, target)
    _require(_digest(target) == expected, "integrity", "Handoff file changed during copy.")


def mv_handoff(root, archive_id, request_file):
    root, req = _root(root), _json(request_file)
    _require(set(req) == {"song_id","intent"}, "input", "Select one final song and give the creative intent.")
    sid, intent = req["song_id"], _clean(req["intent"])
    _identities([sid, archive_id])
    with _project_lock(root):
        state = _load(root)
        folder, manifest = _current_export(root, state, archive_id)
        files = [c for c in manifest["candidates"] if c["song_id"] == sid]
        _require(files, "identity", "Song was not selected for this archive.")
        master = min(files, key=lambda c: Path(c["path"]).suffix.lower() != ".wav")
        duration = manifest["audio_checks"][master["id"]]["duration_ms"] / 1000
        roles = manifest["versions"][sid].get("lyrics", {})
        _require(not roles or "display" in roles, "lyrics", "Formal lyrics were never verified for this version.")
        last = next((r for r in reversed(state.get("listening", [])) if r["song_id"] == sid), None)
        report = _listening_report(root, state, last) if last else None
        _require(report is None or abs(report["duration_s"]-duration) <= .25, "timing",
                 "Timeline differs from the selected master. Check the exact recording.")
        identity = _id()
        relative = f"mv/{identity}"
        stage = _path(root, f"mv/.pending-{identity}")
        stage.mkdir(parents=True)
        try:
            name = "master" + Path(master["path"]).suffix.lower()
            _copy_checked(_archive_file(folder,manifest,master["path"]),stage/name,master["sha256"])
            if roles:
                for key in ("display", "sung"):
                    source = _archive_file(folder, manifest, roles[key])
                    _copy_checked(source, stage/(key+".txt"), _digest(source))
            timing = report["timing"] if report else "needs_review"
            if report:
                _copy_checked(_verify(root,last),stage/"listening.json",last["sha256"])
                if timing == "confirmed":
                    _write_new(stage,"subtitles.srt",_sibling("song_review").subtitles(report))
            info = dict(archive_id=archive_id, song_id=sid, title=state["title"], master=name,
                        intent=intent, duration_s=duration, timing=timing, path=relative,
                        files={p.name:_digest(p) for p in stage.iterdir()})
            _write_new(stage, "handoff.json", json.dumps(info, ensure_ascii=False, indent=2)+"\n")
            _atomic_move(stage, _path(root,relative))
        except (OSError, ProjectError) as exc:
            error = ProjectError("handoff","Could not finish MV export; do not use the pending folder.")
            error.residual_paths.append(stage.relative_to(root).as_posix())
            raise error from exc
    return info


def prepare_delivery(root, archive_id, plan_file, *, split_approval_file=None):
    root, request = _root(root), _json(plan_file)
    with _edit(root) as state:
        folder, manifest = _current_export(root, state, archive_id)
        delivery = _sibling("delivery")
        if split_approval_file is not None:
            pending = delivery.read_pending(root, state, archive_id)
            _require(_io.content_hash(request) == pending["request_hash"], "delivery",
                     "Split approval only applies to the reviewed request.")
            request["split_approval"] = _text(split_approval_file)
        return delivery.build(root, state, folder, manifest, request)


def record_delivery(root, delivery_id, event_file):
    root, event = _root(root), _json(event_file)
    with _edit(root) as state:
        row = _find(state.get("deliveries", []),delivery_id)
        if event.get("state") == "uncertain":
            _current_export(root, state, row["archive_id"])
        return _sibling("delivery").record(root,row,event)


def _dispatch_status(root, state, current, problems):
    if problems:
        return "repair_files", []
    summaries = []
    status = "not_planned" if current else "archive_outdated" if state["archives"] else "not_archived"
    if current and state.get("split_pending",{}).get("archive_id") == current:
        status = "awaiting_split_approval"
    for row in state.get("deliveries",[]):
        try:
            active = row["archive_id"] == current
            plan = _sibling("delivery").inspect(root,row,verify_files=active)
            if active:
                status = plan["status"]
            summaries.append(dict(id=row["id"], archive_id=row["archive_id"], status=plan["status"],
                                  messages=[dict(message=m["message"],state=m["state"]) for m in plan["messages"]]))
        except (OSError, ProjectError):
            return "repair_files", summaries
    return status, summaries


def project_status(root: Path, *, library_root=None) -> dict[str, Any]:
    root = _root(root)
    state = _load(root)
    problems = []
    pronunciation = []
    try:
        pronunciation = _pronunciation_status(root,state)
    except (ProjectError, OSError):
        problems.append("lyric_roles_or_listening_changed")
    if not _path(root, state["brief_path"]).is_file():
        problems.append("brief_missing")
    for row in state["lyrics"] + state["candidates"] + state["batches"]:
        try:
            if "package_path" in row:
                _verify(root, row, "package_path", "package_sha256")
                _score_input(root, row)
                for part in row.get("scores", {}).values():
                    _verify(root, part)
            else:
                _verify(root, row)
        except (ProjectError, OSError):
            problems.append("artifact_missing_or_changed:" + row["id"])
    current_archive = None
    current_manifest = None
    selected_songs = {c["song_id"] for c in state["candidates"] if c["id"] in state["final_selection"]}
    selected_scores = {sid: item["path"] for b in state["batches"] if _is_local(b.get("context"))
                       for sid, item in b.get("scores", {}).items() if sid in selected_songs}
    for row in state["archives"]:
        try:
            folder = _path(root, row["path"])
            manifest = _verify(folder, dict(path="manifest.json", sha256=row["manifest_sha256"]))
            exported = _json(manifest)
            _fields(exported, dict(files=list, selected_ids=list, project_id=str, archive_id=str))
            _require(exported["project_id"] == state["project_id"] and exported["archive_id"] == row["id"]
                     and exported["selected_ids"] == row["selected_ids"],
                     "integrity", "Archive identity differs from its project record.")
            for item in exported["files"]:
                _fields(item, dict(path=str, sha256=str))
                _verify(folder, item)
            _require(any(item["path"] == "review.md" for item in exported["files"]),
                     "integrity", "Archive review is not checksummed; manual verification required.")
            if (row["selected_ids"] == state["final_selection"]
                    and row.get("required_formats", []) == state.get("required_formats", [])
                    and exported.get("reviews") == state["reviews"]
                    and all(exported.get("versions", {}).get(sid, {}).get("score_output") == path
                            for sid, path in selected_scores.items())):
                current_archive, current_manifest = row["id"], exported
        except (ProjectError, OSError):
            problems.append("archive_missing_or_changed:" + row["id"])
    next_action = "continue_project"
    for pending_batch in state["batches"]:
        if pending_batch["submission_status"] == "prepared" and _is_local(pending_batch.get("context")):
            next_action = "review_ace_local_batch"
        if pending_batch["submission_status"] == "uncertain":
            next_action = "reconcile_ace_local" if _is_local(pending_batch.get("context")) else "reconcile_suno"
            break
    if problems:
        next_action = "repair_files"
    missing = _missing_formats(state)
    reference_problems = []
    reference_status = "none"
    needed = {b["reference_id"] for b in state["batches"] if b.get("reference_id")
              and b["submission_status"] in ("prepared", "uncertain")}
    if state.get("active_reference_id"):
        needed.add(state["active_reference_id"])
    for row in state.get("references", []):
        try:
            _snapshot(root, state, row["id"])
        except (ProjectError, OSError):
            problems.append("reference_missing_or_changed:" + row["id"])
    if needed:
        reference_status = "unverified" if library_root is None else "valid"
        if library_root is not None:
            for ref_id in sorted(needed):
                try:
                    library = _sibling("library")
                    library.disjoint(root, library_root)
                    snapshot = _snapshot(root, state, ref_id)
                    uses = [b for b in state["batches"] if b.get("reference_id") == ref_id
                            and b["submission_status"] in ("prepared", "uncertain")]
                    if not uses:
                        uses = [b for b in state["batches"] if b.get("reference_id") == ref_id
                                and b["submission_status"] == "submitted"][-1:]
                    purpose = "local" if uses and all(_is_local(b.get("context")) for b in uses) else "generation"
                    with library.validated_selection(library_root, snapshot["selection"], purpose):
                        pass
                except (ProjectError, OSError) as exc:
                    reference_status = "invalid"
                    reference_problems.append(dict(reference_id=ref_id, error=getattr(exc, "code", "io")))
    if problems:
        next_action = "repair_files"
    delivery_status = "not_selected"
    if state["final_selection"]:
        delivery_status = "missing_formats" if missing else "ready_to_archive"
        if not missing and current_archive:
            delivery_status = "archived"
    if problems:
        delivery_status = "repair_files"
        current_archive = current_manifest = None
    media = (current_manifest or {}).get("media", {})
    media_states = {v["status"] for v in media.values()}
    media_status = ("not_checked" if not media_states else "needs_review" if "needs_review" in media_states
                    else "confirmed" if "confirmed" in media_states else "matched")
    dispatch, deliveries = _dispatch_status(root, state, current_archive, problems)
    pending = None
    if dispatch == "awaiting_split_approval":
        try:
            pending = _sibling("delivery").read_pending(root, state, current_archive)
        except (OSError, ProjectError):
            dispatch = "repair_files"
    available = {}
    if not problems and missing:
        for row in state["candidates"]:
            fmt = Path(row["path"]).suffix.lower()[1:]
            if fmt in missing.get(row["song_id"], []):
                available.setdefault(row["song_id"], {})[fmt] = row["id"]
    if dispatch == "not_planned" and media_status == "not_checked":
        dispatch = "legacy_unverified"
    return dict(project_id=state["project_id"], title=state["title"], problems=problems,
                dispatch_status=dispatch, deliveries=deliveries, split_pending=pending,
                available_unselected=available,
                pronunciation=pronunciation, listening=state.get("listening", []),
                current_archive_id=current_archive, media_status=media_status,
                archive_outdated=bool(state["archives"] and not problems and not current_archive),
                reference_status=reference_status, reference_problems=reference_problems,
                active_reference_id=state.get("active_reference_id"), references=state.get("references", []),
                next_action=next_action, delivery_status=delivery_status, missing_formats=missing,
                required_formats=state.get("required_formats", []),
                lyrics=state["lyrics"], batches=state["batches"], candidates=state["candidates"],
                final_selection=state["final_selection"], archives=state["archives"])


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ProjectError("usage", "Invalid arguments; use --help for supported commands.")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = _Parser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    definitions = {
        "init": [("--title", str), ("--brief-file", Path)],
        "add-lyrics": [("--file", Path)],
        "approve-lyrics": [("--lyrics-id", str), ("--approval-file", Path)],
        "status": [],
        "prepare-batch": [("--package-file", Path), ("--authorization-file", Path)],
        "import-existing-batch": [("--package-file", Path), ("--authorization-file", Path), ("--observation-file", Path)],
        "record-submission": [("--batch-id", str), ("--observation-file", Path)],
        "resolve-version": [("--batch-id", str), ("--label", str)],
        "add-candidate": [("--batch-id", str), ("--song-id", str), ("--file", Path), ("--source-page", str)],
        "review": [("--decision-file", Path)],
        "record-listening": [("--evidence-file", Path)],
        "compare-takes": [("--batch-id", str), ("--targets-file", Path)],
        "mv-handoff": [("--archive-id", str), ("--request-file", Path)],
        "prepare-delivery": [("--archive-id", str), ("--plan-file", Path)],
        "record-delivery": [("--delivery-id", str), ("--event-file", Path)],
        "archive": [],
        "attach-references": [("--selection-file", Path)],
        "clear-references": [("--reason-file", Path)],
        "check-generation": [("--batch-id", str)],
    }
    for name, arguments in definitions.items():
        command = commands.add_parser(name)
        command.add_argument("--project", required=True, type=Path)
        if name in ("prepare-batch", "import-existing-batch"):
            command.add_argument("--context-file", type=Path)
        if name == "prepare-batch":
            command.add_argument("--from-approved", action="store_true")
            command.add_argument("--score-file", type=Path)
        if name == "prepare-delivery":
            command.add_argument("--split-approval-file", type=Path)
        if name == "add-lyrics":
            command.add_argument("--display-file", type=Path)
            command.add_argument("--pronunciation-file", type=Path)
        if name in ("resolve-version", "compare-takes"):
            command.add_argument("--receipt-file", type=Path)
        if name in ("attach-references", "prepare-batch", "record-submission", "check-generation", "status"):
            command.add_argument("--library", type=Path, required=name == "attach-references")
        for flag, value_type in arguments:
            command.add_argument(flag, required=True, type=value_type)
    try:
        args = parser.parse_args(argv)
        handlers = {
            "init": lambda: init_project(args.project, args.title, args.brief_file),
            "add-lyrics": lambda: add_lyrics(args.project, args.file, display_file=args.display_file,
                                             pronunciation_file=args.pronunciation_file),
            "approve-lyrics": lambda: approve_lyrics(args.project, args.lyrics_id, args.approval_file),
            "status": lambda: project_status(args.project, library_root=args.library),
            "prepare-batch": lambda: prepare_batch(args.project, args.package_file, args.authorization_file,
                                                     library_root=args.library, context_file=args.context_file,
                                                     from_approved=args.from_approved,
                                                     score_file=args.score_file),
            "import-existing-batch": lambda: import_existing_batch(args.project, args.package_file, args.authorization_file,
                                                                     args.observation_file, context_file=args.context_file),
            "resolve-version": lambda: resolve_version(args.project, args.batch_id, args.label, args.receipt_file),
            "record-submission": lambda: record_submission(args.project, args.batch_id, args.observation_file, library_root=args.library),
            "add-candidate": lambda: add_candidate(args.project, args.batch_id, args.song_id, args.file, args.source_page),
            "review": lambda: record_review(args.project, args.decision_file),
            "record-listening": lambda: record_listening(args.project, args.evidence_file),
            "compare-takes": lambda: compare_takes(args.project,args.batch_id,args.targets_file,args.receipt_file),
            "mv-handoff": lambda: mv_handoff(args.project, args.archive_id, args.request_file),
            "prepare-delivery": lambda: prepare_delivery(args.project,args.archive_id,args.plan_file,
                                                         split_approval_file=args.split_approval_file),
            "record-delivery": lambda: record_delivery(args.project,args.delivery_id,args.event_file),
            "archive": lambda: archive_project(args.project),
            "attach-references": lambda: attach_references(args.project, args.library, args.selection_file),
            "clear-references": lambda: clear_references(args.project, args.reason_file),
            "check-generation": lambda: check_generation(args.project, args.batch_id, args.library),
        }
        print(json.dumps(handlers[args.command](), ensure_ascii=False))
        return 0
    except ProjectError as exc:
        error = dict(error=exc.code, message=str(exc))
        if exc.residual_paths:
            error["residual_paths"] = exc.residual_paths
        print(json.dumps(error, ensure_ascii=False), file=sys.stderr)
        return 2
    except (OSError, UnicodeError) as exc:
        print(json.dumps(dict(error="io", message="Cannot access project files.")), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
