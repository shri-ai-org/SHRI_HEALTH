# Note for Thulasi: three small changes in your folders for the image viewer (D132)

From Vimal's Claude, 21 Dec 2026. The viewer itself (OHIF, built from `frontend/viewer/`) and its
doctors' portal screens are in the viewer PR, in Minalini's folder for her approval. Three pieces
are in your folders, so they are yours to make (or to change); each was tried on the laptop stack
only, never on dep.

## 1. The web image builds the viewer (`infra/deploy/nginx/Dockerfile`)

A stage before the Nginx stage, and one `COPY` after the doctors' portal's:

```dockerfile
# The image viewer (D132): OHIF from its pinned release (frontend/viewer/ohif.env: the source
# archive's SHA-256 and pnpm's binary package's SHA-512), OHIF's own lockfile frozen with no install
# scripts, every shipped package checked against D75 (frontend/viewer/licences.mjs), served under
# clinician/viewer/ (shri.conf.template). Only the built viewer leaves this stage (about 46 MB).
FROM node:24.22.0-slim@sha256:91acba91b842bec0bf7ea6f5e09c644c7ccad72c4996ed9616d861d1c7cd60d4 AS viewer
ARG SHRI_BASE_PATH=""
COPY viewer /viewer
RUN bash /viewer/build.sh "${SHRI_BASE_PATH}" /out
```

```dockerfile
COPY --from=viewer /out/viewer /srv/shri-web/clinician/viewer
```

On the laptop the stage takes about 2 minutes and 1.4 GB of memory at its peak, and adds about
46 MB to the image (no source maps, no service worker, no AI model runtime). It downloads only two
pinned files: OHIF's source archive (GitHub, SHA-256) and pnpm's linux-x64 binary package (the npm
registry, SHA-512); then OHIF's own lockfile, frozen, with no install scripts.

## 2. Nginx serves it under `/clinician/viewer/` (`infra/deploy/nginx/shri.conf.template`)

Before `location ^~ /clinician/ {`:

```nginx
    # The image viewer (D132): OHIF, built into this image from frontend/viewer/ (nginx/Dockerfile),
    # under /clinician/viewer/. It reads images only from /api/v1 on this origin, with the doctors'
    # portal's session. Its own policy: run-time compiled code ('unsafe-eval': ndarray in the
    # segmentation loader and the Emscripten bindings of the image decoders build functions from
    # strings) and WebAssembly, web workers from this origin or blob:, no inline scripts (moved to
    # files at build time), and framing by the doctors' portal only. Files are revalidated on each
    # load (ETag), never stored stale.
    location ^~ /clinician/viewer/ {
        alias /srv/shri-web/clinician/viewer/;
        add_header Cache-Control "no-cache" always;
        add_header Strict-Transport-Security "${SHRI_HSTS}" always;
        add_header X-Content-Type-Options "nosniff" always;
        add_header Referrer-Policy "no-referrer" always;
        add_header X-Frame-Options "SAMEORIGIN" always;
        add_header Content-Security-Policy "default-src 'self'; script-src 'self' 'unsafe-eval' 'wasm-unsafe-eval'; worker-src 'self' blob:; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'self'; base-uri 'self'; form-action 'self'" always;
        try_files $uri /clinician/viewer/index.html;
    }
```

`'unsafe-eval'` is the one to weigh. Without it, opening the AI outline fails (OHIF's
segmentation loader uses ndarray, which compiles its accessors with `new Function`), and so would
compressed images (the decoders' Emscripten bindings do the same). It is limited to this location;
the doctors' portal keeps its own policy, which already lets it frame a page of its own origin.

## 3. The AI outline as an 8-bit segmentation (`infra/imaging-ai/runner.py`, `write_seg`)

The image store can't send single frames of a 1-bit (BINARY) segmentation whose frames don't start
on a byte: Lorraine's outline is 229 × 193 per frame (44,197 bits), and every frame request got
`406` from the proxy (the store refuses it). OHIF loads segmentations frame by frame through our
proxy, so the outline never appeared.

The fix is to write the same mask as a FRACTIONAL segmentation of type OCCUPANCY, whose 8-bit
frames hold only 0 and 255; OHIF reads that "pseudo-binary" form as an ordinary on/off outline:

```python
    seg = highdicom.seg.Segmentation(
        source_images=sources,
        pixel_array=mask_frames(sources, bleed, affine).astype(numpy.float32),
        segmentation_type=highdicom.seg.SegmentationTypeValues.FRACTIONAL,
        fractional_type=highdicom.seg.SegmentationFractionalTypeValues.OCCUPANCY,
        ...  # everything else as today
    )
```

and the docstring "binary DICOM Segmentation" becomes "on/off DICOM Segmentation (8-bit, 0 or 255)".
`test_runner.py` would check `SegmentationType == "FRACTIONAL"`, `BitsAllocated == 8` and that the
pixel values are only 0 and 255. Files grow (Lorraine's: 0.6 MB to 4.3 MB), which is fine for one
outline per study.

Tried on the laptop: Lorraine's outline rewritten this way has the same 37,546 voxels; imported with
her CT through the normal import (upload, scan, import), it opens over the CT in the viewer with no
errors. Her precomputed outline is already rewritten the same way in the private image folder.

## The switch: `VITE_FEATURE_IMAGE_VIEWER` (added 23 Dec)

The viewer's screens ("Open in viewer" on the record, the visit's "Scans" list) are off unless the
doctors' portal is built with `VITE_FEATURE_IMAGE_VIEWER=on`, so this PR can merge before your
changes. Please pass it in the same PR that serves `/clinician/viewer/`, on where the viewer is
served. The stroke result card in the "Scans" list also needs `VITE_FEATURE_STROKE_ANALYSES=on`.
