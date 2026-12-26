"""Our own CT perfusion maps (D75, D133; #635 W7): the replacement for PyPeT, which must leave the
research container before any pilot and no later than Thu 31 Dec 2026.

Written from the published indicator-dilution method, not from any other program's code:

- the contrast curve of a voxel is its enhancement over the pre-contrast baseline, in HU (on CT the
  enhancement is proportional to the iodine concentration);
- a tissue curve is ``C(t) = CBF * (AIF conv R)(t)`` (Ostergaard et al., Magn Reson Med 1996), with
  ``R`` the residue function (``R(0) = 1``) and ``AIF`` the arterial input function;
- ``k(t) = CBF * R(t)`` is recovered by block-circulant truncated singular value
  decomposition, which doesn't depend on the bolus arriving later in the tissue than in the
  artery, with the truncation chosen per voxel by its oscillation index (oSVD; Wu et al., Magn
  Reson Med 2003);
- ``CBF = max k``; ``Tmax`` is the time of that maximum, in seconds; ``CBV`` is the area under the
  tissue curve over the area under the AIF; ``MTT = CBV / CBF``.

The maps are relative: no haematocrit or tissue density factors, and no venous scaling of the AIF.
The volumes don't need absolute values: at risk is ``Tmax > 6 s``, and the core is the part of
that region whose CBF is below 30% of the median CBF of the normally perfused brain, the same rule
the runner applies today (``infra/imaging-ai/runner.py``). Research use only, not for diagnosis.

numpy only, with scipy's Gaussian filter for the in-plane smoothing; both are in the imaging
container's lockfile (``infra/imaging-ai/requirements.lock``).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import gaussian_filter

Float = NDArray[np.float32]

# Tissue on the pre-contrast image: above cerebrospinal fluid and below bone, in HU.
TISSUE_HU = (15.0, 80.0)
# A voxel whose enhancement peaks above this is a vessel, not tissue: it's left out of the maps.
VESSEL_PEAK_HU = 80.0
# The arterial input: the average of this many curves that peak early, high and narrow.
AIF_VOXELS = 8
# oSVD: singular values below this share of the largest are set to zero, trying the smallest share
# first; a voxel takes the first whose k(t) oscillates less than OSCILLATION_LIMIT (Wu et al. 2003),
# or the last.
SVD_THRESHOLDS = (0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5)
OSCILLATION_LIMIT = 0.095
# In-plane smoothing of the tissue's contrast curves, in voxels, within the tissue only (so no
# bone, air or vessel is mixed in).
SMOOTHING_SIGMA = 2.0
# The rules of the volumes (the runner's TMAX_AT_RISK_S and CORE_RELATIVE_CBF).
TMAX_AT_RISK_S = 6.0
CORE_RELATIVE_CBF = 0.30
# Voxels deconvolved at a time, so a full study stays in a few hundred MB.
CHUNK = 65_536


class PerfusionError(ValueError):
    """A study these maps can't be computed for. ``str(error)`` is a short code with no patient
    data, for the runner's job result."""


@dataclass(frozen=True)
class PerfusionMaps:
    """The maps on the series' grid (z, y, x). ``mask`` is the tissue the maps cover; outside it
    every map is 0. ``aif`` is the arterial input curve used, one value per frame."""

    cbf: Float
    cbv: Float
    mtt: Float
    tmax: Float
    mask: NDArray[np.bool_]
    aif: Float
    baseline_frames: int


def count_baseline_frames(frames: Float) -> int:
    """The frames before the bolus reaches the brain: up to the frame before the whole-tissue mean
    first rises by a tenth of its peak enhancement. At least 1, at most a third of the series."""
    first = frames[0]
    tissue = (first > TISSUE_HU[0]) & (first < TISSUE_HU[1])
    if int(tissue.sum()) < 10:
        raise PerfusionError("no-brain-tissue")
    curve = frames[:, tissue].mean(axis=1)
    rise = curve - curve[0]
    peak = float(rise.max())
    if peak <= 0:
        raise PerfusionError("no-contrast-bolus")
    arrival = int(np.argmax(rise > 0.1 * peak))
    return max(1, min(arrival - 1 if arrival > 1 else 1, len(curve) // 3))


def smooth_within(curves: Float, mask: NDArray[np.bool_], sigma: float = SMOOTHING_SIGMA) -> Float:
    """The tissue's curves, shape (t, voxels in ``mask``), each frame smoothed by a Gaussian in y
    and x only, normalised within ``mask``: a tissue voxel becomes a weighted mean of the tissue
    around it, with no bone, air or vessel mixed in (slices are thick, and time stays sharp).
    Frame by frame, so only the tissue's curves are held a second time."""
    out = np.empty((curves.shape[0], int(mask.sum())), dtype=np.float32)
    if sigma <= 0:
        for i in range(curves.shape[0]):
            out[i] = curves[i][mask]
        return out
    weight = mask.astype(np.float32)
    shape = (0, sigma, sigma)
    den = gaussian_filter(weight, sigma=shape)[mask]
    for i in range(curves.shape[0]):
        out[i] = gaussian_filter(curves[i] * weight, sigma=shape)[mask] / den
    return out


def tissue_mask(baseline: Float, peaks: Float) -> NDArray[np.bool_]:
    """Brain tissue: pre-contrast HU between cerebrospinal fluid and bone, without the vessels."""
    return (baseline > TISSUE_HU[0]) & (baseline < TISSUE_HU[1]) & (peaks < VESSEL_PEAK_HU)


def select_aif(curves: Float, baseline: Float, dt: float) -> Float:
    """The arterial input function: among the voxels whose enhancement peaks above the vessel
    limit and washes out again, those that peak earliest; of these, the highest, averaged."""
    n_t = curves.shape[0]
    flat = curves.reshape(n_t, -1)
    base = baseline.reshape(-1)
    peaks = flat.max(axis=0)
    ttp = flat.argmax(axis=0)
    washout = flat[-1] < 0.6 * peaks
    candidates = np.flatnonzero((peaks > VESSEL_PEAK_HU) & washout & (base > 0) & (base < 120)
                                & (ttp > 0) & (ttp < n_t - 2))
    if candidates.size < 1:
        raise PerfusionError("no-arterial-input")
    earliest = int(ttp[candidates].min())
    # Arteries peak within a few seconds of the earliest; veins come later.
    early = candidates[ttp[candidates] <= earliest + max(1, round(2.0 / dt))]
    chosen = early[np.argsort(peaks[early])[::-1][:AIF_VOXELS]]
    aif: Float = np.clip(flat[:, chosen].mean(axis=1), 0.0, None).astype(np.float32)
    return aif


def deconvolution_matrix(aif: Float, dt: float, threshold: float) -> NDArray[np.float64]:
    """The pseudo-inverse of the block-circulant AIF matrix (length 2N, zero-padded)."""
    n_t = aif.shape[0]
    size = 2 * n_t
    padded = np.zeros(size)
    padded[:n_t] = aif
    rows = (np.arange(size)[:, None] - np.arange(size)[None, :]) % size
    matrix = dt * padded[rows]
    u, s, vt = np.linalg.svd(matrix)
    if s[0] <= 0:
        raise PerfusionError("no-arterial-input")
    inverse = np.where(s >= threshold * s[0], 1.0 / np.where(s > 0, s, 1.0), 0.0)
    pinv: NDArray[np.float64] = (vt.T * inverse) @ u.T
    return pinv


def deconvolve(curves: Float, aif: Float, dt: float,
               thresholds: tuple[float, ...] = SVD_THRESHOLDS) -> tuple[Float, Float]:
    """CBF (the peak of k) and Tmax (its time, in seconds) for curves of shape (t, n), by oSVD.
    A peak in the padded half means the tissue led the artery: Tmax is then 0."""
    n_t, n = curves.shape
    size = 2 * n_t
    inverses = [deconvolution_matrix(aif, dt, share) for share in thresholds]
    cbf = np.zeros(n, dtype=np.float32)
    tmax = np.zeros(n, dtype=np.float32)
    padded = np.zeros((size, min(n, CHUNK)))
    for start in range(0, n, CHUNK):
        stop = min(n, start + CHUNK)
        width = stop - start
        block = padded[:, :width]
        block[:n_t] = curves[:, start:stop]
        block[n_t:] = 0.0
        open_ = np.ones(width, dtype=bool)
        for i, pinv in enumerate(inverses):
            k = pinv @ block
            at = k.argmax(axis=0)
            peak = k[at, np.arange(width)]
            wiggle = np.abs(np.diff(k, n=2, axis=0)).sum(axis=0)
            calm = wiggle < OSCILLATION_LIMIT * size * np.where(peak > 0, peak, np.inf)
            take = open_ & (calm | (i == len(inverses) - 1))
            cbf[start:stop][take] = peak[take]
            tmax[start:stop][take] = np.where(at[take] < n_t, at[take] * dt, 0.0)
            open_ &= ~take
            if not open_.any():
                break
    return cbf, tmax


def perfusion_maps(frames: Float, dt: float, *, thresholds: tuple[float, ...] = SVD_THRESHOLDS,
                   smoothing: float = SMOOTHING_SIGMA) -> PerfusionMaps:
    """The maps for a CT perfusion series: ``frames`` in HU, shape (t, z, y, x), ``dt`` seconds
    between frames."""
    if frames.ndim != 4 or frames.shape[0] < 8:
        raise PerfusionError("not-a-perfusion-series")
    if not dt > 0:
        raise PerfusionError("no-scan-interval")
    # One working copy: the enhancement is computed in place, so a full study is held twice at most.
    curves = np.array(frames, dtype=np.float32, copy=True)
    n_base = count_baseline_frames(curves)
    baseline = curves[:n_base].mean(axis=0)
    curves -= baseline[None]
    mask = tissue_mask(baseline, curves.max(axis=0))
    if int(mask.sum()) < 100:
        raise PerfusionError("no-brain-tissue")
    aif = select_aif(curves, baseline, dt)
    tissue = smooth_within(curves, mask, smoothing)
    del curves
    cbf_t, tmax_t = deconvolve(tissue, aif, dt, thresholds)
    aif_area = float(aif.sum() * dt)
    cbv_t = np.clip(tissue.sum(axis=0) * dt / aif_area, 0.0, None)
    cbf_t = np.clip(cbf_t, 0.0, None)
    mtt_t = np.where(cbf_t > 0, cbv_t / np.where(cbf_t > 0, cbf_t, 1.0), 0.0)

    def on_grid(values: NDArray[np.floating]) -> Float:
        out = np.zeros(mask.shape, dtype=np.float32)
        out[mask] = values
        return out

    return PerfusionMaps(cbf=on_grid(cbf_t), cbv=on_grid(cbv_t), mtt=on_grid(mtt_t),
                         tmax=on_grid(tmax_t), mask=mask, aif=aif, baseline_frames=n_base)


def volumes(maps: PerfusionMaps, voxel_ml: float) -> tuple[NDArray[np.uint8], float, float]:
    """The runner's rule: the label map (1 core, 2 at risk outside the core) and the core and the
    at-risk volumes in mL (at risk includes the core)."""
    brain = maps.mask & np.isfinite(maps.cbf) & np.isfinite(maps.tmax)
    at_risk = brain & (maps.tmax > TMAX_AT_RISK_S)
    normal = brain & ~at_risk
    if int(normal.sum()) < 100:
        raise PerfusionError("no-normal-tissue")
    core = at_risk & (maps.cbf < CORE_RELATIVE_CBF * float(np.median(maps.cbf[normal])))
    labels = np.where(core, 1, np.where(at_risk, 2, 0)).astype(np.uint8)
    return labels, round(float(core.sum()) * voxel_ml, 2), round(float(at_risk.sum()) * voxel_ml, 2)
