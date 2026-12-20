/**
 * Local, in-progress row shapes for the care-plan step's repeatable lists.
 * `saved` tracks whether this row has already been POSTed, so "Save &
 * continue" only submits what's new when a nurse comes back and adds more.
 */

export interface MedicationDraft {
  localId: string;
  name: string;
  form: string;
  quantity: string;
  timesOfDay: string[];
  effectiveFrom: string;
  saved: boolean;
}

export type ActivityKind = "meal" | "hydration" | "activity" | "physiotherapy";

export interface ActivityDraft {
  localId: string;
  notes: string;
  timesOfDay: string[];
  saved: boolean;
}

export interface VitalsDraft {
  localId: string;
  vital: string;
  unit: string;
  min: string;
  max: string;
  saved: boolean;
}

export interface AppointmentDraft {
  localId: string;
  kind: "doctor" | "lab" | "therapy" | "follow_up";
  scheduledFor: string;
  location: string;
  preparation: string;
  saved: boolean;
}

let nextLocalId = 0;
export function newLocalId(): string {
  nextLocalId += 1;
  return `row-${nextLocalId}`;
}
