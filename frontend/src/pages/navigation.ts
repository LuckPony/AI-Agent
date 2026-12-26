export function navigateTo(path: string): void {
  if (window.location.pathname === path && !window.location.search) return;
  window.history.pushState({}, "", path);
  window.dispatchEvent(new Event("app:navigate"));
}
