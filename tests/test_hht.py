import contextlib, io, json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "tests"))
import hht  # noqa: E402
import mock_comfy  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "wan22_i2v_api_sample.json"


class TestHHT(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.srv, self.state = mock_comfy.start()
        self.cfg_path = self.tmp / "hht.config.json"
        self.cfg_path.write_text(json.dumps({
            "comfy_host": f"http://127.0.0.1:{self.srv.server_address[1]}",
            "workflow": str(FIX), "output_dir": "renders", "accepted_dir": "accepted", "sets_dir": "sets"}))
        self.start = self.tmp / "start.png"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=green:s=160x96",
                        "-frames:v", "1", str(self.start)], check=True)

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); shutil.rmtree(self.tmp, ignore_errors=True)

    def run_hht(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = hht.main(["--config", str(self.cfg_path), *args])
        return rc, out.getvalue()

    def test_detection(self):
        wf = json.loads(FIX.read_text())
        f = hht.detect_nodes(wf)
        self.assertEqual((f["image"], f["positive"], f["negative"], f["size"]), ("52", "6", "7", "50"))
        self.assertEqual(sorted(f["seeds"]), [("57", "noise_seed"), ("58", "noise_seed")])
        self.assertEqual(f["outputs"], ["61"])

    def test_classify(self):
        fam = hht.load_families()
        self.assertEqual(hht.classify("Close-up on her hands holding a ring", fam)[0][0], "detail")
        self.assertEqual(hht.classify("She runs through the forest, he follows", fam)[0][0], "movement")

    def test_prompt_skips_empty_parts(self):
        cfg = hht.load_config(str(self.cfg_path))
        self.assertEqual(hht.build_prompt(cfg, {"style": "Film"}, "A bird lands."), "A bird lands. Film.")

    def test_rejects_blank_lines(self):
        seq = self.tmp / "s.txt"; seq.write_text(f"# start: {self.start}\n___\n")
        rc, out = self.run_hht("render", str(seq), "--dry-run")
        self.assertEqual(rc, 1); self.assertIn("___", out)

    def test_render_review_end_to_end(self):
        seq = self.tmp / "my scene.txt"
        seq.write_text(f"# depart: {self.start}\n# cadrage: Slow push-in\n# seed: 10\nA leaf falls\nThe wind rises\n")
        rc, out = self.run_hht("render", str(seq), "--dry-run")
        self.assertEqual(rc, 0, out); self.assertIn("seed 11", out)
        rc, out = self.run_hht("render", str(seq))
        self.assertEqual(rc, 0, out)
        sdir = next((self.tmp / "renders").glob("my_scene_*"))
        self.assertTrue((sdir / "my_scene_full.mp4").exists())
        self.assertTrue((sdir / "shot_02_last.png").exists())
        sent = [p["prompt"] for p in self.state.prompts.values()]
        self.assertEqual(sent[1]["57"]["inputs"]["noise_seed"], 11)
        self.assertTrue(sent[0]["6"]["inputs"]["text"].startswith("A leaf falls. Slow push-in."))
        self.assertEqual(sent[0]["50"]["inputs"]["length"], 81)
        answers = iter(["k", "v", "The wind drops"])
        orig = __builtins__["input"] if isinstance(__builtins__, dict) else __builtins__.input
        import builtins
        builtins.input = lambda *_: next(answers)
        try:
            rc, out = self.run_hht("review", str(sdir), "--no-play")
        finally:
            builtins.input = orig
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(list((self.tmp / "accepted").glob("*.mp4"))), 1)
        redo = (sdir / "redo_shot_02.txt").read_text()
        self.assertIn("The wind drops", redo); self.assertIn("# seed: 1011", redo)

    def test_new_set(self):
        rc, out = self.run_hht("new-set", "dawn field", "--family", "detail", "--start", str(self.start))
        self.assertEqual(rc, 0, out)
        d = self.tmp / "sets" / "dawn_field"
        self.assertIn("macro lens", (d / "dawn_field.txt").read_text())
        self.assertTrue((d / "LAUNCH.cmd").exists())


if __name__ == "__main__":
    unittest.main()
