import { apiGet, apiPost } from "./http";
import type { CallStatusRead, RecentCallRead } from "./types";

export const startPatientCall = (patientId: string) =>
  apiPost<CallStatusRead>(`/patients/${patientId}/calls`, {});

export const getPatientCall = (patientId: string, callId: string) =>
  apiGet<CallStatusRead>(`/patients/${patientId}/calls/${callId}`);

export const listPatientCalls = (patientId: string) =>
  apiGet<RecentCallRead[]>(`/patients/${patientId}/calls`);
