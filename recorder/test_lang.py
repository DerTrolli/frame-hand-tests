"""Languages (lang.py, lang_de.json): every line a person sees or hears has a German text, it fits, it uses only
characters the font has, and the German voice never says a command word the English line doesn't (the microphone
hears our own speaker). Run: python3 -m pytest recorder/test_lang.py"""
import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
HR = os.path.join(HERE, "handrec")
sys.path[:0] = [HERE, HR]
import lang  # noqa: E402

DE = lang.table("de")
CMD_EN = {"yes", "next", "again", "stop", "pause"}


def command_words(text, code):
    words = re.findall(r"[a-zäöüß]+", text.lower())
    return {lang.command_words(code).get(w) for w in words} - {None}


def setUpModule():
    lang.reset()


class Table(unittest.TestCase):
    # German leaves the count out on purpose ("Alle 0 gerade aufgenommenen Sitzungen von ..." read badly)
    DROPS_COUNT = {"All # sessions of {} recorded just now are deleted from the headset."}

    def test_slots_match(self):
        """Every "#" (number) and "{}" (typed name) of the English key is in the German text."""
        for en, de in DE.items():
            if en.endswith("|1"):       # the singular may say "Ein" instead of the number
                self.assertTrue(en[:-2] in DE or en[:-2] + "." in DE, f"{en}: singular of a key that does not exist")
                self.assertLessEqual(len(re.findall(r"#\d?", de)), en.count("#"), en)
            elif en in self.DROPS_COUNT:
                self.assertEqual(len(re.findall(r"#\d?", de)), 0, en)
            else:
                self.assertEqual(en.count("#"), len(re.findall(r"#\d?", de)), en)
            self.assertEqual(en.count("{}"), de.count("{}"), en)

    def test_font_has_every_character(self):
        import theme
        for en, de in DE.items():
            bad = {c for c in de if c not in theme.CHARS}
            self.assertFalse(bad, f"{de!r} uses {bad}")

    def test_english_is_untouched(self):
        self.assertEqual(lang.tr("Hands down.", "en"), "Hands down.")
        self.assertEqual(lang.tr("Take 3 of 8", "en"), "Take 3 of 8")

    def test_numbers_bullets_and_names(self):
        self.assertEqual(lang.tr("Take 3 of 8", "de"), DE["Take # of #"].replace("#", "3", 1).replace("#", "8", 1))
        self.assertEqual(lang.tr("1 sessions", "de"), "1 Sitzung")
        self.assertEqual(lang.tr("2 sessions", "de"), "2 Sitzungen")
        self.assertEqual(lang.tr("1.3 m", "de"), "1,3 m")
        self.assertEqual(lang.tr("Trolli Tools 0.4.1", "de"), "Trolli Tools 0.4.1")
        self.assertEqual(lang.tr("Hands down", "de"), DE["Hands down."][:-1])      # a bullet: no full stop
        self.assertEqual(lang.tr("Tuck long hair behind your ears", "de"), DE["Tuck long hair behind your ears."][:-1])
        self.assertEqual(lang.tr("Saved: Alex.", "de"), DE["Saved: {}."].replace("{}", "Alex"))
        self.assertEqual(lang.tr("Group 1 · Palms", "de"), DE["Group #"].replace("#", "1") + " · " + DE["Palms"])
        de = lang.tr("Hands down.", "de")
        self.assertEqual(lang.tr(de, "de"), de)        # a translated (wrapped) line drawn again stays as it is


class Spoken(unittest.TestCase):
    def setUp(self):
        import make_voice
        self.texts = make_voice.all_texts()
        lang.reset()        # misses are noted on the first lookup only

    def test_every_spoken_line_has_german(self):
        said = [lang.tr(t, "de") for t in self.texts]
        self.assertFalse(sorted(lang.MISSES), "lines without German: add them to lang_de.json")
        self.assertEqual(len(said), len(self.texts))

    def test_no_command_word_the_english_line_does_not_say(self):
        """A German line saying "weiter" where the English one says no "next" would skip the brief by itself."""
        for t in self.texts:
            extra = command_words(lang.tr(t, "de"), "de") - command_words(t, "en")
            self.assertFalse(extra, f"{lang.tr(t, 'de')!r} says {extra}, its English line does not: {t!r}")

    def test_guard_follows_the_language(self):
        import record_shots as rs
        old = os.environ.get("HANDREC_LANG")
        try:
            lang.set_current("de")
            for t in self.texts:
                said = (command_words(lang.tr(t, "de"), "de") | command_words(t, "en")) & {"stop", "pause", "next"}
                self.assertEqual(set(rs.spoken_commands(t)), said, t)   # English too: fallback audio (review B2)
            self.assertIn("stop", rs.spoken_commands("Say stop again to end, or yes to go on."))
        finally:
            lang.set_current(old or "en")


class Titles(unittest.TestCase):
    def test_group_and_take_titles_fit(self):
        """Menu tiles cut at about 13 characters (STYLE.md 8). Take titles may run longer than the English: clear
        words (Handrücken, not Rücken) beat the 16 characters there, and the card head has a smaller font."""
        import record_shots as rs
        lang.reset()
        for _, title, _ in rs.GROUPS:
            self.assertLessEqual(len(lang.tr(title, "de")), 13, title)
        for s in rs.SHOTS:
            if s.get("title"):
                self.assertNotIn(s["title"], lang.MISSES)
                en = re.sub(r" \(\d+/\d+\)$", "", s["title"])       # "(1/2)" is the same in both
                self.assertLessEqual(len(lang.tr(en, "de")), max(20, len(en) + 8), s["title"])   # card head shrinks


class Voice(unittest.TestCase):
    def test_voice_file_picks_the_language_folder(self):
        import record_poses as rp
        with tempfile.TemporaryDirectory() as d:
            old = dict(os.environ)
            try:
                os.environ["FHT_VOICE_DIR"] = d
                lang.set_current("de")
                name = os.path.basename(rp.voice_file("Hands down."))
                open(os.path.join(d, name), "wb").close()
                self.assertEqual(rp.voice_file("Hands down."), os.path.join(d, name))   # no German yet: English
                os.makedirs(os.path.join(d, "de"))
                open(os.path.join(d, "de", name), "wb").close()
                self.assertEqual(rp.voice_file("Hands down."), os.path.join(d, "de", name))
                lang.set_current("en")
                self.assertEqual(rp.voice_file("Hands down."), os.path.join(d, name))
            finally:
                os.environ.clear()
                os.environ.update(old)

    def test_switch_after_drawing_english(self):
        """A card wrapped in English, then the Deutsch button: the same text must come out German (review, Dec 17)."""
        import canvas
        import subprocess
        old = os.environ.get("HANDREC_LANG")
        with tempfile.TemporaryDirectory() as d:
            subprocess.run([sys.executable, os.path.join(HR, "make_assets.py"), "fonts", d], check=True,
                           capture_output=True)
            f = canvas.Font(d, "body")
            try:
                lang.set_current("en")
                self.assertEqual(f.wrap("Hands down.", 900), ["Hands down."])
                lang.set_current("de")
                self.assertEqual(f.wrap("Hands down.", 900), [DE["Hands down."]])
                self.assertEqual(lang.tr("Hands down."), DE["Hands down."])
                lang.set_current("en")
                self.assertEqual(f.wrap("Hands down.", 900), ["Hands down."])
            finally:
                lang.set_current(old or "en")

    def test_typed_names_stay(self):
        self.assertEqual(lang.tr("Saved: Back.", "de"), DE["Saved: {}."].replace("{}", "Back"))

    def test_german_command_words(self):
        import voicecmd as vc
        self.assertEqual(vc.pick("ja", code="de"), "yes")
        self.assertEqual(vc.pick("weiter", code="de"), "next")
        self.assertEqual(vc.pick("nochmal", code="de"), "again")
        self.assertEqual(vc.pick("stopp", code="de"), "stop")
        self.assertEqual(vc.pick("pause", code="de"), "pause")
        self.assertIsNone(vc.pick("ja", code="en"))
        self.assertEqual(vc.pick("yes", code="en"), "yes")
        lis = vc.Listener(recognizer=lambda d: None, audio=None)
        lis.open = True
        lis.inject("stop now")          # one word only, as before the change
        self.assertTrue(lis.heard.empty())
        old = os.environ.get("HANDREC_LANG")
        try:
            lang.set_current("de")
            lis.inject("yes")           # the desk FIFO speaks English in German runs too (review B3)
            lis.inject("ja")
            self.assertEqual([lis.heard.get_nowait(), lis.heard.get_nowait()], ["yes", "yes"])
        finally:
            lang.set_current(old or "en")
        self.assertEqual(set(vc.spoken_words(code="de")), {"ja", "weiter", "nochmal", "stopp", "stop", "pause"})
        self.assertTrue(vc.default_model("de").endswith("vosk-model-de"))
        self.assertTrue(vc.default_model("en").endswith("vosk-model"))

    def test_german_word_alone_counts_at_any_time(self):
        import voicecmd as vc
        old = os.environ.get("HANDREC_LANG")
        try:
            lang.set_current("de")
            lis = vc.Listener(recognizer=lambda d: None, audio=None)
            self.assertEqual(lis.clear_word("stopp", ""), "stop")
            self.assertEqual(lis.clear_word("pause", ""), "pause")
            self.assertIsNone(lis.clear_word("weiter", ""))           # only during the brief/practice
            lis.on_next = lambda: None
            self.assertEqual(lis.clear_word("weiter", ""), "next")
            self.assertIsNone(lis.clear_word("ja stopp", ""))
        finally:
            lang.set_current(old or "en")


class Kit(unittest.TestCase):
    def test_language_files_are_packed(self):
        pkg = open(os.path.join(HR, "package.sh")).read()
        self.assertIn('"$rec"/lang.py', pkg)
        self.assertIn('"$rec"/lang_*.json', pkg)
        self.assertIn("vosk-model-de", pkg)
        self.assertIn("--lang de --piper", pkg)


class Screens(unittest.TestCase):
    """Every screen and card in German: no English left (names excepted), no cut or overlapping labels."""

    @classmethod
    def setUpClass(cls):
        import subprocess
        cls.assets = tempfile.mkdtemp()
        subprocess.run([sys.executable, os.path.join(HR, "make_assets.py"), "fonts", cls.assets], check=True,
                       capture_output=True)

    def test_german_walk(self):
        import handrec as H
        import render_menu as R
        old = dict(os.environ)
        H.assets_dir = lambda: self.assets
        try:
            os.environ["HANDREC_LANG"] = "de"
            lang.reset()
            with tempfile.TemporaryDirectory() as out:
                app = R.make_app(out)
                app.settings.set("lang", "de")
                lang.set_current("de")
                _, problems = R.walk(app, out, save=False)
                every = R.every_screen(app, out, save=False)
                problems += every[1] if isinstance(every, tuple) else []

                class A:
                    pass
                A.out, A.root = os.path.join(out, "r"), os.path.join(out, "root")
                self.assertEqual(lang.current(), "de")      # still German after every click
                H.cmd_render(A)
                self.assertEqual(lang.current(), "de")
            self.assertEqual(problems, [])
            left = {m for m in lang.MISSES if not re.fullmatch(r"((Alex|Trolli)\.?|room\d+)", m)}
            self.assertFalse(sorted(left), "drawn in English: add them to lang_de.json")
        finally:
            os.environ.clear()
            os.environ.update(old)

    def test_group_tiles_keep_their_number(self):
        """The menu drops "14." when the tile label is too wide (Trolli saw "Hände nutzen" without it, Dec 18)."""
        import handrec as H
        import record_shots as rs
        f = H.Assets(self.assets).font("btn")
        for g, title, _ in rs.GROUPS:
            self.assertLessEqual(f._width(f"{g}. " + lang.tr(title, "de")), 275 - 24, title)

    def test_language_button(self):
        import handrec as H
        import render_menu as R
        H.assets_dir = lambda: self.assets
        old = os.environ.get("HANDREC_LANG")
        try:
            with tempfile.TemporaryDirectory() as out:
                lang.set_current("en")
                app = R.make_app(out)
                app.screen = "home"
                app.draw_screen()
                b = next(x for x in app.buttons if x.id == "lang")
                self.assertEqual(b.label, "Deutsch")        # named in itself, so a guest finds it
                app.act("lang")
                self.assertEqual((lang.current(), app.settings["lang"]), ("de", "de"))
                app.draw_screen()
                self.assertEqual(next(x for x in app.buttons if x.id == "lang").label, "English")
                self.assertEqual(json.load(open(app.settings.path))["lang"], "de")
                app.screen = "settings"
                app.draw_screen()
                self.assertFalse([x for x in app.buttons if x.id == "lang"])     # home only (Back sits there)
        finally:
            lang.set_current(old or "en")


if __name__ == "__main__":
    unittest.main()
