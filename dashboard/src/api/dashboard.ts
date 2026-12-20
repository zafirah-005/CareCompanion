import { apiGet, apiPost } from "./http";
import type {
  AlertActionCreate,
  AlertRead,
  AlertWithReasonRead,
  DecliningPatientRead,
  PatientDetailRead,
  PatientSummaryRead,
  PriorityPatientRead,
  ProgressTrendRead,
  UserRead,
} from "./types";

export const getPatientSummaries = () => apiGet<PatientSummaryRead[]>("/dashboard/patients");

export const getPriorityPatients = () => apiGet<PriorityPatientRead[]>("/dashboard/priority");

export const getPatientDetail = (patientId: string) =>
  apiGet<PatientDetailRead>(`/dashboard/patients/${patientId}`);

export const listPatientAlerts = (patientId: string) =>
  apiGet<AlertWithReasonRead[]>(`/patients/${patientId}/alerts`);

export const postAlertAction = (alertId: string, payload: AlertActionCreate) =>
  apiPost<AlertRead>(`/alerts/${alertId}/actions`, payload);

export const acknowledgeAlert = (alertId: string) =>
  apiPost<AlertRead>(`/alerts/${alertId}/acknowledge`, {});

export const closeAlert = (alertId: string, note?: string) =>
  apiPost<AlertRead>(`/alerts/${alertId}/close`, { note });

export const getUsers = (facilityId: string) =>
  apiGet<UserRead[]>(`/users?facility_id=${encodeURIComponent(facilityId)}`);

export const getPatientProgress = (patientId: string, days = 30) =>
  apiGet<ProgressTrendRead>(`/dashboard/patients/${patientId}/progress?days=${days}`);

export const getDeclineReview = () =>
  apiGet<DecliningPatientRead[]>("/dashboard/decline-review");
