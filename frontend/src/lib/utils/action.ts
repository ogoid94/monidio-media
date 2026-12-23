import { toast } from '$lib/stores/toast';

/** Run a write request and show an error toast when it fails. Returns true on success. */
export async function runAction(
  request: Promise<{ response: Response; error?: unknown }>,
  failMessage: string
): Promise<boolean> {
  try {
    const { response, error } = await request;
    if (response.ok) return true;
    const detail = (error as { detail?: unknown } | undefined)?.detail;
    toast.error(typeof detail === 'string' ? detail : `${failMessage} (${response.status})`);
  } catch {
    toast.error(`${failMessage}. Check your connection.`);
  }
  return false;
}
