/**
 * Authentication and User Profile Types for Media Tracker.
 * Mirrors FastAPI UserResponse and UserSettingsResponse schemas.
 */

export interface UserSettings {
  timezone: string;
  theme: 'system' | 'dark' | 'light' | string;
  default_page: string;
  show_adult: boolean;
  preferences: Record<string, unknown>;
}

export interface User {
  id: string;
  email: string;
  cf_sub: string | null;
  display_name: string | null;
  is_disabled: boolean;
  is_admin: boolean;
  data_version: number;
  created_at: string;
  last_seen_at: string | null;
  settings: UserSettings;
  logout_url?: string;
}

export interface AuthState {
  user: User | null;
  loading: boolean;
  error: string | null;
  isAuthenticated: boolean;
}
