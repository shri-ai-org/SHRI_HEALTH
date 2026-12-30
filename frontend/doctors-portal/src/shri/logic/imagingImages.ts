// SHRI_HEALTH: the images on an imaging report (#386, #393), for the record's Imaging
// reports tab ("View image") and the study viewer (S-15-04, src/shri/imaging/viewer/ApiImageStudy.tsx).
// Each image is read the D105 way: createDownloadUrl gives a one-time link (about a minute) to our
// own API's /files/{fileId}/content, and the viewer shows the image from that link, as the front
// desk's insurance-card photos do (the API client returns JSON bodies only). Nothing is cached or
// kept: a failed or expired link says so and asks again with fresh links. Never a sample picture.

import { createDownloadUrl } from '../../../../src/api/generated/endpoints/files/files'
import type { ImagingReportImage } from '../../../../src/api/generated/model'

import type { SeriesView } from './series'

/** What the picture shows, without the credit the stored caption ends with: credits are on the Credits page (Vimal, 30 Dec). */
export function pictureCaption(image: Pick<ImagingReportImage, 'caption'>): string | undefined {
  return image.caption?.replace(/\s*Image: .*$/s, '').trim() || undefined
}

/** A report row offers "View image" only when it has images; a text-only report keeps no button. */
export function canView(report: { images: readonly unknown[] }): boolean {
  return report.images.length > 0
}

/** Where the study viewer opens a report's images: the report and its patient, both opaque IDs (D13). */
export function viewerPath(patientId: string, reportId: string): string {
  return `/radiology/study/${encodeURIComponent(reportId)}/view?patient=${encodeURIComponent(patientId)}`
}

export interface LoadedImage {
  image: ImagingReportImage
  /** The image's one-time link (about a minute); asked for again on Try again. */
  src: string
}

/** One image's fresh one-time link. */
export async function loadImage(image: ImagingReportImage): Promise<LoadedImage> {
  const link = await createDownloadUrl(image.id)
  if (link.status !== 200) throw new Error("The image's link could not be made")
  return { image, src: link.data.url }
}

/** Every image's link, asked for together: one failure fails the set, so the screen asks again. */
export function loadImages(images: ImagingReportImage[]): Promise<LoadedImage[]> {
  return Promise.all(images.map((image) => loadImage(image)))
}

/** The report's images as one series for the existing Workstation: one frame per image. */
export function reportSeries(reportId: string, studyName: string, loaded: LoadedImage[]): SeriesView {
  const at = (n: number) => loaded[Math.min(Math.max(n, 1), loaded.length) - 1]
  return {
    key: `report:${reportId}`,
    kind: loaded.length > 1 ? 'stack' : 'single',
    frames: loaded.length,
    path: (n) => at(n).src,
    label: (n) => `${studyName}, picture ${n} of ${loaded.length}`,
    alt: (n) => pictureCaption(at(n).image) ?? studyName,
    topLeft: [studyName],
    topRight: [],
    frameNote: (n) => pictureCaption(at(n).image),
    frameWord: 'image',
  }
}

/**
 * What the viewer says when an image can't be shown, by the refusal's status (Anand's review of
 * #417): 403 no access to images, 404 not there or the link already used, 409/410 not ready or
 * expired; anything else (or an image that failed to load) the general line.
 */
export function imageProblem(status?: number): string {
  if (status === 403) return "You don't have access to this report's images."
  if (status === 404) return "This image isn't available. Try again."
  if (status === 409 || status === 410) return 'The image link expired. Try again.'
  return "Couldn't load the image. The link may have expired."
}
