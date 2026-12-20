import { apiGet, apiPost, apiPut } from "./http";
import type {
  ActivationReadiness,
  Appointment,
  AppointmentCreate,
  CareActivity,
  CareActivityCreate,
  CareProgramme,
  Caregiver,
  CaregiverCreate,
  Consent,
  ConsentCreate,
  Facility,
  FacilityCreate,
  Medication,
  MedicationCreate,
  MedicationSchedule,
  MedicationScheduleCreate,
  PatientOnboardingCreate,
  PatientOnboardingResult,
  SetActivatedComponentsRequest,
  VitalsConfig,
  VitalsConfigCreate,
} from "./types";

export const listFacilities = () => apiGet<Facility[]>("/facilities");

export const createFacility = (payload: FacilityCreate) =>
  apiPost<Facility>("/facilities", payload);

export const createPatient = (payload: PatientOnboardingCreate) =>
  apiPost<PatientOnboardingResult>("/patients", payload);

export const createMedication = (payload: MedicationCreate) =>
  apiPost<Medication>("/medications", payload);

export const createMedicationSchedule = (
  medicationId: string,
  payload: MedicationScheduleCreate,
) => apiPost<MedicationSchedule>(`/medications/${medicationId}/schedules`, payload);

export const createCareActivity = (payload: CareActivityCreate) =>
  apiPost<CareActivity>("/care-activities", payload);

export const createVitalsConfig = (payload: VitalsConfigCreate) =>
  apiPost<VitalsConfig>("/vitals-config", payload);

export const createAppointment = (payload: AppointmentCreate) =>
  apiPost<Appointment>("/appointments", payload);

export const setActivatedComponents = (
  programmeId: string,
  payload: SetActivatedComponentsRequest,
) => apiPut<CareProgramme>(`/programmes/${programmeId}/activated-components`, payload);

export const createCaregiver = (payload: CaregiverCreate) =>
  apiPost<Caregiver>("/caregivers", payload);

export const createConsent = (payload: ConsentCreate) =>
  apiPost<Consent>("/consents", payload);

export const getActivationReadiness = (programmeId: string) =>
  apiGet<ActivationReadiness>(`/programmes/${programmeId}/activation-readiness`);

export const activateProgramme = (programmeId: string) =>
  apiPost<CareProgramme>(`/programmes/${programmeId}/activate`, {});
