import type { ConsentPurpose, LanguageCode } from "../api/types";

export const LANGUAGE_LABELS: Record<LanguageCode, string> = {
  mr: "Marathi",
  hi: "Hindi",
  en: "English",
};

/** meal/hydration/activity/physiotherapy (care_plan.py::ACTIVITY_KINDS) plus the
 * three non-activity components (care_plan.py::CARE_PLAN_COMPONENTS). */
export const CARE_PLAN_COMPONENT_LABELS: Record<string, string> = {
  medication: "Medications",
  meal: "Diet",
  hydration: "Hydration",
  activity: "Activity",
  physiotherapy: "Physiotherapy",
  vitals: "Vitals to monitor",
  appointments: "Appointments",
};

export const CONSENT_PURPOSE_LABELS: Record<ConsentPurpose, string> = {
  voice_contact: "Permission to call the patient",
  call_recording: "Permission to record calls",
  data_processing: "Permission to process the patient's health information",
  caregiver_disclosure: "Permission to share updates with the caregiver",
};

/**
 * Which categories of information a caregiver may be told about. No vocabulary
 * for `authorised_categories` is defined anywhere in care-api yet (it's a plain
 * `list[str]`) — this is a provisional set, not a settled product decision.
 */
export const CAREGIVER_CATEGORIES: { value: string; label: string }[] = [
  { value: "medication", label: "Medication reminders and misses" },
  { value: "vitals", label: "Vitals readings" },
  { value: "symptoms", label: "Symptom / wellbeing updates" },
  { value: "appointments", label: "Appointment reminders" },
  { value: "alerts", label: "Clinical alerts" },
];

export const VITAL_OPTIONS: { value: string; label: string; unit: string }[] = [
  { value: "bp_systolic", label: "Blood pressure (systolic)", unit: "mmHg" },
  { value: "glucose", label: "Blood glucose", unit: "mg/dL" },
  { value: "spo2", label: "Oxygen saturation (SpO2)", unit: "%" },
  { value: "temperature", label: "Temperature", unit: "°C" },
  { value: "pulse", label: "Pulse", unit: "bpm" },
  { value: "weight", label: "Weight", unit: "kg" },
];

export const APPOINTMENT_KIND_LABELS: Record<string, string> = {
  doctor: "Doctor visit",
  lab: "Lab test",
  therapy: "Therapy",
  follow_up: "Follow-up",
};

/** IANA offset for Asia/Kolkata — CLAUDE.md: "Store times in UTC; render in
 * Asia/Kolkata." `<input type="datetime-local">` has no timezone of its own, so
 * the wizard treats whatever the nurse enters as this fixed offset before
 * sending it to care-api (which stores everything in UTC). */
export const IST_OFFSET = "+05:30";
