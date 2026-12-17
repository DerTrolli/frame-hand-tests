"""The happy-path timeline of a recording: every line the headset says, what the card shows, and about how long, for
a list of groups (follows handrec.App.run_groups + record_shots auto_shot with voice start). Used by dump_script.py
(the whole script as a document) and by the menu's time estimates (Dec 17: the menu said 2-3 minutes for groups 7 and
8, the real run took over 10 minutes, because the old estimate counted only clips and words)."""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import record_shots as rs  # noqa: E402
import texts  # noqa: E402

GROUP_TITLE = {k: t for k, t, _ in rs.GROUPS}

# What the script does not show. Calibrated on Trolli's Dec 17 17:44-18:02 run (groups 1, 2, 3, 7, 8 with the brief:
# 17.9 minutes real, these give 18.5; per group within 6-12 s). The old count (clips + words) said 14.4 + no brief.
GROUP_START_S = 12.0    # per group: recorder start, cameras connect, tracker off, light check
TAKE_WAIT_S = 6.0       # per new take: the person gets into the pose and answers "yes", the check after the take
PART_WAIT_S = 2.0       # per continuing part: pause between pieces


def min_read_s(text):
    """Seconds a card with this text stays up at least: about 4 words a second plus a moment to look (Dec 17)."""
    return 1.5 + len((text or "").split()) / 4.0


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
        title = GROUP_TITLE[g]
        out.append(("head", f"Group {g}: {title}", "", 0))
        intro = texts.group_intro(g, title, len(rs.group_takes(g, posture)), texts.group_is_sweep(ids))
        out.append(("app", intro, "Group card · " + bullets(intro), max(secs(intro), min_read_s(intro))))
        hands = not all(shots[i].get("extra", {}).get("no_hands") for i in ids if i != "ref")
        if not briefed and hands:      # never before No hands (Trolli, Dec 17)
            briefed = True
            out.append(("say", rs.SKIP_HINT + " " + rs.BRIEF_MAIN, "Brief card (all rules at once) · " + bullets(rs.BRIEF),
                        secs(rs.SKIP_HINT) + secs(rs.BRIEF_MAIN) + secs(rs.ANYTIME_HINT)))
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


def _is_brief(card):
    return card.startswith(("Brief", "(same brief", "Practice"))


def brief_seconds():
    """The one-time brief and practice at the start of a visit."""
    return sum(t for _, _, card, t in script([rs.GROUPS[0][0]]) if _is_brief(card))


def group_seconds(g, posture="sitting", person="p1"):
    """Wall-clock seconds of one group on the happy path, without the brief, plus what the script can't show
    (recorder start, getting into the pose, answering yes)."""
    lines = script([g], posture or "sitting", person)
    talk = sum(t for kind, _, card, t in lines if not _is_brief(card) and not card.startswith("Starting"))
    takes = sum(1 for kind, text, _, _ in lines if kind == "take" and "new take" in text)
    parts = sum(1 for kind, text, _, _ in lines if kind == "take" and "continues" in text)
    return talk + GROUP_START_S + TAKE_WAIT_S * takes + PART_WAIT_S * parts


def visit_seconds(groups, posture="sitting", briefed=False):
    return sum(group_seconds(g, posture) for g in groups) + (0 if briefed else brief_seconds())
