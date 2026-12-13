"""Line-by-line comparison of approved words and local timing evidence. No inference calls."""
from difflib import SequenceMatcher
import json
import math
import re
import unicodedata

from _ai_music_record_io import clean, require


def parse(text):
    lines = []
    section, occurrence = "", 0
    for line in text.splitlines():
        value = line.strip()
        if not value:
            continue
        if re.fullmatch(r"\[[^\[\]]+\]|【[^【】]+】", value):
            section = value[1:-1]
            occurrence += 1
            continue
        lines.append(dict(line=len(lines)+1, section=section, section_index=occurrence, sung=value))
    return lines


def pair(sung, display, pronunciation):
    rows = parse(sung)
    require(0 < len(rows) <= 2000, "lyrics", "Expected 1-2000 singable lines.")
    if display is not None:
        original = parse(display)
        require(len(original) == len(rows), "lyrics", "Expand repeats and pair one formal line with each sung line.")
        for row, other in zip(rows, original):
            row["display"] = other["sung"]
    require(set(pronunciation) == {"items"} and isinstance(pronunciation["items"], list),
            "lyrics", "Expected pronunciation items with line, ref and target.")
    for cue in pronunciation["items"]:
        require(isinstance(cue, dict) and set(cue) == {"line", "ref", "target"}
                and type(cue["line"]) is int and 1 <= cue["line"] <= len(rows)
                and isinstance(cue["ref"], str) and re.fullmatch(r"[A-Za-z0-9_-]{1,40}", cue["ref"])
                and len(clean(cue["target"])) <= 160, "lyrics", "Invalid pronunciation cue.")
        cues = rows[cue["line"]-1].setdefault("cues", [])
        require(not any(prev["ref"] == cue["ref"] for prev in cues), "lyrics", "Duplicate line and cue.")
        cues.append(cue)
    return rows


def risks(rows):
    return [row["line"] for row in rows if row.get("cues") or row.get("display", row["sung"]) != row["sung"]]


def _chars(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def _number(value, limit):
    return type(value) in (float, int) and 0 <= value <= limit and math.isfinite(value)


def _span(item, duration):
    require(_number(item.get("start"), duration) and _number(item.get("end"), duration)
            and item["end"] > item["start"], "timing", "Expected a positive span inside the recording.")


def _analysis(data, duration):
    require(isinstance(data, dict) and set(data) <= {"key","bpm","time_signature","terms","labels","sections","beats"},
            "analysis", "Pass only sanitized musical descriptors and timing.")
    for key in ("key", "time_signature"):
        if key in data:
            require(len(clean(data[key])) <= 80, "analysis", "Invalid musical description.")
    if "bpm" in data:
        require(_number(data["bpm"], 1000) and data["bpm"] > 0, "analysis", "Expected positive BPM.")
    for key in ("terms","labels"):
        values = data.get(key, [])
        require(isinstance(values, list) and all(len(clean(v)) <= 120 for v in values),
                "analysis", "Expected a list of tags.")
    sections, beats = data.get("sections", []), data.get("beats", [])
    require(isinstance(sections, list) and isinstance(beats, list), "analysis", "Invalid timing lists.")
    last = -1
    for section in sections:
        require(isinstance(section, dict) and set(section) == {"label","start","end"}
                and len(clean(section["label"])) <= 100, "analysis", "Invalid section fields.")
        _span(section, duration)
        require(section["start"] >= last, "analysis", "Order sections by time.")
        last = section["start"]
    last = -1
    for beat in beats:
        require(isinstance(beat, dict) and set(beat) == {"time", "bar_position"}
                and _number(beat["time"], duration) and beat["time"] > last
                and type(beat["bar_position"]) is int and 1 <= beat["bar_position"] <= 64,
                "analysis", "Invalid beat time or position.")
        last = beat["time"]
    return data


def _align(rows, words, duration):
    require(isinstance(words, list) and len(words) <= 6000, "timing", "Expected a word list.")
    pieces, owners, last = [], [], -1
    for i, word in enumerate(words):
        require(isinstance(word, dict) and set(word) == {"text","start","end","success"}
                and type(word["success"]) is bool, "timing", "Each word needs text, start, end and success.")
        _span(word, duration)
        require(word["start"] >= last, "timing", "Order word spans by start time.")
        last = word["start"]
        chars = _chars(clean(word["text"]))
        pieces.append(chars)
        owners.extend([i] * len(chars))
    heard = "".join(pieces)
    segments = [_chars(row["sung"]) for row in rows]
    wanted = "".join(segments)
    require(max(len(wanted),len(heard)) <= 6000, "timing", "Check long recordings in shorter sections.")
    # Align the complete ordered text, never match each identical chorus to the first occurrence.
    mapping, extra_at = {}, []
    for op, a,b,c,d in SequenceMatcher(None,wanted,heard,autojunk=False).get_opcodes():
        if op == "equal":
            mapping.update(zip(range(a,b),range(c,d)))
        if op in ("insert","replace"):
            extra_at.append(dict(start=words[owners[c]]["start"],end=words[owners[d-1]]["end"]))
    pos, previous = 0, None
    for row, segment in zip(rows, segments):
        chars = [mapping[i] for i in range(pos,pos+len(segment)) if i in mapping]
        pos += len(segment)
        flags = row["flags"] = []
        row.update(start=None,end=None)
        if not chars:
            flags.append("unaligned")
            continue
        indices = sorted({owners[i] for i in chars})
        start = words[indices[0]]["start"]
        end = max(words[i]["end"] for i in indices)
        row.update(start=start, end=end)
        if len(chars) != len(segment) or chars[-1]-chars[0]+1 != len(chars):
            flags.append("partial")
        if any(not words[i]["success"] for i in indices):
            flags.append("estimated")
        if previous is not None:
            gap = round(start-previous, 3)
            row["gap_before_s"] = gap
            if gap < 0:
                flags.append("overlap")
            elif gap >= 1:
                flags.append("pause")
        previous = end
    return extra_at


def report(data, rows, sung):
    require(not re.search(r'(?i)https?://[^\s"]*\?|(?:cookie|password|authorization|token)\s*[:=]',
                          json.dumps(data, ensure_ascii=False)),
            "private", "Remove private URLs and authentication material before saving evidence.")
    require(set(data) <= {"song_id","duration_s","analysis","words","returned_lyrics","audition",
                          "timing_confirmation"} and _number(data.get("duration_s"), 86400)
            and data["duration_s"] > 0, "timing", "Supply a song ID, duration in seconds and approved fields.")
    duration = data["duration_s"]
    analysis = _analysis(data.get("analysis",{}),duration)
    extra = _align(rows,data.get("words",[]),duration)
    text_status = "not_checked"
    if "returned_lyrics" in data:
        text_status = "match" if clean(data["returned_lyrics"]) == sung else "different"
    audition = data.get("audition", [])
    require(isinstance(audition,list), "review", "Audition results must be per line.")
    for mark in audition:
        require(isinstance(mark, dict) and set(mark) == {"line","result","evidence"}
                and type(mark["line"]) is int and 1 <= mark["line"] <= len(rows)
                and mark["result"] in ("correct","misread","unsure")
                and len(clean(mark["evidence"])) <= 500, "review", "Invalid line-specific listening evidence.")
        row = rows[mark["line"]-1]
        require("audition" not in row, "review", "Conflicting line-specific results.")
        row["audition"] = mark
    cue_lines = set(risks(rows))
    for row in rows:
        if row["line"] in cue_lines:
            row["flags"].append("pronunciation")
    report = dict(song_id=data["song_id"],duration_s=duration,lines=rows,analysis=analysis,
                  extra_spans=extra,text_status=text_status,timing="needs_review")
    if "timing_confirmation" in data:
        require(rows and not extra and text_status != "different" and
                all(not (set(r["flags"]) - {"pause","pronunciation"})
                    and round(r["start"]*1000) < round(r["end"]*1000) for r in rows),
                "timing", "Resolve partial, overlapping, unmatched or inferred spans before confirming subtitles.")
        report.update(timing="confirmed", timing_confirmation=clean(data["timing_confirmation"]))
    return report


def checklist(report):
    def stamp(t):
        if t is None:
            return "待定位"
        return f"{int(t)//60:02}:{t%60:05.2f}"

    def cell(value):
        return re.sub(r"([|<>\\\[\]`])", r"\\\1", str(value)).replace("\n", " ")

    a = report["analysis"]
    flags = dict(unaligned="未定位，复听是否漏句", partial="对齐不完整", estimated="时间为估算",
                 overlap="相邻重叠", pause="停顿", pronunciation="核字音")
    out = ["# 听审核对单", "", "仅汇总已登记的证据。对齐缺口不是漏唱证明，模型标签不等于已听到。",
           "", "歌曲 ID：" + report["song_id"], "时长（秒）：" + str(report["duration_s"]),
           "时间轴：" + ("人工确认" if report["timing"] == "confirmed" else "待核听"),
           "速度 / 调性 / 拍号：" + " / ".join(cell(a.get(k,"未提供")) for k in ("bpm","key","time_signature")),
           "音频标签：" + (cell("、".join(a.get("terms",[])+a.get("labels",[]))) or "未提供"),
           "", "| 行 | 段落 | 时间 | 正式词 | 送唱词 | 提示与证据 |", "|---|---|---|---|---|---|"]
    for row in report["lines"]:
        span = stamp(row["start"]) if row["start"] is None else stamp(row["start"])+" 至 "+stamp(row["end"])
        hint = [flags[v] for v in row["flags"]]
        hint += [c["ref"]+" "+c["target"] for c in row.get("cues", [])]
        if "gap_before_s" in row:
            hint.append(f"前空 {row['gap_before_s']:.3f}s")
        if row.get("audition"):
            m = row["audition"]
            hint.append({"correct":"已确认正确","misread":"仍误读","unsure":"待复听"}[m["result"]]+"："+m["evidence"])
        fields = [row["line"], str(row["section_index"])+" "+row["section"], span, row.get("display","未提供"),
                  row["sung"], "；".join(hint) or "未专项听审"]
        out.append("| "+" | ".join(cell(v) for v in fields)+" |")
    if report["extra_spans"]:
        out.extend(["","## 额外对齐片段（复听是否重复）",""])
        out += ["- "+stamp(x["start"])+" 至 "+stamp(x["end"]) for x in report["extra_spans"]]
    return "\n".join(out)+"\n"


def targets(data):
    require(set(data) <= {"bpm","key","time_signature","tolerance","instruments","pause_before"},
            "target","Unknown comparison criterion.")
    require(_number(data.get("tolerance",2),100) and ("tolerance" not in data or "bpm" in data),
            "target","Use nonnegative BPM tolerance with a tempo target.")
    _analysis({k:v for k,v in data.items() if k in ("bpm","key","time_signature")},0)
    instruments = data.get("instruments",[])
    pauses = data.get("pause_before",[])
    require(isinstance(instruments,list) and all(len(clean(v)) <= 120 for v in instruments)
            and isinstance(pauses,list), "target", "Invalid instrument or pause list.")
    for p in pauses:
        require(isinstance(p,dict) and set(p)=={"line","min_s"} and type(p["line"]) is int
                and p["line"] > 1 and _number(p["min_s"],86400), "target", "Use a line number and gap in seconds.")
    return data


def compare(report, goals):
    analysis = report["analysis"]
    rows = report["lines"]
    checks = {}
    for key in ("bpm","key","time_signature"):
        if key not in goals:
            continue
        if key not in analysis:
            checks[key] = "unknown"
            continue
        match = (abs(analysis[key]-goals[key]) <= goals.get("tolerance",2)
                 if key == "bpm" else analysis[key].strip().casefold() == goals[key].strip().casefold())
        checks[key] = "match" if match else "different"
    tags = {v.casefold().strip() for v in analysis.get("terms",[])+analysis.get("labels",[])}
    checks["instruments"] = {v:("unknown" if not tags else "tagged" if v.strip().casefold() in tags else "not_tagged")
                             for v in goals.get("instruments",[])}
    checks["pauses"] = []
    for p in goals.get("pause_before", []):
        n = p["line"]
        adjacent = rows[n-2:n]
        gap = None
        if len(adjacent)==2 and not any({"partial","unaligned","estimated","overlap"} & set(r["flags"]) for r in adjacent):
            gap = adjacent[1].get("gap_before_s")
        status = "unknown" if gap is None else "short" if gap < p["min_s"] else "meets_minimum"
        checks["pauses"].append(dict(line=n, gap_s=gap, status=status))
    return dict(status="evidence_only", checks=checks,
                music={k:v for k,v in analysis.items() if k != "beats"},
                timing=report["timing"], text_status=report["text_status"],
                extra_spans=report["extra_spans"], flagged_lines=[
                    dict(line=r["line"], start=r["start"], flags=r["flags"],
                         outcome=r.get("audition",{}).get("result","not_checked"))
                    for r in rows if r["flags"] or r.get("audition")])


def subtitles(report):
    def stamp(value):
        seconds, ms = divmod(round(value*1000), 1000)
        minutes, seconds = divmod(seconds,60)
        hours, minutes = divmod(minutes,60)
        return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"
    require(report["timing"] == "confirmed" and all("display" in row for row in report["lines"]),
            "timing", "Subtitles require verified timings and formal lyrics.")
    return "\n\n".join(f"{r['line']}\n{stamp(r['start'])} --> {stamp(r['end'])}\n{r['display']}"
                         for r in report["lines"]) + "\n"
