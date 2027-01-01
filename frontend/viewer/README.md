# The image viewer (D132)

OHIF Viewer (MIT), built from one pinned release into the web image and served under
`/clinician/viewer/` on the doctors' portal's origin, with its session. Its only data source is our
DICOMweb proxy (`/api/v1/imaging-studies/{id}/dicomweb`), which checks the chart for every request.
The doctors' portal opens it in a frame on the study page (S-15-04), from the record's imaging
reports and from the visit page's scans.

| File | What it does |
|---|---|
| `ohif.env` | The pins: OHIF's commit and its source archive's SHA-256, and pnpm's linux-x64 binary package with the registry's SHA-512 |
| `build.sh` | Downloads and checks both, installs OHIF's own lockfile frozen with no install scripts, checks licences, builds, trims and writes `<out>/viewer` |
| `fetch.mjs` | Downloads one pinned file over HTTPS (GitHub source archives and the npm registry only, no redirects) and refuses it unless the hash matches |
| `licences.mjs`, `licence-evidence.json` | The D75 check: every package the viewer ships must be under an allowed licence; build-only tools are listed. A package whose metadata names no licence is accepted only with evidence from its own files |
| `app-config.js` | OHIF's settings: no study list, the one data source (the proxy, for the study named in the address), CT window presets (the lung window only on a chest CT), no tour, the AI outline opening without a prompt |
| `pluginConfig.json` | Only the extensions and modes the viewer uses |
| `inline-scripts.mjs` | Moves OHIF's two inline scripts into files, so the page runs with no inline script allowed |

What is left out of the build: source maps, the service worker and OHIF's AI segmentation runtime
(onnxruntime, 136 MB), which this viewer's modes don't load; the build stops if any bundle still
names it. The result is about 46 MB.

**Changing the pin** goes through a reviewed PR: the new release is at least 7 days old, its
lockfile is used as it is, and the licence check passes. **The web server's policy** for this path
(`infra/deploy/nginx/shri.conf.template`) allows run-time compiled code and WebAssembly, which the
segmentation loader and the image decoders need, and framing by the doctors' portal only.
