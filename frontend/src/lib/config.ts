/**
 * Public (browser-safe) configuration loaded from environment variables.
 * Only NEXT_PUBLIC_* values belong here; never put Secrets in the frontend.
 */
export interface PublicConfig {
  apiBaseUrl: string;
}

const DEFAULT_API_BASE_URL = "http://localhost:8000";

export function loadPublicConfig(
  env: Record<string, string | undefined> = {
    NEXT_PUBLIC_API_BASE_URL: process.env.NEXT_PUBLIC_API_BASE_URL,
  },
): PublicConfig {
  const raw = env.NEXT_PUBLIC_API_BASE_URL?.trim();
  return { apiBaseUrl: (raw || DEFAULT_API_BASE_URL).replace(/\/+$/, "") };
}

export const config = loadPublicConfig();
