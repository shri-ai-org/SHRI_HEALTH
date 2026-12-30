/**
 * Credits and the source of the running build, in the profile menu (Vimal's list, 30 Dec). Behind
 * VITE_FEATURE_CREDITS, off by default, until the notices for the page and the staff host's source
 * address are agreed (#85 NEEDS ANSWER 8218109570).
 */
export const creditsOn = (env: Record<string, string | undefined> = import.meta.env) => env.VITE_FEATURE_CREDITS === 'on'

/** The same fixed same-origin path the patient portal links to (D76, D87). */
export const SOURCE_CODE_URL = '/source.tar.gz'
