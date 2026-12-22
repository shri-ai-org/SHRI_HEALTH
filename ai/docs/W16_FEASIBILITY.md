# W16 feasibility notes (#635)

Three features the clinician walkthrough asked about, and whether we can build them. These are notes, not decisions. Anything they recommend that changes a decision, a licence or a date goes to Vimal first.

Checked on 22 Dec 2026: published papers, public datasets and open-source projects, read from their own pages. "We found no released code" means none on the paper's page, on GitHub or on Zenodo at that date. It doesn't mean none exists.

| Feature | Verdict | When |
|---|---|---|
| 1. CT angiography: blocked-artery detection | Not feasible on our rules today: no open model whose weights we may use, and no permissively licensed training data | Revisit in P1 |
| 2. CT ischemia scoring (ASPECTS) | Not feasible: no open model, little licensed labelled data, and experts often disagree on the score | Revisit in P2 |
| 3. Record sharing between hospitals (C-CDA import) | Feasible with open tools | P1, as planned (inventory #212) |

## 1. CT angiography: blocked-artery detection

**What it would do:** on a head and neck CT angiogram, flag a suspected blocked large artery (the internal carotid, the first parts of the middle cerebral artery, or the basilar artery), with its side, as a research result under D133's rules.

**What exists:**
- **Commercial products:** Viz.ai, RapidAI, Brainomix, Aidoc, Nicolab's StrokeViewer and others sell this as regulated software. They are proprietary services, so each would be a vendor in the licence exceptions register (D75) and would need a BAA before any real patient's scan was sent.
- **Research:** Brugnara, Baumgartner and colleagues (Heidelberg; *Nature Communications* 14:4938, 2023, doi:10.1038/s41467-023-40564-8) describe a network that finds vessel occlusions on CT angiography in under 2 minutes. In external validation it had a sensitivity of at least 87% and a negative predictive value of at least 93%. The paper offers an online platform that runs the network. We found no released code or weights. An online platform is an outside service, so D12 and ADR-08 rule it out for patient data.
- **Building blocks:**
  - The TopCoW challenge publishes CT and MR angiograms with labelled arteries of the circle of Willis (Zenodo 15692630). Its terms allow use with credit, but **commercial use needs the data owner's permission**, and some cases carry CC BY-NC. Under our rules that is non-commercial data, which waits for Vimal.
  - nnU-Net (Apache-2.0) could be trained on such data. TopCoW labels arteries, though, not blockages, so a blockage detector would still need cases labelled for occlusions.

**CPU:** our only measurement is the bleed model: TotalSegmentator on one head CT took 8 to 13 minutes on 2 CPUs (`stroke-ct/VALIDATION.md`). A 3D network on a CT angiogram, which has more slices, would take at least as long. That would need the same "Precomputed" fallback as D133 rule 5.

**Options:**
1. **Wait** for an open model with permissively licensed weights, and check again in P1.
2. **Train our own** with nnU-Net. This needs permissively licensed CT angiograms labelled for occlusions, and we found none. It would also need an expert-labelled test set before any claim (D133 rule 6).
3. **Use a vendor** from the list above, as configuration only, entered in the licence register with a BAA. This costs money, so it's Vimal's decision.

**Recommendation:** no build before the pilot. CT angiograms open in the image viewer (D132) without AI. Revisit option 1 in P1.

## 2. CT ischemia scoring (ASPECTS)

**What it would do:** on a non-contrast head CT, score early ischemic change in the 10 ASPECTS regions of the middle cerebral artery territory (10 is normal, and each affected region takes off 1).

**What exists:**
- **Commercial products:** Brainomix (e-ASPECTS), RapidAI and Heuron, among others, all proprietary.
- **Research:** we found no released code or weights for:
  - EIS-Net (Kuang, Menon, Sohn and Qiu, *Medical Image Analysis* 70:101984, 2021), which outlines early infarct and scores ASPECTS together;
  - the automated ASPECTS method in arXiv 2203.03622;
  - Cao et al. (*Human Brain Mapping*, 2022).
- **Data:** ISLES 2024 (non-contrast CT, CT angiography and perfusion, with follow-up MRI lesions) is CC BY-NC. We found no permissively licensed CT set with per-region ASPECTS labels.

**Why it's hard:** early ischemic change is subtle, and experts often disagree on the score, so a tool needs a large expert-scored set to train on and another to test against. The region map itself is doable: an atlas of the 10 regions registered to each scan with SimpleITK or ANTs, both Apache-2.0. The per-region judgement is the hard part.

**What we already have:** CT perfusion (W7, D133) estimates the core and the tissue at risk, which is the more direct measure when a perfusion scan exists.

**Recommendation:** no build before the pilot. Revisit in P2 if a permissively licensed, expert-scored dataset or an open model appears.

## 3. Record sharing between hospitals (C-CDA import, P1)

**What it would do:** a clinician imports a C-CDA document from another hospital (a continuity of care document, a discharge summary, a referral note). The original is kept as an outside document, and the clinician brings its problems, medications and allergies into the chart one at a time.

**Where it stands:** `POST /ccda/import` is inventory #212 (Anand, batch B6, `ccda:import`), and `contracts/openapi/modules/ccda.yaml` is still empty. The previous-notes screen (W4) already labels outside records with their source.

**Open tools** (licences as each project states them; each still needs the 7-day rule and the D75 check before it's added):
- **Microsoft FHIR Converter** (MIT): Liquid templates that turn C-CDA documents into FHIR R4 (CCD, discharge summary, history and physical and more). It runs on .NET, so it would be a separate container, which D75's scope allows.
- **python-fhir-converter:** a Python port of those templates. Its licence is to be confirmed.
- **ccda-to-fhir** (MIT on PyPI): follows HL7's C-CDA on FHIR guide and refuses unexpected input rather than dropping it. It's a young project, so its maturity needs checking.

**A design that fits our rules:**
1. **Keep the original:** the XML is stored through the documents and file services, encrypted, scanned by ClamAV, and labelled with its source (D105, D56's pattern).
2. **Parse safely:** XML is parsed with entity expansion off, and size limits are enforced. Nothing is written while parsing.
3. **Reconcile, one item at a time:** the clinician brings each problem, medication or allergy into the chart (the D127 pattern for drafts). Each accepted item gets a `Provenance` naming the source document, written in the same transaction. Nothing enters the chart without the clinician.
4. **Codes:** C-CDA uses SNOMED CT, LOINC, RxNorm and ICD-10. SNOMED CT needs the UMLS licence (Q8). Codes we can't map are kept as text on the outside document, never guessed.
5. **Who:** the contract and storage Anand (D114), the reconciliation screen Minalini, and the standards review Vimal.

**Effort:** about two to three weeks for a continuity of care document with problems, medications and allergies. Other document types and results come later.

**Recommendation:** build it in P1 as planned. Bring it forward only if Sena asks for it before the pilot.
