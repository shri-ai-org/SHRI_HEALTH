/**
 * Bug 7 guard: long text must stay inside its box. jsdom has no layout, so this checks the CSS that
 * keeps it in: the element showing the text either truncates (with the full text as its title, so
 * nothing is lost) or wraps, and its parent can shrink below its content (min-width: 0). The DOM
 * audit in a real browser checks the boxes themselves.
 */
const TRUNCATES = ['truncate']
const WRAPS = ['break-words', '[overflow-wrap:anywhere]', 'whitespace-normal']
const SHRINKS = ['min-w-0', 'max-w-full']

export function containmentProblems(el: HTMLElement, full: string): string[] {
  const problems: string[] = []
  const classes = el.classList
  const truncates = TRUNCATES.some((c) => classes.contains(c))
  const wraps = WRAPS.some((c) => classes.contains(c))
  if (!truncates && !wraps) problems.push('neither truncates nor wraps')
  if (truncates && el.title !== full) problems.push(`truncates without the full text as its title (title "${el.title}")`)
  const parent = el.parentElement
  if (!SHRINKS.some((c) => classes.contains(c) || parent?.classList.contains(c))) problems.push('neither it nor its parent can shrink (min-w-0 or max-w-full)')
  return problems
}
