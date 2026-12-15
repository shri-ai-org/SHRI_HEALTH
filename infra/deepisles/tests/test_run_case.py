"""The runner's promises (D137), on tiny synthetic images: a failure is never an empty mask, changed
weights never run, sizes don't wrap at 256, and two jobs never run at once. The model itself is a
stand-in here; the image's real run is in the README."""

import importlib.util
import json
import multiprocessing
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import ModuleType
from unittest import mock

HERE = Path(__file__).resolve().parent.parent


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


runner = load("run_case")

try:  # the image has these; a plain Python without them skips the image tests
    import numpy
    import SimpleITK
except ImportError:  # pragma: no cover
    numpy = SimpleITK = None


def hold(lock: str, seconds: float, ready: str) -> None:
    with runner.one_job_at_a_time(Path(lock)):
        Path(ready).touch()
        time.sleep(seconds)


class Weights(unittest.TestCase):
    def test_a_changed_or_missing_weight_file_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.model").write_bytes(b"weights")
            good = {"a.model": {"sha256": runner.sha256(root / "a.model")}}
            runner.check_weights(root, good)
            (root / "a.model").write_bytes(b"changed")
            for manifest in (good, {"b.model": {"sha256": "0" * 64}}):
                with self.assertRaises(runner.Refused):
                    runner.check_weights(root, manifest)


class JobLock(unittest.TestCase):
    def test_a_second_job_waits_for_the_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock, ready = Path(tmp) / "lock", Path(tmp) / "ready"
            other = multiprocessing.get_context("fork").Process(target=hold, args=(str(lock), 1.0, str(ready)))
            other.start()
            while not ready.exists():
                time.sleep(0.01)
            began = time.monotonic()
            with runner.one_job_at_a_time(lock):
                waited = time.monotonic() - began
            other.join()
            self.assertGreater(waited, 0.5)

    def test_without_a_lock_file_nothing_waits(self) -> None:
        with runner.one_job_at_a_time(None):
            pass


@unittest.skipIf(SimpleITK is None, "needs the image's SimpleITK and numpy")
class Case(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        image = SimpleITK.Image(16, 16, 4, SimpleITK.sitkFloat32) + 100
        image.SetSpacing((2.0, 2.0, 5.0))
        for name in ("dwi", "adc"):
            SimpleITK.WriteImage(image, str(self.root / f"{name}.nii.gz"))
        (self.root / "weights.json").write_text(json.dumps({"files": {}}))
        self.image = image

    def run_main(self, segment: object) -> tuple[int, dict[str, object]]:
        argv = ["run_case.py", "--dwi", str(self.root / "dwi.nii.gz"), "--adc", str(self.root / "adc.nii.gz"),
                "--out", str(self.root), "--manifest", str(self.root / "weights.json")]
        with (mock.patch.object(sys, "argv", argv), mock.patch.object(runner, "segment", segment),
              mock.patch.object(runner, "_prepare_imports"), mock.patch.dict(os.environ, {}, clear=True)):
            code = runner.main()
        return code, json.loads((self.root / "result.json").read_text())

    def probability(self, voxels: int) -> object:
        values = numpy.zeros((4, 16, 16), dtype=numpy.float32)
        values.reshape(-1)[:voxels] = 0.9
        out = SimpleITK.GetImageFromArray(values)
        out.CopyInformation(self.image)
        return lambda *_, **__: (out, self.image)

    def test_a_crash_is_a_failure_and_writes_no_mask(self) -> None:
        def crash(*_: object, **__: object) -> None:
            raise MemoryError

        code, result = self.run_main(crash)
        self.assertEqual((code, result["status"], result["error"]), (1, "failed", "model-failed"))
        self.assertFalse((self.root / "lesion_msk.nii.gz").exists())
        self.assertNotIn("lesionVolumeMl", result)

    def test_a_finished_run_reports_the_volume_and_where_it_came_from(self) -> None:
        code, result = self.run_main(self.probability(50))
        self.assertEqual((code, result["status"], result["lesionVolumeMl"]), (0, "done", 1.0))
        self.assertIs(result["needsReview"], False)
        self.assertEqual(result["notice"], "Research use only, not for diagnosis.")
        self.assertIn("training data", str(result["trainingData"]))
        self.assertEqual(result["modelVersion"], "7658b608fc0d890cf14448ff3e58c47ad5c761e7")

    def test_an_empty_mask_is_flagged_for_review(self) -> None:
        code, result = self.run_main(self.probability(0))
        self.assertEqual((code, result["status"]), (0, "done"))
        self.assertIs(result["needsReview"], True)

    def test_a_wide_scan_keeps_its_size(self) -> None:
        wide = SimpleITK.Image(288, 288, 3, SimpleITK.sitkFloat32)
        wide.SetSpacing((1.0, 1.0, 4.0))
        self.assertEqual(runner.resample_dwi(wide).GetSize(), (288, 288, 12))  # upstream: 32


class Source(unittest.TestCase):
    def test_only_the_models_source_is_kept(self) -> None:
        path = HERE / "fetch_source.py"
        if not path.exists():
            self.skipTest("the image drops fetch_source.py after the build step")
        source = load("fetch_source")
        self.assertEqual(source.kept("top/src/SEALS/a.py"), "src/SEALS/a.py")
        for name in ("top/src/NVAUTO/a.py", "top/../src/SEALS/a.py", "top", "top/src/SEALSX/a.py"):
            self.assertIsNone(source.kept(name))


if __name__ == "__main__":
    unittest.main()
