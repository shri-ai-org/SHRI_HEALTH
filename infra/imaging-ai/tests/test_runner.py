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

    def test_a_malformed_measure_json_fails_the_job_and_the_queue_goes_on(self) -> None:
        bad = FAKE_OK.replace('json.dumps({"volumeMl": 12.5, "studyInstanceUid": "1.2.3"})', '"{not json"')
        first, second = self.add_job(), self.add_job()
        with mock.patch.object(runner, "child_command", fake(bad)):
            self.assertEqual(runner.run_one(self.root, first), "failed")
        with mock.patch.object(runner, "child_command", fake(FAKE_OK)):
            self.assertEqual(runner.run_one(self.root, second), "done")
        self.assertEqual(self.result(first)["error"], "model-failed")

    def test_only_known_measurements_of_the_right_type_are_published(self) -> None:
        extra = FAKE_OK.replace('"studyInstanceUid": "1.2.3"}', '"studyInstanceUid": 7, "note": "x"}')
        job_id = self.add_job()
        with mock.patch.object(runner, "child_command", fake(extra)):
            runner.run_one(self.root, job_id)
        result = self.result(job_id)
        self.assertNotIn("note", result)
        self.assertNotIn("studyInstanceUid", result)
        for volume in ("-1", "true", '"12"'):
            (self.root / "m.json").write_text(f'{{"volumeMl": {volume}}}')
            self.assertIsNone(runner.read_measure(self.root / "m.json"))

    def test_a_restart_after_publishing_keeps_the_result_and_the_queue_runs(self) -> None:
        job_id, later = self.add_job(), self.add_job()
        with mock.patch.object(runner, "child_command", fake(FAKE_OK)):
            runner.run_one(self.root, job_id)
        (self.root / "work" / job_id).mkdir()  # the runner stopped before removing it
        for _ in range(2):  # and again on the next restart
            runner.recover(self.root)
        self.assertEqual(self.result(job_id)["status"], "done")
        self.assertEqual(list((self.root / "work").iterdir()), [])
        with mock.patch.object(runner, "child_command", fake(FAKE_OK)):
            self.assertEqual(runner.run_one(self.root, later), "done")

    def test_a_repeated_job_id_keeps_its_first_result(self) -> None:
        job_id = self.add_job()
        with mock.patch.object(runner, "child_command", fake(FAKE_OK)):
            runner.run_one(self.root, job_id)
        self.add_job(job_id=job_id)
        with mock.patch.object(runner, "child_command", fake(FAKE_CRASH)):
            runner.run_one(self.root, job_id)
        self.assertEqual(self.result(job_id)["status"], "done")
        self.assertEqual(list((self.root / "work").iterdir()), [])


try:  # the image has these; a plain Python without them skips the DICOM tests
    import highdicom  # noqa: F401
    import numpy
    import pydicom
    from pydicom.dataset import FileMetaDataset
    from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, generate_uid
except ImportError:  # pragma: no cover
    pydicom = None


def synthetic_ct(folder: Path, slices: int = 4, size: int = 8) -> None:
    """A tiny synthetic CT series (no real person): 1 mm pixels, axial, slices shuffled on disk."""
    study, series, frame = generate_uid(), generate_uid(), generate_uid()
    for k in (2, 0, 3, 1)[:slices] if slices == 4 else range(slices):
        ds = pydicom.Dataset()
        ds.file_meta = FileMetaDataset()
        ds.file_meta.MediaStorageSOPClassUID = CTImageStorage
        ds.file_meta.MediaStorageSOPInstanceUID = generate_uid()
        ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
        ds.SOPClassUID, ds.SOPInstanceUID = CTImageStorage, ds.file_meta.MediaStorageSOPInstanceUID
        ds.Modality, ds.PatientName, ds.PatientID = "CT", "Synthetic^Test", "SYN-0001"
        ds.PatientBirthDate, ds.PatientSex = "19500101", "O"
        ds.StudyInstanceUID, ds.SeriesInstanceUID, ds.FrameOfReferenceUID = study, series, frame
        ds.StudyDate, ds.StudyTime, ds.StudyID, ds.AccessionNumber = "20261201", "120000", "1", "SYN1"
        ds.ReferringPhysicianName, ds.SeriesNumber, ds.InstanceNumber = "", 1, k + 1
        ds.Manufacturer = "synthetic"
        ds.Rows = ds.Columns = size
        ds.PixelSpacing, ds.SliceThickness = [1.0, 1.0], 1.0
        ds.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
        ds.ImagePositionPatient = [0.0, 0.0, float(k)]
        ds.SamplesPerPixel, ds.PhotometricInterpretation = 1, "MONOCHROME2"
        ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = 16, 16, 15, 0
        ds.PixelData = numpy.zeros((size, size), dtype=numpy.uint16).tobytes()
        ds.save_as(folder / f"{k}.dcm", enforce_file_format=True)


@unittest.skipIf(pydicom is None, "needs the image's highdicom, pydicom and numpy")
class DicomSegmentation(unittest.TestCase):
    def test_the_seg_outlines_the_same_voxel_on_the_right_slice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            series = Path(tmp) / "series"
            series.mkdir()
            synthetic_ct(series)
            bleed = numpy.zeros((8, 8, 4), dtype=bool)
            bleed[2, 5, 1] = True  # NIfTI voxel (i=2, j=5, k=1)
            affine = numpy.diag([-1.0, -1.0, 1.0, 1.0])  # voxel -> RAS; DICOM LPS is (i, j, k)
            uid = runner.write_seg(series, bleed, affine, "cerebral_bleed", Path(tmp) / "seg.dcm")
            seg = pydicom.dcmread(Path(tmp) / "seg.dcm")
            self.assertEqual(seg.SeriesInstanceUID, uid)
            self.assertEqual(seg.Modality, "SEG")
            self.assertIn("research use only", seg.SegmentSequence[0].SegmentLabel)
            sources = sorted((pydicom.dcmread(p) for p in series.iterdir()),
                             key=lambda d: d.ImagePositionPatient[2])
            frames = runner.mask_frames(sources, bleed, affine)
            self.assertEqual(int(frames.sum()), 1)
            self.assertTrue(frames[1][5, 2])  # slice z=1, row j=5, column i=2


if __name__ == "__main__":
    unittest.main()
