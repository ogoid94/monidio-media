import { toast } from '$lib/stores/toast';

/** The server's own explanation of an error, when it sent one. */
export function errorDetail(error: unknown): string | null {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === 'string') return detail;
  const first = Array.isArray(detail) ? (detail[0] as { msg?: unknown }) : null;
  return typeof first?.msg === 'string' ? first.msg.replace(/^Value error, /, '') : null;
}

/** Run a write request and show an error toast when it fails. Returns true on success. */
export async function runAction(
  request: Promise<{ response: Response; error?: unknown }>,
  failMessage: string
): Promise<boolean> {
  try {
    const { response, error } = await request;
    if (response.ok) return true;
    toast.error(errorDetail(error) ?? `${failMessage} (${response.status})`);
  } catch {
    toast.error(`${failMessage}. Check your connection.`);
  }
  return false;
}
