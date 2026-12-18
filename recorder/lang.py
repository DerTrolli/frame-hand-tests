"""Languages of the hand recording app (Trolli, Dec 17: guests who speak no English must be able to record).

English stays the key everywhere: the code, the logs, the card state, ghost.py's word rules and the voice file names
all use the English text. Only what a person sees or hears is translated, at the last moment:
  * canvas.Canvas.text/paragraph draw tr(text),
  * record_poses.voice_file picks voice/<lang>/ (same file name: a hash of the English line, German audio inside),
  * voicecmd listens for the language's own command words and maps them back to the English ones.

The tables are lang_<code>.json next to this file: English unit -> translation. A unit is a whole line, a sentence,
or one "·"-separated piece. "#" stands for a number in the same order ("#1", "#2" when a language reorders them),
"{}" for a name the person typed. "<key>|1" is the text for a count of 1 (German singular);
with several numbers "<key>|n1" (n = not 1) names which of them is 1, and wins over "|1".
Lines with nothing in the table are drawn in English and noted in MISSES (test_lang checks there are none).
"""
import json
import os
import re

LANGS = (("en", "English"), ("de", "Deutsch"))
DEFAULT = "en"
HERE = os.path.dirname(os.path.abspath(__file__))

# the words a person says, per language: spoken word -> the English command word the code uses
COMMANDS = {
    "en": {"yes": "yes", "next": "next", "again": "again", "stop": "stop", "pause": "pause"},
    "de": {"ja": "yes", "weiter": "next", "nochmal": "again", "stopp": "stop", "stop": "stop", "pause": "pause"},
}
# Shown as they are in every language (proper names, the language names on the language button, letters)
KEEP = {"Trolli Tools", "SteamVR", "L", "R", "English", "Deutsch", "✓", "·", "…", "—"}

_TABLES = {}
MISSES = set()
_NUM = re.compile(r"\d+(?:[.,]\d+)?")
_SLOT = re.compile(r"#(\d?)")
_SENTENCE = re.compile(r'(?<=[.!?])\s+(?=["„A-Z0-9])')


def current():
    """The language of this run: HANDREC_LANG (the app sets it from its settings, and the recorder it starts
    inherits it)."""
    code = os.environ.get("HANDREC_LANG") or DEFAULT
    return code if code in dict(LANGS) else DEFAULT


def set_current(code):
    os.environ["HANDREC_LANG"] = code if code in dict(LANGS) else DEFAULT


def table(code):
    if code not in _TABLES:
        path = os.path.join(HERE, f"lang_{code}.json")
        try:
            with open(path, encoding="utf-8") as f:
                _TABLES[code] = json.load(f)
        except (OSError, ValueError):
            _TABLES[code] = {}
    return _TABLES[code]


def _fill(text, nums):
    nums = [n.replace(".", ",") for n in nums]     # 1,3 m and 0,5 GB (only other languages get here)
    it = iter(nums)

    def slot(m):
        if m.group(1):
            k = int(m.group(1)) - 1
            return nums[k] if k < len(nums) else m.group(0)
        return next(it, "#")
    return _SLOT.sub(slot, text)


def _exact(s, t):
    if s in t:
        return t[s]
    nums = _NUM.findall(s)
    if nums:
        key = _NUM.sub("#", s)
        shape = key + "|" + "".join("1" if n == "1" else "n" for n in nums)   # "|n1": only the 2nd number is 1
        if len(nums) > 1 and shape in t:        # ("3 Posen in 1 Gruppe", Trolli's done screen, Dec 18)
            return _fill(t[shape], nums)
        if "1" in nums and key + "|1" in t:     # "1 Sitzung", not "1 Sitzungen": "<key>|1" is the singular
            return _fill(t[key + "|1"], nums)
        if key in t:
            return _fill(t[key], nums)
    return None


_WILD = {}


def _wild(s, t):
    """Keys with "{}" hold a name or text the person or the system supplied ("Saved: {}." matches "Saved: Alex.");
    "#" in them is a number, as elsewhere. Names and numbers go back in their own order."""
    pats = _WILD.get(id(t))
    if pats is None:
        pats = []
        for k, v in t.items():
            if "{}" in k:
                rx = re.escape(k).replace(r"\{\}", "(?P<n{}>.+?)").replace(r"\#", "(?P<d{}>[0-9]+(?:[.,][0-9]+)?)")
                i = iter(range(100))
                rx = re.sub(r"\{\}", lambda m: str(next(i)), rx)
                pats.append((re.compile("^" + rx + "$"), v))
        _WILD[id(t)] = pats
    for rx, v in pats:
        m = rx.match(s)
        if m:
            groups = sorted(m.groupdict().items(), key=lambda kv: int(kv[0][1:]))
            # a typed name stays as it is ("Back" is a name there); a "who" line inside is translated piece by
            # piece ("Person 3 · Bedroom · sitting"), and what it can't translate is a name, not a miss
            names = iter([_tr(g, t, note=False) if " · " in g else g for k, g in groups if k[0] == "n"])
            nums = [g for k, g in groups if k[0] == "d"]
            return _fill(re.sub(r"\{\}", lambda _: next(names, "{}"), v), nums)
    return None


_PART = re.compile(r"^(.*\S) (\(\d+/\d+\))$")      # take titles: "Palms (1/2)"


def _unit(s, t):
    out = _exact(s, t)
    if out is None:
        out = _wild(s, t)
    if out is None and _PART.match(s):
        base, part = _PART.match(s).groups()
        out = _unit(base, t)
        out = out and out + " " + part
    if out is None and s[-1:] not in ".!?:":     # card bullets drop the full stop of the spoken sentence
        full = _exact(s + ".", t)
        if full is not None:
            out = full[:-1] if full.endswith(".") else full
    return out


def _tr(s, t, note=True):
    core = s.strip()
    if not core or core in KEEP or core.startswith("Trolli Tools ") or not re.search(r"[A-Za-z]", core):
        return s
    lead, trail = s[:len(s) - len(s.lstrip())], s[len(s.rstrip()):]
    out = _unit(core, t)
    if out is None:
        parts = _SENTENCE.split(core)
        if len(parts) > 1:
            out = " ".join(_tr(p, t, note) for p in parts)
        elif " · " in core:
            out = " · ".join(_tr(p, t, note) for p in core.split(" · "))
        elif core.startswith("• "):
            out = "• " + _tr(core[2:], t, note)
        else:
            if note:
                MISSES.add(core)
            out = core
    return lead + out + trail


_DONE = {}          # language -> {English text: translation}
_OUT = {}           # language -> every translated text and every line wrapped from one: drawn again, they stay


def mark(lines, code=None):
    """Lines made from translated text (Font.wrap): Canvas.text must not look them up again. English marks nothing."""
    code = code or current()
    if code != "en":
        _OUT.setdefault(code, set()).update(lines)


def reset():
    """Forget cached translations and misses (tests, and a changed table)."""
    _DONE.clear()
    _OUT.clear()
    _WILD.clear()
    MISSES.clear()


def tr(text, code=None):
    """What a person sees or hears for this English text, in the language of this run."""
    code = code or current()
    if code == "en" or not text:
        return text
    out = _OUT.setdefault(code, set())
    if text in out:
        return text
    cache = _DONE.setdefault(code, {})
    if text not in cache:
        cache[text] = _tr(text, table(code))
        out.add(cache[text])
    return cache[text]


def voice_subdir(code=None):
    """Voice files of a language live in voice/<code>/ (English: voice/ itself, as before)."""
    code = code or current()
    return "" if code == "en" else code


def command_words(code=None):
    return COMMANDS.get(code or current(), COMMANDS["en"])
