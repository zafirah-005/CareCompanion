import type { ActivationReadiness } from "./types";

/**
 * Every care-api route now resolves this header against a real `users` row
 * (api/deps.py::get_actor_context, Phase 4 §1) — RLS makes it a real security
 * boundary server-side, but there is still no login page. This module-level
 * mutable value + setter is the dev-only stopgap: ActingAsPicker calls
 * setActingUserId() when a care-team member is picked from a dropdown, and
 * apiFetch reads the current value on every call below. A sensible default
 * keeps existing behaviour (and every test that doesn't care) working as-is.
 */
let actingUserId = "00000000-0000-0000-0000-000000000001";

export function setActingUserId(id: string): void {
  actingUserId = id;
}

/**
 * care_api.services.errors.ServiceError.to_detail() shape, as returned by the one
 * exception handler in api/errors.py: `{"detail": {"message": ..., readiness?}}`.
 * A FastAPI/Pydantic 422 instead returns `{"detail": [{"msg": ..., ...}, ...]}` —
 * both are normalised into ApiError.message below.
 */
export class ApiError extends Error {
  readonly status: number;
  readonly readiness?: ActivationReadiness;

  constructor(status: number, message: string, readiness?: ActivationReadiness) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.readiness = readiness;
  }
}

function messageFromDetail(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && "message" in detail) {
    return String((detail as { message: unknown }).message);
  }
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as { msg?: string; loc?: unknown[] };
    const field = Array.isArray(first.loc) ? first.loc.at(-1) : undefined;
    return field ? `${field}: ${first.msg ?? "invalid value"}` : (first.msg ?? "invalid request");
  }
  return "request failed";
}

async function toApiError(response: Response): Promise<ApiError> {
  let body: { detail?: unknown } = {};
  try {
    body = await response.json();
  } catch {
    // no JSON body — fall through with a generic message
  }
  const detail = body.detail;
  const readiness =
    detail && typeof detail === "object" && "readiness" in detail
      ? ((detail as { readiness: ActivationReadiness }).readiness ?? undefined)
      : undefined;
  return new ApiError(response.status, messageFromDetail(detail), readiness);
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      "X-Acting-User-Id": actingUserId,
      ...init?.headers,
    },
  });
  if (!response.ok) {
    throw await toApiError(response);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export function apiGet<T>(path: string): Promise<T> {
  return apiFetch<T>(path, { method: "GET" });
}

export function apiPost<T>(path: string, body: unknown): Promise<T> {
  return apiFetch<T>(path, { method: "POST", body: JSON.stringify(body) });
}

export function apiPut<T>(path: string, body: unknown): Promise<T> {
  return apiFetch<T>(path, { method: "PUT", body: JSON.stringify(body) });
}
