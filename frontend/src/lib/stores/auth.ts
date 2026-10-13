import { writable, derived, type Readable } from 'svelte/store';
import type { User, AuthState } from '$lib/types/auth';

const initialState: AuthState = {
  user: null,
  loading: true,
  error: null,
  isAuthenticated: false
};

function createAuthStore() {
  const { subscribe, set, update } = writable<AuthState>(initialState);

  return {
    subscribe,

    /**
     * Fetch authenticated user profile from GET /api/v1/me.
     */
    async fetchMe(): Promise<User | null> {
      update((s) => ({ ...s, loading: true, error: null }));

      try {
        const res = await fetch('/api/v1/me', {
          headers: {
            Accept: 'application/json'
          }
        });

        if (res.status === 401) {
          update((s) => ({
            ...s,
            user: null,
            loading: false,
            isAuthenticated: false,
            error: 'Unauthorized: Cloudflare Access session missing or expired.'
          }));
          return null;
        }

        if (!res.ok) {
          const errText = await res.text();
          throw new Error(`API returned ${res.status}: ${errText}`);
        }

        const data: User = await res.json();
        update((s) => ({
          ...s,
          user: data,
          loading: false,
          isAuthenticated: true,
          error: null
        }));

        // Apply user theme preference
        if (typeof document !== 'undefined' && data.settings?.theme) {
          const theme = data.settings.theme;
          if (theme === 'dark') {
            document.documentElement.classList.add('dark');
          } else if (theme === 'light') {
            document.documentElement.classList.remove('dark');
          }
        }

        return data;
      } catch (err: unknown) {
        const message = err instanceof Error ? err.message : 'Failed to fetch user profile';
        update((s) => ({
          ...s,
          loading: false,
          error: message
        }));
        return null;
      }
    },

    /**
     * Clear client auth state before redirecting to Cloudflare logout.
     */
    logoutLocal() {
      set({
        user: null,
        loading: false,
        error: null,
        isAuthenticated: false
      });
    }
  };
}

export const authStore = createAuthStore();

// Derived convenience stores
export const currentUser: Readable<User | null> = derived(
  authStore,
  ($auth) => $auth.user
);

export const isAdmin: Readable<boolean> = derived(
  authStore,
  ($auth) => Boolean($auth.user?.is_admin)
);

export const isAuthenticated: Readable<boolean> = derived(
  authStore,
  ($auth) => $auth.isAuthenticated
);

export const authLoading: Readable<boolean> = derived(
  authStore,
  ($auth) => $auth.loading
);

export const authError: Readable<string | null> = derived(
  authStore,
  ($auth) => $auth.error
);
