import { writable, derived, type Readable } from 'svelte/store';
import { api, type UserResponse } from '$lib/api';

export interface AuthState {
  user: UserResponse | null;
  loading: boolean;
  error: string | null;
  isAuthenticated: boolean;
}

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

    async fetchMe(): Promise<UserResponse | null> {
      update((s) => ({ ...s, loading: true, error: null }));

      try {
        const { data, error, response } = await api.GET('/api/v1/me');

        if (response.status === 401) {
          update((s) => ({
            ...s,
            user: null,
            loading: false,
            isAuthenticated: false,
            error: 'Unauthorized: Cloudflare Access session missing or expired.'
          }));
          return null;
        }

        const status = response.status;
        if (error || !data) {
          throw new Error(`API returned ${status}`);
        }

        update((s) => ({
          ...s,
          user: data,
          loading: false,
          isAuthenticated: true,
          error: null
        }));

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

export const currentUser: Readable<UserResponse | null> = derived(authStore, ($auth) => $auth.user);

export const isAdmin: Readable<boolean> = derived(authStore, ($auth) =>
  Boolean($auth.user?.is_admin)
);

export const isAuthenticated: Readable<boolean> = derived(
  authStore,
  ($auth) => $auth.isAuthenticated
);

export const authLoading: Readable<boolean> = derived(authStore, ($auth) => $auth.loading);

export const authError: Readable<string | null> = derived(authStore, ($auth) => $auth.error);
