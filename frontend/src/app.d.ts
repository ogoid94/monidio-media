declare global {
  /** `version` of package.json, set by vite.config.ts */
  const __APP_VERSION__: string;

  namespace App {
    // interface Error {}
    // interface Locals {}
    // interface PageData {}
    interface PageState {
      /** Number of open menus that the back button closes (utils/overlay.ts). */
      overlay?: number;
    }
    // interface Platform {}
  }
}

export {};
