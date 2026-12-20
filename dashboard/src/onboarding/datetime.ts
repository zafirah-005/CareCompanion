import { IST_OFFSET } from "./constants";

/**
 * `<input type="datetime-local">` gives "YYYY-MM-DDTHH:MM" with no timezone of
 * its own. CLAUDE.md: "Store times in UTC; render in Asia/Kolkata" — the
 * wizard treats whatever wall-clock time the nurse enters as Asia/Kolkata and
 * appends its fixed offset, so care-api (which stores everything in UTC)
 * converts it correctly instead of guessing the server's local timezone.
 */
export function toIstIso(datetimeLocalValue: string): string {
  return `${datetimeLocalValue}:00${IST_OFFSET}`;
}
