# DeepISLES: the two reports sent upstream (#635 W18)

Both are result bugs, not security issues, and neither mentions our system or data. Vimal approved sending them on 15 Dec 2026. Posted the same day:

1. [A failed SEALS run is returned as an empty lesion mask](https://github.com/ezequieldlrosa/DeepIsles/issues/5)
2. [SEALS: resampled image size wraps at 256](https://github.com/ezequieldlrosa/DeepIsles/issues/6)

## Report 1: a failed SEALS run is returned as an empty lesion mask

Thank you for publishing DeepISLES. While reading the code at `7658b60`, I found a case where a failed SEALS run is returned as a valid "no lesion" mask.

**What happens**

- `src/SEALS/threshold_redirect.py` writes an all-zero mask when it finds no prediction:

  ```python
  try:
      pred_file = glob(os.path.join(input_folder, '*.nii.gz'))[0]
      pred_image = sitk.ReadImage(pred_file)
  except:
      print('no prediction! generating full 0 mask!')
      ...
      pred_array = np.zeros_like(image_array)
  ```

- `src/SEALS/nnunet_launcher.sh` sends the output of every step to `/dev/null` and doesn't check exit codes, so neither the original error nor that message is visible.
- `run_command` in `src/isles22_ensemble.py` doesn't check the exit code either.

**Effect**

- With `fast=True`, SEALS is the only model, so the final `lesion_msk.nii.gz` is empty and the run ends normally.
- In the ensemble, `majority_voting.py` finds a SEALS file, so it doesn't use its "one algorithm failed" fallback. The empty mask counts as a vote against, and a voxel then needs both other models.

**To reproduce** (no weights or GPU needed), from `src/SEALS`:

```bash
mkdir -p /tmp/case test_result test_result_recover test_ensemble
python -c "
import SimpleITK as sitk, os
im = sitk.Image(64, 64, 20, sitk.sitkFloat32) + 100
for m in ('dwi', 'adc'):
    os.makedirs(f'/tmp/case/{m}', exist_ok=True)
    sitk.WriteImage(im, f'/tmp/case/{m}/{m}.nii.gz')"
python threshold_redirect.py -i test_ensemble/ -o /tmp/out --raw_data_dir /tmp/case
```

It exits with 0 and writes an all-zero `/tmp/out/lesion_msk.nii.gz`.

**Suggestion**

1. Fail instead of writing a zero mask when there is no prediction.
2. Add `set -e` to the launcher and keep its errors, for example in a log file.
3. Check the exit codes in `run_command`, so the existing fallback in `majority_voting.py` works, and report which models contributed to the result.

I can open a pull request for this if you'd like.

## Report 2: resampled image size wraps at 256 (uint8) for a field of view of 256 mm or more

In `src/SEALS/nnunet/dataset_conversion/Task500_Ischemic_Stroke_Test.py` (at `7658b60`), `respacing_file` stores the resampled size as 8-bit integers:

```python
target_size = (origin_size / factor).astype(np.uint8)
```

The target spacing is 1 mm, so the size in pixels equals the field of view in mm. From 256 mm on, it wraps around:

| Input, in plane | Field of view | Size after resampling |
|---|---|---|
| 255 px at 1.0 mm | 255 mm | 255 |
| 256 px at 1.0 mm | 256 mm | **0** |
| 288 px at 0.9 mm | 259 mm | **3** |

(Measured by calling `respacing_file` on synthetic images with SimpleITK.)

**Effect:** SEALS gets an empty or tiny image for any scan with a field of view of 256 mm or more. I haven't run the full pipeline on such a scan, but reading the code, the failed prediction would then be replaced by an all-zero mask (reported separately as "A failed SEALS run is returned as an empty lesion mask").

**To reproduce:**

```python
import SimpleITK as sitk
# respacing_file copied from Task500_Ischemic_Stroke_Test.py
im = sitk.Image(256, 256, 40, sitk.sitkFloat32)
im.SetSpacing((1.0, 1.0, 4.0))
print(respacing_file(im, [1, 1, 1], sitk.sitkLinear).GetSize())   # (0, 0, 160)
```

**Suggestion:** use a wider type, for example `np.round(origin_size / factor).astype(int)`. `int` alone fixes the wrap-around; rounding also avoids losing a slice to floating-point truncation, but it can change sizes by one voxel, so you may prefer to keep truncation.

I can open a pull request with a small test if that helps.
