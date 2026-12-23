/** True once the user has moved between pages inside the app, so "Back" can use the history. */
let hasInAppHistory = false;

export function markInAppNavigation() {
  hasInAppHistory = true;
}

export function canGoBack(): boolean {
  return hasInAppHistory;
}
