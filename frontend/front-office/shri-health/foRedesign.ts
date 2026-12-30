/**
 * The front-office redesign (Minalini, 30 Dec 2026): warm neutral tokens, a graphite sidebar and
 * no gradients, all scoped under the `fo-v2` class on <html>. Behind VITE_FEATURE_FO_REDESIGN,
 * which stays off; with it off nothing gets the class and the app looks exactly as before.
 */
export const FO_V2_CLASS = 'fo-v2'

export const foRedesignOn = (env: Record<string, string | undefined> = import.meta.env) => env.VITE_FEATURE_FO_REDESIGN === 'on'

/** Puts the class on <html> (so dialogs portalled to <body> get it too) and takes it off again. */
export function applyFoRedesign(on: boolean, root: HTMLElement = document.documentElement): () => void {
  if (!on) return () => {}
  root.classList.add(FO_V2_CLASS)
  return () => root.classList.remove(FO_V2_CLASS)
}
