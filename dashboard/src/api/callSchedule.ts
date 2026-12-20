import { apiGet, apiPost, apiPut } from "./http";
import type { CallScheduleRead } from "./types";

export const getCallSchedule = (patientId: string) =>
  apiGet<CallScheduleRead>(`/patients/${patientId}/call-schedule`);

/** `dailyTime` is "HH:MM" India time; required when `enabled` is true. */
export const setCallSchedule = (patientId: string, enabled: boolean, dailyTime: string | null) =>
  apiPut<CallScheduleRead>(`/patients/${patientId}/call-schedule`, {
    enabled,
    daily_time: dailyTime,
  });

export const callInOneMinute = (patientId: string) =>
  apiPost<CallScheduleRead>(`/patients/${patientId}/call-schedule/call-soon`, {});
