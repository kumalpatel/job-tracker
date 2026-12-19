/**
 * One rule for every single-key shortcut: never fire while you're typing, in a menu, on a slider
 * or number field, inside a question card like "Did you apply?" ([data-no-shortcuts]), or while a
 * dialog is open.
 */
const CONTROLS =
  "input, textarea, select, [contenteditable='true'], [role='slider'], [role='spinbutton'], [role='combobox'], [role='listbox'], [role='menu'], [role='menuitem'], [data-no-shortcuts]"

export function isTypingTarget(target: EventTarget | null): boolean {
  return target instanceof Element && !!target.closest(CONTROLS)
}

export const dialogOpen = () => !!document.querySelector("[role='dialog'][data-open], [role='alertdialog']")

/** For plain-key shortcuts (S, X, A, arrows): also skip when a modifier is held or a dialog is open. */
export function shortcutBlocked(e: KeyboardEvent): boolean {
  return e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented || isTypingTarget(e.target) || dialogOpen()
}
