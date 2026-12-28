"""voicecmd replay: German speech through the eye run's real listener rule (eye thread, Dec 26: the PC's
683-line check used our own lines, which the app ignores while it speaks, and the looser per-phrase pick)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang  # noqa: E402
import voicecmd  # noqa: E402


class Fake:
    """A recognizer that returns script[k] = (final or None, partial) for chunk k, then nothing. reset() drops
    the rest of the phrase being heard (up to and with its final), as Vosk's Reset does."""
    def __init__(self, script):
        self.script, self.k = list(script), 0

    def __call__(self, chunk):
        out = self.script[self.k] if self.k < len(self.script) else (None, "")
        self.k += 1
        return out

    def reset(self):
        j = self.k
        while j < len(self.script) and self.script[j][0] is None and self.script[j][1]:
            j += 1
        if j < len(self.script) and self.script[j][0] is not None and j > self.k - 1 and self.k > 0:
            self.script[self.k:j + 1] = [(None, "")] * (j + 1 - self.k)


def fake(script):
    return Fake(script)


def chunks(n):
    return b"\0" * (4000 * n)


class Replay(unittest.TestCase):
    def setUp(self):
        self.was = lang.current()
        lang.set_current("de")

    def tearDown(self):
        lang.set_current(self.was)

    def test_a_word_alone_in_the_partials_counts_once(self):
        f = fake([(None, "pause")] * 6 + [("pause", "")])
        hits = voicecmd.replay_file(f, chunks(8), reset=f.reset)
        self.assertEqual([h for _, h in hits], ["pause"])
        self.assertEqual(hits[0][0], 0.5)       # the 4th chunk of 0.125 s

    def test_a_short_flash_or_a_word_inside_a_phrase_does_not(self):
        script = [(None, "pause")] * 2 + [(None, "[unk] pause")] * 3 + [("[unk] pause weiter", "")]
        self.assertEqual(voicecmd.replay_file(fake(script), chunks(7)), [])

    def test_weiter_is_next_and_stop_does_nothing_in_an_eye_run(self):
        hits = voicecmd.replay_file(fake([("weiter", ""), (None, ""), ("stopp", "")]), chunks(3))
        self.assertEqual([h for _, h in hits], ["next"])


class Confidence(unittest.TestCase):
    """Eye runs with --voice-pause (Dec 27 eve: a German video in the room paused a run three times): only finished
    phrases count, every word at least min_conf sure; every finished phrase is reported with its confidences."""

    def test_unsure_words_and_partials_do_not_count(self):
        def final(text, conf):
            return dict(text=text, result=[dict(word=w, conf=conf) for w in text.split()]), ""
        script = [(None, "pause")] * 6 + [final("pause", 0.62), final("next", 0.99), final("pause", 0.97)]
        heard = []
        hits = voicecmd.replay_file(fake(script), chunks(len(script)), min_conf=0.95, heard=heard)
        self.assertEqual([h for _, h in hits], ["next", "pause"])         # the partials and the 0.62 never
        self.assertEqual([(t, w, hit) for _, t, w, hit in heard],
                         [("pause", [("pause", 0.62)], None), ("next", [("next", 0.99)], "next"),
                          ("pause", [("pause", 0.97)], "pause")])

    def test_no_confidence_is_not_sure(self):
        hits = voicecmd.replay_file(fake([("pause", "")]), chunks(1), min_conf=0.95)
        self.assertEqual(hits, [])
        hits = voicecmd.replay_file(fake([("pause", "")]), chunks(1))   # the hand app's rule is unchanged
        self.assertEqual([h for _, h in hits], ["pause"])


if __name__ == "__main__":
    unittest.main()
