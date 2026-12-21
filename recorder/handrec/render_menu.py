#!/usr/bin/env python3
"""Every tab screen before and after each click, as a guest would go through it (Trolli, Dec 16: "visual tests on
your side too, not just code looks fine"). Clicks go through App.click at the button's centre, the same path the
headset's clicks take. Each "before" picture marks the button about to be clicked with a red frame. Also checks every
screen for buttons that overlap or leave the tab, and labels that get cut. Needs Pillow for the contact sheet only.
Usage: render_menu.py OUT"""
import json, os, sys
HR = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HR, os.path.dirname(HR)]
import handrec as H
import canvas
import theme

# (what the person does, button id); None = a panel event instead of a click
WALK = [
    ("open the tab", None, None),
    ("Settings", "settings", None),
    ("Help improve hand tracking", "help", None),
    ("Turn on", "help_on", None),
    ("Still open", "open", None),
    ("Back", "back", None),
    ("Record my hands", "start", None),
    ("Give a name", "name_person", None),
    ("tap Person 2", "person:p2", None),
    ("keyboard opens", None, "keyboard shown p2"),
    ("type 'Alex', press the check key", None, "name p2 Alex"),
    ("keyboard reports done", None, "keyboard done p2"),
    ("Give a name again", "name_person", None),
    ("Cancel naming", "name_person", None),
    ("tap Alex", "person:p2", None),
    ("Back", "back", None),
    ("tap Alex again", "person:p2", None),
]


def specs_problems(app, screen):
    """Buttons that overlap each other or leave the tab, and labels too wide for their button."""
    out = []
    bs = app.buttons
    for b in bs:
        if b.x < 0 or b.y < 0 or b.x + b.w > theme.MENU_W or b.y + b.h > theme.MENU_H:
            out.append(f"{screen}: {b.id} leaves the tab")
        f, fs = (app.a.font(k) for k in H.Button.KINDS[b.kind][:2])
        label, sub = H.lang.tr(b.label), H.lang.tr(b.sub) if b.sub else b.sub     # as drawn (German is longer)
        if f.width(label) > b.w - 16:
            out.append(f"{screen}: {b.id} label cut {label!r}")
        if sub and fs.width(sub) > b.w - 24:            # Button.draw gives the small line w - 24 (Trolli, Dec 18:
            out.append(f"{screen}: {b.id} small line cut {sub!r}")    # "am wenigsten G..." in German)
    labels = [b.label for b in bs]
    for lb in sorted({x for x in labels if labels.count(x) > 1 and x in ("Back", "Close", "Next", "Finish")}):
        out.append(f"{screen}: two buttons say {lb!r}")
    for i, a in enumerate(bs):
        for b in bs[i + 1:]:
            if a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h:
                out.append(f"{screen}: {a.id} overlaps {b.id}")
    return out


def mark(cv, b):
    for (x, y, w, h) in ((b.x - 6, b.y - 6, b.w + 12, 6), (b.x - 6, b.y + b.h, b.w + 12, 6),
                         (b.x - 6, b.y, 6, b.h), (b.x + b.w, b.y, 6, b.h)):
        cv.rect(x, y, w, h, theme.RED)


def make_app(out):
    os.makedirs(out, exist_ok=True)
    os.environ["HANDREC_RUNTIME"] = os.path.join(out, ".rt")
    os.environ["HANDREC_PRIVATE"] = os.path.join(out, ".rt", "private")      # never the headset's real list
    os.makedirs(os.environ["HANDREC_RUNTIME"], exist_ok=True)
    app = H.App(H.Assets(H.assets_dir()), H.FakePanel(), os.path.join(out, ".root"), voice=False,
                settings=H.Settings(os.path.join(out, ".rt", "s.json")), mode=H.FakeMode(), tracker_on=True,
                is_installed=lambda t: t == "gaze")
    app.games = H.gamemodes.Store(os.path.join(out, ".rt", "games.json"))     # never the headset's real scores
    app.start_run = lambda: app.go("running")          # no recorder here: the running screen only
    app.show = lambda *a, **k: None
    return app


def walk(app, out, steps=WALK, save=True):
    """Runs the steps; returns [(label, png path or None)], problems, panel commands sent."""
    frames, problems = [], []
    app.screen = "home"

    def shot(name, label, target=None):
        cv = app.draw_screen()
        problems.extend(p for p in specs_problems(app, app.screen) if p not in problems)
        b = next((x for x in app.buttons if x.id == target), None)
        if target and b is None:
            problems.append(f"{app.screen}: no button {target}")
        if b:
            mark(cv, b)
        p = os.path.join(out, name + ".png") if save else None
        if save:
            cv.png(p, level=6)
        frames.append((label, p))
        return b

    for k, (label, bid, event) in enumerate(steps):
        if bid:
            b = shot(f"{k:02d}a", f"before: {label} ({app.screen})", bid)
            if b:
                hit = app.click(b.x + b.w // 2, b.y + b.h // 2)
                if hit != bid:
                    problems.append(f"click on {bid} hit {hit}")
        elif event:
            app.handle(event.split())
        shot(f"{k:02d}b", f"after: {label} ({app.screen})")
    return frames, problems


def every_screen(app, out, save=True):
    """Each screen once (also those the walk doesn't reach) and each of its buttons clicked from a fresh state."""
    frames, problems = [], []
    screens = ("home", "home+help", "tracker_off", "settings", "help+intro", "help", "options", "person", "height", "place", "consent", "groups",
               *(f"groups:{f}" for f, _ in H.rs.FAMILIES), "groups/standing", "groups:general/standing",
               "groups:focus/standing", "running", "done", "confirm_delete", "storage",
               "place+test", "about+test", "groups+test", "groups:general+test",
               *(f"games/{c}" for c in H.gamemodes.CHOICES), "rate", "done:game", "practice", "practice:done", "open", "open+data")

    def open_screen(s):     # "groups:focus/standing" = the Focus tick list, standing; "games/beat" = Beat chosen;
        s, test = s.replace("+test", ""), "+test" in s      # "+test" = a test-set room
        s, data = s.replace("+data", ""), "+data" in s      # "open+data" = Still open with the PC's list (made-up runs)
        app.settings.set("rooms", ["Bedroom", "Living room"])
        cov = os.path.join(H.private_dir(), H.coverage.FILE)
        os.makedirs(os.path.dirname(cov), exist_ok=True)
        if data:
            made = [dict(session=f"s{k}", person="p1", place=pl, light=li, position=po, group=g, takes=["x"],
                         date="2026-12-20") for k, (pl, li, po, g) in enumerate(
                [("bedroom", "D", "sitting", g) for g in "1 2 3 4 5 6 9 10".split()] +
                [("bedroom", "C", "sitting", g) for g in "1 2 3 4 5 6 7 8 9 10 11 12 13 14".split()] +
                [("livingroom", "C", "sitting", g) for g in "1 2 3 7 8 9 14".split()] +
                [("livingroom", "C", "standing", g) for g in "2 4 17".split()] +
                [("benchelternschlafzimmer", "C", "sitting", g) for g in "1 2 3".split()])]
            json.dump(dict(version=1, records=made), open(cov, "w"))
        elif os.path.exists(cov):
            os.remove(cov)
        s, intro = s.replace("+intro", ""), "+intro" in s   # "help+intro" = the Help area before it was turned on
        s, short = s.replace("+help", ""), "+help" in s     # "home+help" = Home with the Record shortcut
        app.settings.set("help", short or not intro)
        app.place = app.place or "livingroom"
        app.settings.set("test_rooms", [app.place] if test else [])
        name, _, pos = s.partition("/")
        if name == "games":
            app.settings.set("game", pos)
            pos = ""
        with_game = name in ("rate", "done:game")       # as self_test sets them up: a game run just ended
        app.game = H.gamemodes.Game("score", app.games, "p2", "Alex") if with_game else None
        if app.game:
            app.game.points, app.game.takes, app.game.clean = 40, 3, 2
        app.results = {"1": (3, 3, "finished")} if with_game else {}
        if with_game:
            name = name.partition(":")[0]
        app.practiced = name == "practice:done"        # the practice choice, before and after a practice run
        if name.startswith("practice"):
            name = "practice"
        app.screen, _, fam = name.partition(":")
        app.family, app.position = fam or None, pos or "sitting"
        app.selected = {g for g in H.rs.SHORT_SET if H.rs.group_available(g, app.position)}

    for s in screens:
        open_screen(s)
        cv = app.draw_screen()
        problems += specs_problems(app, s)
        if save:
            p = os.path.join(out, "screen_" + s.replace(":", "_").replace("/", "_").replace("+", "_").replace("@", "_") + ".png")
            cv.png(p, level=6)
            frames.append((f"screen {s}", p))
        for b in list(app.buttons):
            if b.id in ("quit_app", "delete_yes", "move", "lang"):     # lang: would switch the rest of the walk
                                                                        # (test_lang.py clicks it)
                continue
            open_screen(s)
            app.draw_screen()
            if not any(x.id == b.id for x in app.buttons):     # an earlier click here took it away (selection)
                continue
            hit = app.click(b.x + b.w // 2, b.y + b.h // 2)
            if hit != b.id:
                problems.append(f"{s}: click on {b.id} hit {hit}")
            try:
                app.draw_screen()
            except Exception as e:      # a click that leaves a screen that can't be drawn
                problems.append(f"{s}: after {b.id}: {type(e).__name__}: {e}")
            app.naming = False
    return frames, problems


def sheet(frames, path):
    from PIL import Image, ImageDraw
    tw, th, cols = 640, 400, 3
    rows = (len(frames) + cols - 1) // cols
    im = Image.new("RGB", (cols * tw + 20, rows * (th + 30) + 20), (255, 255, 255))
    d = ImageDraw.Draw(im)
    for k, (label, p) in enumerate(frames):
        x, y = 10 + (k % cols) * tw, 10 + (k // cols) * (th + 30)
        im.paste(Image.open(p).convert("RGB").resize((tw - 10, th - 10)), (x, y + 20))
        d.text((x, y + 4), f"{k + 1}. {label}", fill=(0, 0, 0))
    im.save(path)


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):   # never an output folder named after a flag
        sys.exit(__doc__)
    out = sys.argv[1]
    app = make_app(out)
    fr, pr = walk(app, out)
    sheet(fr, os.path.join(out, "walk.sheet.png"))
    print("panel sent:", [s for s in app.panel.sent if s.startswith("keyboard")])
    app = make_app(out)
    app.person, app.place, app.light = "p2", "room1", "C"
    app.results, app.visit_sessions = {"1": (4, 4, "finished")}, []
    fr2, pr2 = every_screen(app, out)
    sheet(fr2, os.path.join(out, "screens.sheet.png"))
    # the review screen with a made-up take: four cameras of gray gradients
    import json, review, record_poses as rp
    sdir = os.path.join(out, ".root", "20261216_130000_C_p2_room1_g1_sweep")
    t = os.path.join(sdir, "quick_palms_1")
    os.makedirs(t, exist_ok=True)
    with open(os.path.join(t, "frames.csv"), "w") as f:
        f.write("node,width,height,file_offset\n")
        for n in "0123":
            for k in range(2):
                f.write(f"{n},64,48,{k * 3072}\n")
    for n in "0123":
        with open(os.path.join(t, f"cam{n}.raw"), "wb") as f:
            f.write(bytes((x * 4 + int(n) * 40) % 256 for _ in range(48) for x in range(64)) * 2)
    rp.write_manifest(sdir, dict(finished=True, poses=[dict(id="quick_palms_1")]))
    app.visit_sessions = [sdir]
    app.act("review")
    fr3 = []
    for k, (label, bid) in enumerate([("review", None), ("first tap on camera 2", "rv:cam:1")]):
        if bid:
            app.act(bid)
        p = os.path.join(out, f"review_{k}.png")
        app.draw_screen().png(p, level=6)
        fr3.append((label, p))
        pr2 += specs_problems(app, "review")
    sheet(fr3, os.path.join(out, "review.sheet.png"))
    for p in pr + pr2:
        print("PROBLEM", p)
    print(f"{len(fr)} walk pictures, {len(fr2)} screens, {len(pr) + len(pr2)} problems")
