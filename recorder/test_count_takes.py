"""count_takes.py: the slower "3, 2, 1" (Dec 27). Synthetic samples only."""
import hashlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import count_takes as ct  # noqa: E402

try:
    import numpy as np
except ImportError:      # pragma: no cover
    np = None


class CountTakes(unittest.TestCase):
    def test_lines_and_names_are_the_pc_takes(self):
        """The four takes made on the PC on Dec 27 night (file names = sha1 of the English text)."""
        names = {hashlib.sha1(t.encode()).hexdigest()[:16] for t in ct.count_lines()}
        self.assertEqual(names, {"8741bb698fec4700", "c2b8843bf2002bb9", "adc2d4d7a0e2a06b", "a737a47b7a332984"})
        de = ct.said("de")
        self.assertEqual(de["Close your eyes slowly with the sound, in 3, 2, 1."],
                         "Schließ die Augen langsam mit dem Ton, in 3, 2, 1.")
        self.assertTrue(all(t.endswith("3, 2, 1.") for t in de.values()))

    @unittest.skipIf(np is None, "numpy")
    def test_numbers_one_second_apart(self):
        sr = 22050
        lead = np.ones(sr // 2, np.float32) * 1000
        clips = [np.ones(int(sr * s), np.float32) * 2000 for s in (0.4, 0.35, 0.5)]
        y = ct.assemble(lead, clips, sr)
        loud = np.flatnonzero(np.abs(y) >= 1500)
        starts = [loud[0]] + [loud[i + 1] for i in np.flatnonzero(np.diff(loud) > 1)]
        self.assertEqual(len(starts), 3)
        self.assertEqual([round((b - a) / sr, 3) for a, b in zip(starts, starts[1:])], [1.0, 1.0])
        self.assertAlmostEqual(starts[0] / sr - 0.5, ct.LEAD_GAP_S, places=2)
        self.assertAlmostEqual(len(y) / sr, 0.5 + 0.3 + 2.0 + 0.5 + 0.15, places=2)
        with self.assertRaises(ValueError):
            ct.assemble(lead, [np.ones(int(sr * 1.2), np.float32)], sr)

    def test_no_private_hosts_in_the_script(self):
        src = open(ct.__file__).read()
        for bad in ("ssh lab", "192.168.", "~/lab", "/var/home", "trolli"):
            self.assertNotIn(bad, src)


if __name__ == "__main__":
    unittest.main()
