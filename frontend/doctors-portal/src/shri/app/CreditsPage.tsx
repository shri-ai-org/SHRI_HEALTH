/**
 * SHRI_HEALTH: the one place for image credits, required notices and the source code (Vimal, 30 Dec),
 * opened from the profile menu. Nothing of it is shown beside a picture or an AI result. A collection
 * or a model is added here in the same change that adds it to the clinic (D75, D131).
 */

import type { ReactNode } from 'react'

import { Card } from '../ui/primitives'

import { BackButton } from './BackButton'

interface Credit {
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

/** The source of exactly this build (D76: AGPL-3.0 §13), in the public repository. */
export function sourceUrl(commit: string): string {
  const repo = 'https://github.com/shri-ai-org/SHRI_HEALTH'
  return /^[0-9a-f]{7,40}$/.test(commit) ? `${repo}/tree/${commit}` : repo
}

const link = 'inline-flex min-h-[44px] items-center font-medium text-sh-text underline underline-offset-2'

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Card title={title}>
      <div className="text-[14px]/[1.55] text-sh-text-2">{children}</div>
    </Card>
  )
}

function Credits({ items }: { items: Credit[] }) {
  return (
    <ul className="flex flex-col">
      {items.map((c) => (
        <li key={c.what} className="border-t border-sh-line py-[12px] first:border-t-0 first:pt-0">
          <p className="font-semibold text-sh-text">{c.what}</p>
          <p className="break-words">{c.who}</p>
          {c.changes && <p>Changes: {c.changes}</p>}
          <p className="flex flex-wrap gap-x-[16px]">
            <a href={c.licenseUrl} target="_blank" rel="noopener noreferrer" className={link}>
              {c.license}
            </a>
            {c.source && (
              <a href={c.source} target="_blank" rel="noopener noreferrer" className={link}>
                Source
              </a>
            )}
          </p>
        </li>
      ))}
    </ul>
  )
}

export function CreditsPage() {
  return (
    <div className="flex max-w-[960px] flex-col gap-[16px] pb-[24px]">
      <div className="flex items-center gap-[12px]">
        <BackButton />
        <h1 className="text-[28px]/[1.15] font-normal tracking-[-0.02em] text-sh-text">Credits</h1>
      </div>
      <Section title="Images">
        <Credits items={IMAGE_CREDITS} />
      </Section>
      <Section title="Image analysis">
        <Credits items={SOFTWARE_CREDITS} />
      </Section>
      <Section title="Medical codes">
        <p>
          This material contains content from LOINC® (
          <a href="http://loinc.org" target="_blank" rel="noopener noreferrer" className="underline">
            http://loinc.org
          </a>
          ). LOINC is copyright © 1995-2026, Regenstrief Institute, Inc. and the Logical Observation Identifiers Names and Codes (LOINC) Committee and is available at no cost under the license at{' '}
          <a href="http://loinc.org/license" target="_blank" rel="noopener noreferrer" className="underline">
            http://loinc.org/license
          </a>
          . LOINC® is a registered United States trademark of Regenstrief Institute, Inc.
        </p>
      </Section>
      <Section title="Shri-AI Health">
        <p>Copyright the Shri-AI Health authors. Licensed under the GNU Affero General Public License v3.0.</p>
        <a href={sourceUrl(__BUILD_COMMIT__)} target="_blank" rel="noopener noreferrer" className={link}>
          Source code
        </a>
      </Section>
    </div>
  )
}
