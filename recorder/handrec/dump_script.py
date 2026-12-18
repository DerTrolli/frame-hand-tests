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
from timeline import script  # noqa: E402,F401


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
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):   # never an output folder named after a flag
        sys.exit(__doc__)
    out = sys.argv[1]
    groups = (sys.argv[2] if len(sys.argv) > 2 else "1,2,3").split(",")
    posture = sys.argv[3] if len(sys.argv) > 3 else "sitting"
    person = sys.argv[4] if len(sys.argv) > 4 else "p1"
    open(out, "w").write(markdown(script(groups, posture, person), groups, posture))
    print(out)
