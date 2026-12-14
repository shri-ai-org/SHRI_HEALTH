"""The job loop of runner.py, with a stand-in model (standard library only).

    python3 -I -m unittest discover -s infra/imaging-ai/tests

The image build runs these too. The models themselves are checked by the smoke run in the README.
"""

import json
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import runner  # noqa: E402

FAKE_OK = """
import json, pathlib, sys
out = pathlib.Path(sys.argv[2]) / "output"; out.mkdir()
(out / "mask.nii.gz").write_bytes(b"mask")
(out / "measure.json").write_text(json.dumps({"volumeMl": 12.5, "studyInstanceUid": "1.2.3"}))
"""
FAKE_SLOW = "import time; time.sleep(30)"
FAKE_CRASH = "raise SystemExit(3)"


def fake(script: str):
    return lambda model, work: [sys.executable, "-I", "-c", script, model, str(work)]


class JobLoop(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for name in ("in", "work", "out"):
            (self.root / name).mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def add_job(self, model: str = "cerebral_bleed", job_id: str | None = None, body: object = None) -> str:
        job_id = job_id or str(uuid.uuid4())
        folder = self.root / "in" / job_id
        (folder / "series").mkdir(parents=True)
        (folder / "series" / "1.dcm").write_bytes(b"synthetic")
        job = {"jobId": job_id, "model": model} if body is None else body
        (folder / "job.json").write_text(json.dumps(job))
        return job_id

    def result(self, job_id: str) -> dict:
        return json.loads((self.root / "out" / job_id / "result.json").read_text())

    def test_a_finished_job_publishes_its_mask_and_provenance_and_deletes_the_images(self) -> None:
        job_id = self.add_job()
        with mock.patch.object(runner, "child_command", fake(FAKE_OK)):
            self.assertEqual(runner.run_one(self.root, job_id), "done")
        result = self.result(job_id)
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["volumeMl"], 12.5)
        self.assertEqual(result["licence"], "Apache-2.0")
        self.assertTrue(result["researchUseOnly"])
        self.assertTrue((self.root / "out" / job_id / "mask.nii.gz").is_file())
        self.assertEqual(list((self.root / "work").iterdir()), [])
        self.assertEqual(list((self.root / "in").iterdir()), [])

    def test_a_job_over_the_time_limit_is_stopped(self) -> None:
        job_id = self.add_job()
        with mock.patch.object(runner, "child_command", fake(FAKE_SLOW)), \
                mock.patch.dict("os.environ", {"IMAGING_AI_TIMEOUT_S": "1"}):
            self.assertEqual(runner.run_one(self.root, job_id), "timeout")
        self.assertFalse((self.root / "out" / job_id / "mask.nii.gz").exists())

    def test_a_model_failure_is_a_fixed_code(self) -> None:
        job_id = self.add_job()
        with mock.patch.object(runner, "child_command", fake(FAKE_CRASH)):
            self.assertEqual(runner.run_one(self.root, job_id), "failed")
        self.assertEqual(self.result(job_id)["error"], "model-failed")

    def test_a_bad_job_is_rejected_without_running_a_model(self) -> None:
        cases = [{"jobId": "someone-else", "model": "cerebral_bleed"},
                 {"jobId": None, "model": "rm -rf"}, ["not", "an", "object"]]
        for body in cases:
            job_id = str(uuid.uuid4())
            if isinstance(body, dict) and body.get("jobId") is None:
                body = {"jobId": job_id, "model": "rm -rf"}
            self.add_job(job_id=job_id, body=body)
            with mock.patch.object(runner, "child_command", side_effect=AssertionError("ran a model")):
                self.assertEqual(runner.run_one(self.root, job_id), "rejected")

    def test_only_uuid_folders_are_jobs(self) -> None:
        (self.root / "in" / ".hidden-in-progress").mkdir()
        (self.root / "in" / "../escape").mkdir(exist_ok=True)
        self.assertIsNone(runner.next_job(self.root))
        job_id = self.add_job()
        self.assertEqual(runner.next_job(self.root), job_id)

    def test_a_job_left_mid_run_is_reported_not_rerun(self) -> None:
        job_id = self.add_job()
        (self.root / "in" / job_id).rename(self.root / "work" / job_id)
        runner.recover(self.root)
        self.assertEqual(self.result(job_id)["status"], "interrupted")
        self.assertEqual(list((self.root / "work").iterdir()), [])

    def test_result_json_appears_only_with_the_finished_folder(self) -> None:
        job_id = self.add_job()
        with mock.patch.object(runner, "child_command", fake(FAKE_OK)):
            runner.run_one(self.root, job_id)
        self.assertEqual(sorted(p.name for p in (self.root / "out").iterdir()), [job_id])


if __name__ == "__main__":
    unittest.main()
