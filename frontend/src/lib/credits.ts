/**
 * The credits and required notices shown on the Credits page of the patient portal and the front
 * office (Vimal, 30 Dec, #85 8220534068): the same three lists as the doctors' portal's Credits page
 * (#952, doctors-portal src/shri/app/CreditsPage.tsx). Plain data, no styling; each app draws it in
 * its own look. A collection or a model is added here in the same change that adds it (D75, D131).
 */

export interface Credit {
  what: string
  who: string
  license: string
  licenseUrl: string
  source?: string
  changes?: string
}

const BY3 = { license: 'CC BY 3.0', licenseUrl: 'https://creativecommons.org/licenses/by/3.0/' }
const BY4 = { license: 'CC BY 4.0', licenseUrl: 'https://creativecommons.org/licenses/by/4.0/' }
const BYSA4 = { license: 'CC BY-SA 4.0', licenseUrl: 'https://creativecommons.org/licenses/by-sa/4.0/' }
const CC0 = { license: 'CC0 1.0', licenseUrl: 'https://creativecommons.org/publicdomain/zero/1.0/' }
const APACHE = { license: 'Apache-2.0', licenseUrl: 'https://www.apache.org/licenses/LICENSE-2.0' }

export const IMAGE_CREDITS: Credit[] = [
  { what: 'Head CT', who: 'Cepeda S, García-García S. Non-Contrast CT Scans Dataset for Subarachnoid Hemorrhage: Bleeding Segmentation. Río Hortega University Hospital, 2023.', source: 'https://doi.org/10.5281/zenodo.8228847', changes: 'Skull removed and resampled by the source; converted to a DICOM series with a new header; the AI’s outline added.', ...BY4 },
  { what: 'Brain MRI, diffusion', who: 'Hernandez Petzsche MR, et al. ISLES 2022: A multi-center magnetic resonance imaging stroke lesion segmentation dataset. Scientific Data 9, 762 (2022).', source: 'https://doi.org/10.5281/zenodo.7960856', changes: 'Skull removed by the source; empty slices left out, values rounded, converted to a DICOM series with a new header.', ...BY4 },
  { what: 'Lumbar spine MRI', who: 'van der Graaf JW, et al. Lumbar spine segmentation in MR images: a dataset and a public benchmark. Scientific Data 11, 264 (2024).', source: 'https://doi.org/10.5281/zenodo.10159290', changes: 'One series; converted to a DICOM series with a new header.', ...BY4 },
  { what: 'Chest CT', who: 'Armato SG III, McLennan G, Bidaut L, et al. Data From LIDC-IDRI. The Cancer Imaging Archive, 2015.', source: 'https://doi.org/10.7937/K9/TCIA.2015.LO9QL9SX', changes: 'Values limited to the CT range; a new DICOM header; some pictures converted to PNG and resized.', ...BY3 },
  { what: 'Mammograms', who: 'Sawyer-Lee R, Gimenez F, Hoogi A, Rubin D. Curated Breast Imaging Subset of DDSM (CBIS-DDSM). The Cancer Imaging Archive, 2016.', source: 'https://doi.org/10.7937/K9/TCIA.2016.7O02S9CY', changes: 'Converted to PNG and resized, or converted to a DICOM series with a new header.', ...BY3 },
  { what: 'Brain MRI, axial T2', who: 'Novaksean, via Wikimedia Commons.', changes: 'None.', ...BYSA4 },
  { what: 'Knee X-ray', who: 'Ptrump16, via Wikimedia Commons.', changes: 'Resized.', ...BYSA4 },
  { what: 'Other X-rays, ultrasound and eye photographs', who: 'Mikael Häggström and Stillwaterising, via Wikimedia Commons.', ...CC0 },
]

export const SOFTWARE_CREDITS: Credit[] = [
  { what: 'Bleed outlines on head CT', who: 'TotalSegmentator; BLAST-CT.', ...APACHE },
  { what: 'Stroke lesion outlines on MRI', who: 'DeepISLES.', ...APACHE },
]

/** The LOINC notice, word for word, split around its two links. */
export const LOINC_NOTICE = {
  before: 'This material contains content from LOINC® (',
  site: 'http://loinc.org',
  middle: '). LOINC is copyright © 1995-2026, Regenstrief Institute, Inc. and the Logical Observation Identifiers Names and Codes (LOINC) Committee and is available at no cost under the license at ',
  license: 'http://loinc.org/license',
  after: '. LOINC® is a registered United States trademark of Regenstrief Institute, Inc.',
}

/** The source of the running build, the same fixed same-origin path on both hosts (D76, D87). */
export const SOURCE_CODE_URL = '/source.tar.gz'
