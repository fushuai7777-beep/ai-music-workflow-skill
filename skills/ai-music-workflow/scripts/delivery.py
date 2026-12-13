"""Prepare approved local attachments and track evidence, never access a mailbox."""
import hashlib
import json
import re
from pathlib import Path
import _ai_music_record_io as io


def safe(value):
    value = io.clean(value)
    io.require(not re.search(r"(?i)(?:https?://\S+\?|(?:^|\s)[A-Z]:[\\/]|\\\\|[\w.+-]+@[\w.-]+"
                             r"|(?:cookie|password|token|authorization|secret)\s*[:=])", value),
               "private", "Remove addresses, private paths, signed links or credentials.")
    return value


def _inputs(manifest, request):
    include = request.get("include")
    limit = request.get("max_bytes")
    io.require(set(request) <= {"approval","include","max_bytes","split_approval","summary","repeat_approval"}
               and isinstance(include, list) and include and all(isinstance(x,str) for x in include)
               and len(set(include)) == len(include) and set(include) <= {"audio","style","display","sung"}
               and type(limit) is int and 1024 <= limit <= 2**31, "plan", "Select assets and the confirmed byte budget.")
    safe(request.get("approval"))
    for key in ("summary","split_approval","repeat_approval"):
        if key in request:
            safe(request[key])
    entries = []
    for sid, version in manifest["versions"].items():
        if "audio" in include:
            for row in manifest["candidates"]:
                if row["song_id"] == sid:
                    suffix = Path(row["path"]).suffix.lower()
                    io.require(suffix in (".mp3",".wav"), "plan", "Unexpected audio format.")
                    entries.append((suffix[1:], f"song-{sid}{suffix}", row["path"]))
        for key in ("display","sung","style"):
            if key in include:
                source = version["style_path"] if key == "style" else version.get("lyrics", {}).get(key)
                io.require(source, "lyrics", "Requested lyric role missing. Do not substitute a different role.")
                entries.append((key, f"song-{sid}.{key}.txt", source))
    return entries


def _write_one(stage, role, name, source, sha, size, limit):
    # Hash each saved piece and the original byte sequence in order; do not transcode.
    digest = hashlib.sha256()
    chunks = []
    with source.open("rb") as f:
        remaining = size
        while remaining:
            n = min(limit, remaining)
            dest = name if size <= limit else f"{name}.part{len(chunks)+1:03d}"
            path = io.inside(stage, dest)
            part = hashlib.sha256()
            with path.open("xb") as out:
                unread = n
                while unread:
                    raw = f.read(min(unread, 1024*1024))
                    io.require(raw, "integrity", "Attachment changed during packaging.")
                    out.write(raw)
                    digest.update(raw)
                    part.update(raw)
                    unread -= len(raw)
            io.require(part.hexdigest() == io.digest(path), "integrity", "Part readback failed.")
            chunks.append(dict(role=role, name=dest, bytes=n, sha256=part.hexdigest(),
                               source_sha256=sha, part=len(chunks)+1, parts=(size+limit-1)//limit))
            remaining -= n
        io.require(not f.read(1) and digest.hexdigest() == sha, "integrity", "Attachment differs from archive.")
    return chunks


def _messages(chunks, limit):
    messages = []
    for chunk in chunks:
        if (not messages or chunk["parts"] > 1 or messages[-1]["attachments"][-1]["parts"] > 1
                or sum(x["bytes"] for x in messages[-1]["attachments"]) + chunk["bytes"] > limit):
            messages.append(dict(message=len(messages)+1, attachments=[]))
        messages[-1]["attachments"].append(chunk)
    return messages


def read_pending(root, state, archive_id):
    pending = state.get("split_pending", {})
    path = pending.get("request_path")
    io.require(pending.get("archive_id") == archive_id and isinstance(path, str)
               and re.fullmatch(r"delivery-requests/[a-f0-9-]{36}\.json", path)
               and pending.get("preview_sha256") == io.content_hash(
                   {k:v for k,v in pending.items() if k != "preview_sha256"}),
               "delivery", "No intact pending split request for this archive.")
    saved = io.inside(root, path)
    io.require(io.digest(saved) == pending.get("request_sha256")
               and io.content_hash(io.read_json(saved)) == pending.get("request_hash"),
               "integrity", "Pending delivery request changed.")
    return pending


def build(root, state, folder, manifest, request):
    entries = _inputs(manifest,request)
    archive_id = manifest["archive_id"]
    fingerprint = io.content_hash(request)
    ids = list(manifest["versions"])
    for past in state.get("deliveries", []):
        if not set(ids).intersection(past["song_ids"]):
            continue
        if past["archive_id"] == archive_id:
            io.require(past["request_hash"] == fingerprint, "delivery", "This archive already has a delivery plan.")
            return inspect(root,past)
        if past["events"]:
            status = inspect(root,past)["status"]
            io.require(status != "uncertain" and "repeat_approval" in request,
                       "delivery", "Check previous attempts and obtain separate repeat approval.")
    sources, split = [], []
    tracked = {r["path"]:r["sha256"] for r in manifest["files"]}
    limit = request["max_bytes"]
    for role, name, relative in entries:
        src = io.inside(folder,relative)
        size = src.stat().st_size
        io.require(size and tracked.get(relative) == io.digest(src), "integrity", "Missing, empty or changed file.")
        if role not in ("mp3","wav"):
            safe(io.read_text(src))
        if size > limit:
            io.require(role == "wav", "size", "Recheck the non-WAV attachment budget.")
            split.append(dict(name=name, bytes=size, parts=(size+limit-1)//limit))
        sources.append((role,name,src,tracked[relative],size))
    sizes = [(s[0], s[-1]) for s in sources]
    if "summary" in request:
        summary_size = len(request["summary"].encode("utf-8"))
        io.require(summary_size <= limit, "size", "Summary exceeds the message budget.")
        sizes.append(("summary", summary_size))
    total = sum(size for _,size in sizes)
    io.require(sum((size+limit-1)//limit for _,size in sizes) <= 256,
               "size", "Too many volumes. Check the approved size.")
    if total > limit and "split_approval" not in request:
        previous = state.get("split_pending", {})
        if previous.get("archive_id") == archive_id and previous.get("request_hash") == fingerprint:
            return read_pending(root, state, archive_id)
        # Preview with the same packing rules as the approved bundle, without creating any attachments.
        preview = []
        for _,size in sorted(sizes, key=lambda x:x[0]=="wav"):
            count = (size + limit - 1)//limit
            for i in range(count):
                preview.append(dict(bytes=min(size-i*limit, limit), parts=count))
        path = f"delivery-requests/{io.new_id()}.json"
        saved = io.write_new(root, path, json.dumps(request, ensure_ascii=False, indent=2)+"\n")
        pending = dict(status="awaiting_split_approval", archive_id=archive_id, pending=split,
                       total_bytes=total, max_bytes=limit, message_count=len(_messages(preview,limit)),
                       request_path=path, request_hash=fingerprint, request_sha256=io.digest(saved))
        pending["preview_sha256"] = io.content_hash(pending)
        state["split_pending"] = pending
        return pending
    identity = io.new_id()
    relative = f"delivery/{identity}"
    staging = io.inside(root, f"delivery/.pending-{identity}")
    staging.mkdir(parents=True)
    try:
        if "summary" in request:
            source = io.write_new(staging, "summary.txt",request["summary"])
            sources.append(("summary","production.txt",source,io.digest(source),source.stat().st_size))
        chunks = []
        for role,name,src,sha,size in sorted(sources, key=lambda x:x[0]=="wav"):
            chunks.extend(_write_one(staging,role,name,src,sha,size,limit))
        messages = _messages(chunks, limit)
        if "summary" in request:
            io.inside(staging,"summary.txt").unlink()
        plan = dict(id=identity,path=relative,archive_id=archive_id,max_bytes=limit,
                    song_ids=ids,request_hash=fingerprint,messages=messages,
                    approvals={k:v for k,v in request.items() if k.endswith("approval")})
        index = io.write_new(staging,"plan.json",json.dumps(plan,ensure_ascii=False,indent=2)+"\n")
        row = dict(id=identity, archive_id=archive_id, song_ids=ids, request_hash=fingerprint,
                   path=relative, sha256=io.digest(index), created_at=io.now(), events=[], events_sha256=io.content_hash([]))
        io.atomic_move(staging, io.inside(root, relative))
    except (OSError,io.RecordError) as exc:
        error = io.RecordError("delivery","Incomplete local bundle. Do not send.")
        error.residual_paths.append(staging.relative_to(root).as_posix())
        raise error from exc
    state.setdefault("deliveries",[]).append(row)
    state.pop("split_pending",None)
    return inspect(root,row)


def _apply(plan, event):
    io.require(isinstance(event,dict) and set(event) <= {"message","state","evidence","receipt_id","at",
               "retry_approval","attachment_sha256"} and type(event.get("message")) is int
               and 1 <= event["message"] <= len(plan["messages"]), "delivery", "Invalid message or event fields.")
    safe(event.get("evidence"))
    msg = plan["messages"][event["message"]-1]
    old, new = msg.get("state","ready"), event.get("state")
    allowed = {"ready":("uncertain",),"uncertain":("not_sent","sent"),"not_sent":("uncertain",),
               "sent":("verified",),"verified":("received",)}
    io.require(new in allowed.get(old,()), "delivery", "Out-of-order event. Reconcile without re-sending.")
    if new == "uncertain":
        io.require(not any(other["state"]=="uncertain" for other in plan["messages"]),
                   "delivery", "Resolve the outstanding attempt before starting another message.")
    if old == "not_sent":
        safe(event.get("retry_approval"))
    if new in ("sent","verified"):
        receipt = safe(event.get("receipt_id"))
        io.require(re.fullmatch(r"[A-Za-z0-9_-]{1,180}",receipt)
                   and all(m is msg or m.get("receipt_id") != receipt for m in plan["messages"]),
                   "delivery", "A unique message receipt is required.")
        if new == "sent":
            msg["receipt_id"] = receipt
        else:
            hashes = event.get("attachment_sha256")
            io.require(receipt == msg["receipt_id"] and isinstance(hashes,list)
                       and all(isinstance(x,str) for x in hashes)
                       and sorted(hashes) == sorted(a["sha256"] for a in msg["attachments"]),
                       "delivery", "Sent-message receipt or attachment readback mismatch.")
    io.require(("receipt_id" in event) == (new in ("sent","verified"))
               and ("attachment_sha256" in event) == (new == "verified")
               and ("retry_approval" in event) == (old == "not_sent"), "delivery", "Unexpected event data.")
    msg["state"] = new


def inspect(root, row, *, verify_files=True):
    io.require(isinstance(row,dict) and isinstance(row.get("id"),str)
               and re.fullmatch("[a-f0-9-]{36}",row["id"]) and row.get("path")==f"delivery/{row['id']}"
               and isinstance(row.get("events"),list), "delivery", "Invalid delivery record.")
    folder = io.inside(root,row["path"])
    index = io.inside(folder,"plan.json")
    io.require(io.digest(index) == row.get("sha256"),"integrity","Delivery plan changed.")
    plan = io.read_json(index)
    io.require(all(plan.get(k) == row.get(k) for k in ("id","path","archive_id","request_hash","song_ids")),
               "integrity", "Delivery record belongs to another archive.")
    for msg in plan["messages"]:
        msg["state"] = "ready"
        if verify_files:
            for a in msg["attachments"]:
                file = io.inside(folder,a["name"])
                io.require(file.stat().st_size == a["bytes"] and io.digest(file) == a["sha256"],
                           "integrity","Delivery attachment changed.")
    io.require(row.get("events_sha256") == io.content_hash(row["events"]), "integrity",
               "The delivery history changed unexpectedly. Verify prior receipts.")
    for event in row["events"]:
        _apply(plan,event)
    states = {m["state"] for m in plan["messages"]}
    if "uncertain" in states:
        status = "uncertain"
    elif len(states) == 1:
        status = next(iter(states))
    elif states <= {"verified","received"}:
        status = "verified"
    elif states <= {"sent","verified","received"}:
        status = "sent"
    else:
        status = "partial"
    return dict(plan,status=status)


def record(root,row,event):
    io.require("at" not in event, "delivery","Event timestamps are set locally.")
    plan = inspect(root,row,verify_files=event.get("state") == "uncertain")
    _apply(plan,event)
    row["events"].append(dict(event,at=io.now()))
    row["events_sha256"] = io.content_hash(row["events"])
    return inspect(root,row,verify_files=False)
