"""Render whole takes frame by frame (every cue, +0.5 s mid-move, +3 s, saving, kept) and one contact sheet per take,
for a design review of the card as a sequence (style sheet checklist). Needs Pillow. Usage: render_takes.py OUT"""
import os, sys, time, json
HR = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HR, os.path.dirname(HR)]
import handrec as H
import record_shots as rs
from PIL import Image, ImageDraw

if len(sys.argv) < 2 or sys.argv[1].startswith("-"):     # Dec 17: "--help" became a 47 MB output folder
    sys.exit(__doc__)
OUT = sys.argv[1]
POSTURE = sys.argv[2] if len(sys.argv) > 2 else None     # "standing": the standing twins
os.makedirs(OUT, exist_ok=True)
os.environ["HANDREC_RUNTIME"] = os.path.join(OUT, ".rt")
os.makedirs(os.path.join(OUT, ".rt"), exist_ok=True)
app = H.App(H.Assets(H.assets_dir()), H.FakePanel(), os.path.join(OUT, ".root"), voice=False,
            settings=H.Settings(os.path.join(OUT, ".rt", "s.json")), mode=H.FakeMode(), tracker_on=True, is_installed=lambda t: False)
app.person, app.place, app.light = "p1", "room1", "C"
app.position = POSTURE or "sitting"
app.gl = os.environ.get("RENDER_GL", "1") == "1"     # GL pictures: gliding dots and the preview walk
shots = {s["id"]: s for s in rs.SHOTS}
index = []

def frame(take_dir, n, label, st, gp, now):
    p = os.path.join(take_dir, f"{n:02d}.png")
    app.draw_card(st, gp, now=now).png(p, level=6, radius=H.App.CARD_RADIUS)
    return (p, label)

def sheet(frames, path, title):
    tw, th, cols = 560, 300, 3
    rows = (len(frames) + cols - 1) // cols
    im = Image.new("RGB", (cols * tw + 20, rows * (th + 30) + 50), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.text((10, 10), title, fill=(0, 0, 0))
    for k, (p, label) in enumerate(frames):
        x, y = 10 + (k % cols) * tw, 40 + (k // cols) * (th + 30)
        im.paste(Image.open(p).convert("RGB").resize((tw - 10, th - 10)), (x, y + 20))
        d.text((x, y + 4), f"{k + 1}. {label}", fill=(0, 0, 0))
    im.save(path)

for g in [k for k, _, _ in rs.GROUPS if rs.group_available(k, POSTURE)]:
    ids = rs.group_ids(g, "p1", POSTURE)
    for i, sid in enumerate(ids):
        if sid == "ref" and g != "1":
            continue
        sh = shots.get(sid)
        td = os.path.join(OUT, f"g{g}_{i:02d}_{sid}")
        os.makedirs(td, exist_ok=True)
        app._dots = {}
        t, fr, n = 1000.0, [], 0
        base = dict(group=g, shot=sid, total=len(ids), index=i + 1, kept=i)
        gp = (int(g), 6)
        def add(label, st, dt=0.0):
            global n
            fr.append(frame(td, n, label, st, gp, t + dt)); n += 1
        if sid == "ref":
            add("starting", dict(base, phase="starting", since=t - 3))
            add("brief", dict(base, phase="brief", text=rs.BRIEF, since=t - 20))
            for line, dots in rs.PRACTICE:
                add("practice", dict(base, phase="practice", shot="practice", title="Practice", text=line,
                                     hands={"left": "practice", "right": "practice"}, targets=dots, since=t - 2))
            add("ref ready", dict(base, phase="ready", hands={}, instruction=rs.REF["text"]))
            add("ref recording", dict(base, phase="recording", hands={}, instruction=rs.REF["text"], seconds=5, since=t - 2))
        elif sh.get("targets"):
            cues = [c["text"] for c in sh["cues"]]
            st0 = dict(base, staged=True, title=sh["title"], hands=sh["hands"], instruction=sh["text"], cues=cues,
                       says=len(cues), part=sh["extra"].get("part"), parts=sh["extra"].get("parts"),
                       piece=rs.continues(sh))
            more = rs.more_follow(sh)
            if not rs.continues(sh):
                prev = shots.get(ids[i - 1]) if i > 0 else None
                tired = bool(prev and rs.needs_rest(prev))
                add("asking" + (" after a tiring part (rest)" if tired else ""),
                    dict(st0, phase="asking", targets=sh.get("start_targets"), rest=tired))
                add("asking, preview +1.6 s", dict(st0, phase="asking", targets=sh.get("start_targets"),
                                                    rest=tired), 1.6)
            add("ready / setup said", dict(st0, phase="ready", targets=sh.get("start_targets")))
            since = t
            for c in range(len(cues)):
                tg = sh["targets"][c]
                st = dict(st0, phase="recording", cue=c, since=since, targets=tg)
                add(f"cue {c + 1} start (dots move)", st, 0.0)
                add(f"cue {c + 1} +0.5 s", st, 0.5)
                add(f"cue {c + 1} +3 s", st, 3.0)
                if c == 0 and not rs.continues(sh):
                    add("count 3-2-1", dict(st, step="count"), 3.5)
                t += 6.0
            add("saving", dict(st0, phase="saving", cue=len(cues) - 1, more=more, targets=sh["targets"][-1]))
            add("kept", dict(st0, phase="kept", more=more, targets=sh["targets"][-1]))
        else:
            st0 = dict(base, hands=sh["hands"], instruction=sh["text"], seconds=sh.get("seconds", 5))
            if i == 1:
                add("group intro", dict(base, phase="intro", shot=sid, index=0, kept=0, hands={},
                                        instruction=H.texts.group_intro(g, H.GROUP_TITLE[g], len(H.GROUP_IDS[g]), True)))
            add("asking (voice start)", dict(st0, phase="asking"))
            add("ready", dict(st0, phase="ready"))
            add("waiting: show", dict(st0, phase="waiting", hint="show"))
            add("countdown", dict(st0, phase="countdown"))
            for k in range(3):
                add(f"recording +{k}s (frame {k})", dict(st0, phase="recording", since=t), k * 0.8 + 0.1)
            add("recorded ok", dict(st0, phase="recorded", ok=True))
            add("kept", dict(st0, phase="kept"))
        name = os.path.basename(td)
        sheet(fr, os.path.join(OUT, name + ".sheet.png"), f"Group {g}  take {i}: {sid}  ({len(fr)} frames)")
        index.append(dict(take=name, frames=[l for _, l in fr]))
# a camera-lost alert and stop
td = os.path.join(OUT, "z_alerts"); os.makedirs(td, exist_ok=True)
sh = shots["quick_backs_1"]; fr = []
st0 = dict(group="2", shot="quick_backs_1", total=3, index=4, kept=3, staged=True, title=sh["title"], hands=sh["hands"],
           cues=[c["text"] for c in sh["cues"]], says=7, part=1, parts=2, targets=sh["targets"][2])
fr.append(frame(td, 0, "camera lost", dict(st0, phase="camera_lost"), (1, 6), 1000.0))
fr.append(frame(td, 1, "stopped", dict(st0, phase="stopped"), (1, 6), 1000.0))
fr.append(frame(td, 3, "paused", dict(st0, phase="paused"), (1, 6), 1000.0))
fr.append(frame(td, 2, "group finished", dict(st0, phase="finished", index=7), (1, 6), 1000.0))
sheet(fr, os.path.join(OUT, "z_alerts.sheet.png"), "Alerts and endings")
json.dump(index, open(os.path.join(OUT, "index.json"), "w"), indent=1)
print(len(index), "takes")
