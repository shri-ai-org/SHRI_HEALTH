"""Our CT perfusion maps on synthetic phantoms whose flow, delay and core are known (D75, D133).

No patient data: every curve is a gamma variate made here, with seeded noise."""

from __future__ import annotations

import numpy as np
import pytest
from scipy.ndimage import binary_erosion

from shri_perfusion.ctp import (
    PerfusionError,
    count_baseline_frames,
    deconvolve,
    perfusion_maps,
    volumes,
)

DT = 1.0
N_T = 48
T = np.arange(N_T) * DT


def gamma(t0: float, peak: float, alpha: float = 3.0, beta: float = 1.5) -> np.ndarray:
    x = np.clip(T - t0, 0.0, None)
    y = x**alpha * np.exp(-x / beta)
    return (peak * y / y.max()).astype(np.float64)


def tissue(aif: np.ndarray, cbf: float, mtt: float, delay: float) -> np.ndarray:
    """``CBF * (AIF conv R)`` with ``R(t) = exp(-t / MTT)``, the bolus arriving ``delay`` s late."""
    shifted = np.interp(T - delay, T, aif, left=0.0)
    residue = np.exp(-T / mtt)
    return cbf * DT * np.convolve(shifted, residue)[:N_T]


AIF = gamma(6.0, 300.0)


def test_deconvolution_recovers_relative_flow_and_the_delay() -> None:
    cases = [(0.010, 0.0), (0.020, 0.0), (0.010, 3.0), (0.020, 5.0), (0.010, 9.0)]
    curves = np.stack([tissue(AIF, cbf, 4.0, delay) for cbf, delay in cases], axis=1)
    cbf, tmax = deconvolve(curves.astype(np.float32), AIF.astype(np.float32), DT)
    # Truncated SVD smooths k, so absolute flow reads low (about a third at a 4 s MTT, a known
    # bias of the method); the maps are only used relatively, and the ratios and delays hold.
    assert cbf[1] / cbf[0] == pytest.approx(2.0, rel=0.05)
    assert cbf[3] / cbf[2] == pytest.approx(2.0, rel=0.10)
    assert 0.5 * 0.010 <= cbf[0] <= 0.010
    # Tmax reads the delay, or up to 2 s later: the smoothed k(t) peaks a frame or two after its
    # true start, as in every truncated-SVD method; the order of the delays always holds.
    for (_, delay), found in zip(cases, tmax, strict=True):
        assert delay <= found <= delay + 2.0, (delay, found)


def test_a_tissue_ahead_of_the_artery_reads_tmax_zero() -> None:
    early = tissue(AIF, 0.01, 4.0, -2.0)[:, None].astype(np.float32)
    _, tmax = deconvolve(early, AIF.astype(np.float32), DT)
    assert tmax[0] == 0.0


def test_the_baseline_ends_before_the_bolus_arrives() -> None:
    frames = np.full((N_T, 1, 12, 12), 35.0, dtype=np.float32)
    frames += tissue(AIF, 0.012, 4.0, 2.0)[:, None, None, None].astype(np.float32)
    n = count_baseline_frames(frames)
    # The bolus reaches this tissue after 6 + 2 = 8 s: frames 0 to 8 hold no contrast yet.
    assert 3 <= n <= 9
    assert np.allclose(frames[:n], 35.0)


def phantom(noise: float = 1.5, seed: int = 7) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Two slices of a square 'brain' (35 HU) in air: the left half normal (delay 1 s), the
    upper right at risk but not core (delay 8 s, 80% flow), the lower right core (delay 9 s, 20%
    flow); a 3x3 artery and a later, broader 3x3 vein in the left half."""
    z, y, x = 2, 40, 40
    frames = np.full((N_T, z, y, x), -1000.0)
    regions = {name: np.zeros((z, y, x), dtype=bool) for name in ("normal", "at_risk", "core")}
    regions["normal"][:, 4:36, 4:20] = True
    regions["at_risk"][:, 4:20, 20:36] = True
    regions["core"][:, 20:36, 20:36] = True
    for name, (cbf, mtt, delay) in {"normal": (0.015, 4.0, 1.0), "at_risk": (0.012, 5.0, 8.0),
                                    "core": (0.003, 6.0, 9.0)}.items():
        frames[:, regions[name]] = (35.0 + tissue(AIF, cbf, mtt, delay))[:, None]
    artery = (slice(None), slice(10, 13), slice(8, 11))
    vein = (slice(None), slice(26, 29), slice(8, 11))
    frames[(slice(None), *artery)] = (40.0 + AIF)[:, None, None, None]
    frames[(slice(None), *vein)] = (40.0 + gamma(12.0, 200.0, beta=3.0))[:, None, None, None]
    for name in regions:
        regions[name][artery] = False
        regions[name][vein] = False
    rng = np.random.default_rng(seed)
    frames = frames + rng.normal(0.0, noise, frames.shape)
    return frames.astype(np.float32), regions


@pytest.mark.parametrize(("noise", "core_share"), [(1.5, 0.90), (5.0, 0.85), (8.0, 0.75)])
def test_the_maps_and_volumes_find_the_at_risk_region_and_its_core(noise: float, core_share: float
                                                                   ) -> None:
    frames, regions = phantom(noise=noise)
    maps = perfusion_maps(frames, DT)
    # The arterial curve is the artery's (peak at about 6 + 3*1.5 = 10.5 s), not the vein's.
    assert 9 <= int(np.argmax(maps.aif)) <= 12
    labels, core_ml, at_risk_ml = volumes(maps, voxel_ml=0.5)

    def share(name: str, label: int) -> float:
        # Two voxels in from each region's edge: the in-plane smoothing blurs the borders.
        interior = binary_erosion(regions[name], structure=np.ones((1, 3, 3)), iterations=2)
        inside = interior & maps.mask
        return float((labels[inside] == label).mean())

    assert share("normal", 0) >= 0.95
    assert share("at_risk", 2) >= 0.90
    assert share("core", 1) >= core_share
    assert core_ml == pytest.approx(float((labels == 1).sum()) * 0.5)
    # At risk includes the core.
    assert at_risk_ml == pytest.approx(float((labels > 0).sum()) * 0.5)
    assert at_risk_ml > core_ml > 0
    # The vessels are left out of the maps.
    assert not maps.mask[:, 11, 9].any() and not maps.mask[:, 27, 9].any()


def test_the_maps_stay_finite_and_zero_outside_the_tissue() -> None:
    frames, _ = phantom()
    maps = perfusion_maps(frames, DT)
    for image in (maps.cbf, maps.cbv, maps.mtt, maps.tmax):
        assert np.isfinite(image).all()
        assert (image[~maps.mask] == 0).all()
        assert (image >= 0).all()


def test_studies_the_maps_cannot_be_made_for() -> None:
    frames, _ = phantom()
    with pytest.raises(PerfusionError, match="not-a-perfusion-series"):
        perfusion_maps(frames[:5], DT)
    with pytest.raises(PerfusionError, match="no-scan-interval"):
        perfusion_maps(frames, 0.0)
    flat = np.repeat(frames[:1], N_T, axis=0)
    with pytest.raises(PerfusionError, match="no-contrast-bolus"):
        perfusion_maps(flat, DT)
    no_artery = np.full_like(frames, -1000.0)
    no_artery[:, :, 4:36, 4:36] = 35.0 + tissue(AIF, 0.015, 4.0, 1.0)[:, None, None, None]
    with pytest.raises(PerfusionError, match="no-arterial-input"):
        perfusion_maps(no_artery.astype(np.float32), DT)
