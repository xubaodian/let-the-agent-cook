export function requestedIndex(items: { id: string }[], parameter: string) {
  const id = new URLSearchParams(window.location.search).get(parameter)
  return Math.max(0, items.findIndex((item) => item.id === id))
}

export function rememberSelection(parameter: string, id: string) {
  const location = new URL(window.location.href)
  location.searchParams.set(parameter, id)
  window.history.replaceState(window.history.state, "", location)
}
