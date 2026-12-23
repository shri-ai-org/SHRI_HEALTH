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
# shri_perfusion sits next to the runner in the image; in the repository it is ai/perfusion's.
sys.path.insert(1, str(Path(__file__).resolve().parents[3] / "ai" / "perfusion"))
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
    return lambda model, work, crop=True: [sys.executable, "-I", "-c", script, model, str(work)]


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

    def test_perfusion_is_rejected_unrun_off_a_demo_server(self) -> None:
        job_id = self.add_job(model="perfusion")
        with mock.patch.object(runner, "child_command", side_effect=AssertionError("ran a model")), \
                mock.patch.dict("os.environ", {"IMAGING_AI_RESEARCH_DEMO": "false"}):
            self.assertEqual(runner.run_one(self.root, job_id), "rejected")
        self.assertEqual(self.result(job_id)["error"], "perfusion-not-enabled")

    def test_perfusion_on_a_demo_server_reports_core_and_at_risk_volumes(self) -> None:
        ok = FAKE_OK.replace('{"volumeMl": 12.5, "studyInstanceUid": "1.2.3"}',
                             '{"coreVolumeMl": 14.0, "atRiskVolumeMl": 61.5}')
        half = FAKE_OK.replace('{"volumeMl": 12.5, "studyInstanceUid": "1.2.3"}', '{"coreVolumeMl": 14.0}')
        done, failed = self.add_job(model="perfusion"), self.add_job(model="perfusion")
        with mock.patch.dict("os.environ", {"IMAGING_AI_RESEARCH_DEMO": "true"}):
            with mock.patch.object(runner, "child_command", fake(ok)):
                self.assertEqual(runner.run_one(self.root, done), "done")
            with mock.patch.object(runner, "child_command", fake(half)):
                self.assertEqual(runner.run_one(self.root, failed), "failed")
        result = self.result(done)
        self.assertEqual((result["coreVolumeMl"], result["atRiskVolumeMl"]), (14.0, 61.5))
        self.assertEqual((result["package"], result["modelVersion"]), ("shri_perfusion", "1.0.0"))
        self.assertEqual(result["licence"], "AGPL-3.0")  # #647's model.license: 60 at most
        self.assertNotIn("crop", result)

    def test_a_bad_scan_interval_is_rejected(self) -> None:
        for value in (0, 11, "1.4", True):
            job_id = str(uuid.uuid4())
            self.add_job(job_id=job_id, body={"jobId": job_id, "model": "perfusion", "scanIntervalSeconds": value})
            with mock.patch.object(runner, "child_command", side_effect=AssertionError("ran a model")):
                self.assertEqual(runner.run_one(self.root, job_id), "rejected")

    def test_crop_false_runs_without_the_crop_and_says_so(self) -> None:
        plain = self.add_job()
        job_id = str(uuid.uuid4())
        self.add_job(job_id=job_id, body={"jobId": job_id, "model": "cerebral_bleed", "crop": False})
        seen: list[bool] = []

        def command(model, work, crop=True):
            seen.append(crop)
            return fake(FAKE_OK)(model, work)

        with mock.patch.object(runner, "child_command", command):
            self.assertEqual(runner.run_one(self.root, plain), "done")
            self.assertEqual(runner.run_one(self.root, job_id), "done")
        self.assertEqual(seen, [True, False])
        self.assertIs(self.result(plain)["crop"], True)
        self.assertIs(self.result(job_id)["crop"], False)

    def test_crop_is_a_boolean_for_cerebral_bleed_only(self) -> None:
        for model, value in (("cerebral_bleed", "false"), ("cerebral_bleed", 0), ("blast_ct", False)):
            job_id = str(uuid.uuid4())
            self.add_job(job_id=job_id, body={"jobId": job_id, "model": model, "crop": value})
            with mock.patch.object(runner, "child_command", side_effect=AssertionError("ran a model")):
                self.assertEqual(runner.run_one(self.root, job_id), "rejected")

    def test_the_child_is_told_to_skip_the_crop(self) -> None:
        self.assertEqual(runner.child_command("cerebral_bleed", self.root)[-1], str(self.root))
        self.assertEqual(runner.child_command("cerebral_bleed", self.root, crop=False)[-1], "--no-crop")

    def test_without_crop_reads_the_task_config_without_its_crop(self) -> None:
        class Api:
            @staticmethod
            def get_task_config(task, **kwargs):
                return {"crop": ["brain"], "model": "3d_fullres", "task": task}

        api = Api()
        runner.without_crop(api)
        self.assertEqual(api.get_task_config("cerebral_bleed", quiet=True),
                         {"crop": None, "model": "3d_fullres", "task": "cerebral_bleed"})

    def test_blast_ct_reads_4_patches_at_a_time(self) -> None:
        seen: list[int] = []

        class Tool:
            @staticmethod
            def get_test_loader(config, model, csv, use_cuda):
                seen.append(config["test"]["batch_size"])
                return "loader"

        tool = Tool()
        runner.smaller_batches(tool)
        self.assertEqual(tool.get_test_loader({"test": {"batch_size": 32}}, "m", "t.csv", use_cuda=False),
                         "loader")
        self.assertEqual(seen, [4])

    def test_ready_json_lists_what_runs_here(self) -> None:
        for demo, models in (("false", ["blast_ct", "cerebral_bleed"]),
                             ("true", ["blast_ct", "cerebral_bleed", "perfusion"])):
            with mock.patch.dict("os.environ", {"IMAGING_AI_RESEARCH_DEMO": demo}):
                runner.write_ready(self.root)
            self.assertEqual(json.loads((self.root / "ready.json").read_text()), {"models": models})
            self.assertFalse((self.root / ".ready.json").exists())

    def test_stopping_removes_ready_json_first(self) -> None:
        runner.write_ready(self.root)
        with self.assertRaises(SystemExit):
            runner.stop(self.root)
        self.assertFalse((self.root / "ready.json").exists())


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
            # On/off as 8-bit occupancy (0 or 255), so the store can send single frames (D132).
            self.assertEqual(seg.SegmentationType, "FRACTIONAL")
            self.assertEqual(seg.SegmentationFractionalType, "OCCUPANCY")
            self.assertEqual(seg.BitsAllocated, 8)
            pixels = seg.pixel_array
            self.assertEqual(set(numpy.unique(pixels).tolist()), {0, 255})
            self.assertEqual(int((pixels == 255).sum()), 1)
            sources = sorted((pydicom.dcmread(p) for p in series.iterdir()),
                             key=lambda d: d.ImagePositionPatient[2])
            frames = runner.mask_frames(sources, bleed, affine)
            self.assertEqual(int(frames.sum()), 1)
            self.assertTrue(frames[1][5, 2])  # slice z=1, row j=5, column i=2



def synthetic_ctp(folder: Path, positions: int = 3, times: int = 12, size: int = 6) -> None:
    """A tiny synthetic CT perfusion series (no real person): each pixel's value is 100 * t + z,
    so the order can be checked; files shuffled on disk, times 1.5 s apart, no temporal index."""
    study, series, frame = generate_uid(), generate_uid(), generate_uid()
    order = [(z, t) for t in range(times) for z in range(positions)]
    for n, (z, t) in enumerate(sorted(order, key=lambda zt: (zt[0] * 7 + zt[1] * 5) % 11)):
        ds = pydicom.Dataset()
        ds.file_meta = FileMetaDataset()
        ds.file_meta.MediaStorageSOPClassUID = CTImageStorage
        ds.file_meta.MediaStorageSOPInstanceUID = generate_uid()
        ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
        ds.SOPClassUID, ds.SOPInstanceUID = CTImageStorage, ds.file_meta.MediaStorageSOPInstanceUID
        ds.Modality, ds.PatientName, ds.PatientID = "CT", "Synthetic^Perfusion", "SYN-0002"
        ds.StudyInstanceUID, ds.SeriesInstanceUID, ds.FrameOfReferenceUID = study, series, frame
        ds.InstanceNumber = n + 1
        seconds = 36000 + 1.5 * t
        ds.AcquisitionTime = f"{int(seconds // 3600):02d}{int(seconds % 3600 // 60):02d}{seconds % 60:09.6f}"
        ds.Rows = ds.Columns = size
        ds.PixelSpacing, ds.SliceThickness = [0.5, 0.5], 5.0
        ds.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
        ds.ImagePositionPatient = [0.0, 0.0, 5.0 * z]
        ds.RescaleSlope, ds.RescaleIntercept = 1, -1000
        ds.SamplesPerPixel, ds.PhotometricInterpretation = 1, "MONOCHROME2"
        ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = 16, 16, 15, 0
        ds.PixelData = numpy.full((size, size), 1000 + 100 * t + z, dtype=numpy.uint16).tobytes()
        ds.save_as(folder / f"{n:03d}.dcm", enforce_file_format=True)


@unittest.skipIf(pydicom is None, "needs the image's pydicom and numpy")
class Perfusion(unittest.TestCase):
    def test_the_series_is_read_in_time_and_slice_order_with_its_interval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            synthetic_ctp(Path(tmp))
            volume, spacing, interval, _ = runner.read_perfusion_series(Path(tmp), None)
            self.assertEqual(volume.shape, (12, 3, 6, 6))
            self.assertAlmostEqual(interval, 1.5, places=3)
            self.assertEqual(spacing, (0.5, 0.5, 5.0))
            self.assertEqual(float(volume[4, 2, 0, 0]), 100 * 4 + 2)  # HU after the rescale
            _, _, given, _ = runner.read_perfusion_series(Path(tmp), 2.0)
            self.assertEqual(given, 2.0)

    def test_too_few_time_points_is_not_a_perfusion_series(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            synthetic_ctp(Path(tmp), times=5)
            with self.assertRaises(ValueError):
                runner.read_perfusion_series(Path(tmp), None)

    def test_the_child_feeds_the_series_to_our_maps_and_writes_the_mask_and_volumes(self) -> None:
        import shri_perfusion  # noqa: PLC0415

        seen: dict[str, object] = {}

        def maps(frames: object, dt: float) -> str:
            seen["shape"], seen["dt"] = frames.shape, dt  # type: ignore[attr-defined]
            return "maps"

        def vols(got: object, voxel_ml: float) -> tuple[object, float, float]:
            seen["maps"], seen["voxel_ml"] = got, voxel_ml
            return numpy.zeros((3, 6, 6), dtype=numpy.uint8), 14.0, 61.5

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "series").mkdir()
            synthetic_ctp(work / "series")
            (work / "job.json").write_text(json.dumps({"model": "perfusion"}), encoding="utf-8")
            with mock.patch.object(shri_perfusion, "perfusion_maps", maps), \
                    mock.patch.object(shri_perfusion, "volumes", vols):
                runner.perfusion(work)
            measure = json.loads((work / "output" / "measure.json").read_text(encoding="utf-8"))
            self.assertTrue((work / "output" / "mask.nii.gz").is_file())
        self.assertEqual((seen["shape"], seen["maps"]), ((12, 3, 6, 6), "maps"))
        self.assertAlmostEqual(float(seen["dt"]), 1.5, places=3)  # type: ignore[arg-type]
        self.assertAlmostEqual(float(seen["voxel_ml"]), 0.5 * 0.5 * 5.0 / 1000.0)  # type: ignore[arg-type]
        self.assertEqual((measure["coreVolumeMl"], measure["atRiskVolumeMl"]), (14.0, 61.5))

    def test_a_study_our_maps_cannot_read_fails_with_a_short_code(self) -> None:
        import shri_perfusion  # noqa: PLC0415

        self.assertTrue(issubclass(shri_perfusion.PerfusionError, ValueError))
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "series").mkdir()
            synthetic_ctp(work / "series")   # flat tissue curves: no brain tissue to map
            (work / "job.json").write_text(json.dumps({"model": "perfusion"}), encoding="utf-8")
            with self.assertRaises(shri_perfusion.PerfusionError) as raised:
                runner.perfusion(work)
        self.assertRegex(str(raised.exception), r"^[a-z-]{3,40}$")

    def test_the_large_dimensions_are_reduced_to_the_limits(self) -> None:
        self.assertEqual(runner.spatial_size(512, 512), (250, 250))
        self.assertEqual(len(runner.pick(320, 25)), 25)
        self.assertEqual(len(runner.pick(20, 25)), 20)


if __name__ == "__main__":
    unittest.main()
