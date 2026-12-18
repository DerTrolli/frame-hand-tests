import csv, os, tempfile, unittest, zlib, json
import numpy as np
import light_probe as lp


class T(unittest.TestCase):
    def test_stats_and_blob(self):
        im = np.full((100, 200), 40, np.uint8)
        im[10:30, 150:190] = 255
        s = lp.stats(im)
        self.assertAlmostEqual(s["blob_area"], 800 / 20000, places=3)
        self.assertGreater(s["blob_cx"], 0.7)
        self.assertEqual(s["n_blobs"], 1)

    def test_probe_take(self):
        with tempfile.TemporaryDirectory() as d:
            sd = os.path.join(d, "20261217_000000_A_x"); td = os.path.join(sd, "ref")
            os.makedirs(td)
            json.dump({"light": "A", "cameras": {"7": {"role": "slam_left"}}}, open(os.path.join(sd, "manifest.json"), "w"))
            fr = [np.full((8, 8), 50 + 100 * (i % 2), np.uint8).tobytes() for i in range(6)]
            open(os.path.join(td, "cam7.raw.z"), "wb").write(zlib.compress(b"".join(fr)))
            with open(os.path.join(td, "frames.csv"), "w") as f:
                f.write("node,seq,timestamp_ns,width,height,file_offset\n")
                for i in range(6):
                    f.write(f"7,{i},{i*1000},8,8,{i*64}\n")
            out = os.path.join(d, "o.csv")
            lp.main([d, "--out", out, "--moments", "2"])
            rows = list(csv.DictReader(open(out)))
            self.assertEqual(len(rows), 4)
            self.assertEqual(rows[0]["light"], "A"); self.assertEqual(rows[0]["role"], "slam_left")
            self.assertLess(float(rows[0]["mean"]), float(rows[1]["mean"]))


if __name__ == "__main__":
    unittest.main()
