#!/usr/bin/env python3
"""Everything the headset says, in play order, for a list of groups: the whole script as one document, so a person
(or a reviewer with no context) reads it as a first-time user hears it (Trolli, Dec 17). Follows the happy path of
handrec.App.run_groups + record_shots auto_shot with voice start: every "yes" heard, every check passed.

    python3 handrec/dump_script.py OUT.md [groups, default 1,2,3] [sitting|standing] [p1]
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import handrec as H  # noqa: E402
import record_shots as rs  # noqa: E402
import texts  # noqa: E402


def secs(text):
    return len((text or "").split()) / rs.SPEECH_WPS


def bullets(text):
    return " / ".join(x.strip() for x in re.split(r"(?<=\.)\s+", text or "") if x.strip())


def script(groups, posture="sitting", person="p1"):
    """[(kind, text, card, seconds on screen)]; kind: app/say/you/beep/take/head."""
    shots = {s["id"]: s for s in rs.SHOTS}
    out = [("app", texts.START, "Starting · " + bullets(texts.START), max(secs(texts.START), 0))]
    briefed = False
    for g in groups:
        ids = rs.group_ids(g, person, posture)
        title = H.GROUP_TITLE[g]
        out.append(("head", f"Group {g}: {title}", "", 0))
        intro = texts.group_intro(g, title, len(rs.group_takes(g, posture)), texts.group_is_sweep(ids))
        out.append(("app", intro, "Group card · " + bullets(intro), max(secs(intro), H.min_read_s(intro))))
        if not briefed:
            briefed = True
            out.append(("say", rs.BRIEF_MAIN, "Brief card (all rules at once) · " + bullets(rs.BRIEF),
                        secs(rs.BRIEF_MAIN) + secs(rs.ANYTIME_HINT)))
            out.append(("say", rs.ANYTIME_HINT, "(same brief card)", 0))
            for line, _ in rs.PRACTICE:
                out.append(("say", line, "Practice · " + bullets(line) + " (dots show where)", secs(line) + 2.5))
        prev = None
        for sid in ids:
            s = rs.REF if sid == "ref" else shots[sid]
            piece = rs.continues(s)
            low = s.get("extra", {}).get("low") or s.get("extra", {}).get("upper") is False
            out.append(("take", f"{sid} ({'continues' if piece else 'new take'}{', upper cameras off' if low else ''})",
                        "", 0))
            if not piece and prev is not None and rs.needs_rest(prev):
                out.append(("say", rs.Session.REST, "Rest card · " + rs.Session.REST, secs(rs.Session.REST)))
            if s["text"]:
                out.append(("say", s["text"], f"{s['title']} · " + bullets(s["text"]), secs(s["text"])))
            if not piece:
                out.append(("say", rs.Session.ASK, "Ask card (stays until you say yes) · take preview + "
                            "\"Say yes · next · pause · stop\"", secs(rs.Session.ASK)))
                out.append(("you", "yes", "", 0))
                out.append(("say", "Three. Two. One." + (" Go." if s.get("script") else ""), "red 3 · 2 · 1", 3.5))
                out.append(("beep", "high beep", "", 0))
            if s.get("script"):
                steps = s["script"]
                for k, st in enumerate(steps):
                    if st[0] != "say":
                        continue
                    t = secs(st[1])
                    for nx in steps[k + 1:]:
                        if nx[0] == "say":
                            break
                        t += nx[1] if nx[0] == "wait" else 3.0 if nx[0] == "count" else 0.3
                    out.append(("say", st[1], "Recording · " + bullets(st[1]), t))
            else:
                cues = s.get("cues") or []
                for k, c in enumerate(cues):
                    end = cues[k + 1]["t"] if k + 1 < len(cues) else s["seconds"]
                    out.append(("say", c["text"], "Recording · " + bullets(c["text"]), end - c["t"]))
                if not cues and s["seconds"]:
                    out.append(("rec", f"records {s['seconds']} s", "Recording · " + bullets(s["text"]), s["seconds"]))
            if not rs.more_follow(s):
                out.append(("rec", "saved", "Saved ✓ card", 1.6))
            prev = s
        out.append(("say", "Group done.", "Group done card", secs("Group done.")))
    out.append(("app", texts.ALL_DONE, "Saved screen in the menu", 0))
    return out


def markdown(lines, groups, posture):
    md = [f"# Everything the headset says and shows: groups {', '.join(groups)}, {posture}", "",
          "Happy path: every \"yes\" heard, every check passed. Each numbered line is spoken; under it, what the "
          "floating card shows and about how long (speech at Kokoro speed 0.85 plus the pauses in the script). "
          "**App** = the menu app, *you* = what the person says.", ""]
    n = 0
    for kind, text, card, t in lines:
        if kind == "head":
            md += ["", f"## {text}", ""]
        elif kind == "take":
            md.append(f"`{text}`")
            md.append("")
        elif kind == "you":
            md.append(f"> *you: {text}*")
            md.append("")
        elif kind == "beep":
            md.append(f"> ({text})")
            md.append("")
        elif kind == "rec":
            md.append(f"> card: {card} (~{t:.0f} s)")
            md.append("")
        else:
            n += 1
            md.append(f"{n}. " + ("**App:** " if kind == "app" else "") + text)
            if card:
                md.append(f"   - card: {card}" + (f" (~{t:.0f} s)" if t else ""))
            md.append("")
    return "\n".join(md) + "\n"


if __name__ == "__main__":
    out = sys.argv[1]
    groups = (sys.argv[2] if len(sys.argv) > 2 else "1,2,3").split(",")
    posture = sys.argv[3] if len(sys.argv) > 3 else "sitting"
    person = sys.argv[4] if len(sys.argv) > 4 else "p1"
    open(out, "w").write(markdown(script(groups, posture, person), groups, posture))
    print(out)
