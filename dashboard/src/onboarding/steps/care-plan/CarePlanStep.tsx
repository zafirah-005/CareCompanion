import { useState } from "react";

import { ApiError } from "../../../api/http";
import {
  createAppointment,
  createCareActivity,
  createMedication,
  createMedicationSchedule,
  createVitalsConfig,
  setActivatedComponents,
} from "../../../api/onboarding";
import { ErrorBanner } from "../../ErrorBanner";
import { toIstIso } from "../../datetime";
import type { ActivityKind } from "../../draftTypes";
import type { WizardDraft } from "../../OnboardingWizard";
import { ActivityList } from "./ActivityList";
import { AppointmentsList } from "./AppointmentsList";
import { MedicationsList } from "./MedicationsList";
import { VitalsList } from "./VitalsList";

interface Props {
  draft: WizardDraft;
  updateDraft: (patch: Partial<WizardDraft>) => void;
  onNext: () => void;
  onBack: () => void;
}

const ACTIVITY_SECTIONS: { kind: ActivityKind; label: string; placeholder: string }[] = [
  { kind: "meal", label: "Diet", placeholder: "e.g. soft diet, low salt" },
  { kind: "hydration", label: "Hydration", placeholder: "e.g. 2 litres/day" },
  { kind: "activity", label: "Activity", placeholder: "e.g. 15-minute walk" },
  { kind: "physiotherapy", label: "Physiotherapy", placeholder: "e.g. breathing exercises" },
];

export function CarePlanStep({ draft, updateDraft, onNext, onBack }: Props) {
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const programmeId = draft.programme?.id;

  const handleSave = async () => {
    if (!programmeId) return;
    setError(null);
    setSubmitting(true);
    try {
      const medications = [...draft.medications];
      for (let i = 0; i < medications.length; i++) {
        const row = medications[i];
        if (row.saved) continue;
        const complete = row.name.trim() && row.quantity.trim() && row.timesOfDay.length > 0;
        if (!complete) continue;
        const medication = await createMedication({
          programme_id: programmeId,
          name: row.name.trim(),
          ...(row.form.trim() ? { form: row.form.trim() } : {}),
        });
        await createMedicationSchedule(medication.id, {
          medication_id: medication.id,
          quantity: row.quantity.trim(),
          times_of_day: row.timesOfDay,
          effective_from: row.effectiveFrom,
        });
        medications[i] = { ...row, saved: true };
      }

      const activities = { ...draft.activities };
      for (const { kind } of ACTIVITY_SECTIONS) {
        const kindRows = [...activities[kind]];
        for (let i = 0; i < kindRows.length; i++) {
          const row = kindRows[i];
          if (row.saved || !row.notes.trim()) continue;
          await createCareActivity({
            programme_id: programmeId,
            kind,
            target: { notes: row.notes.trim() },
            times_of_day: row.timesOfDay,
          });
          kindRows[i] = { ...row, saved: true };
        }
        activities[kind] = kindRows;
      }

      const vitals = [...draft.vitals];
      for (let i = 0; i < vitals.length; i++) {
        const row = vitals[i];
        if (row.saved || row.min === "" || row.max === "" || !row.unit.trim()) continue;
        await createVitalsConfig({
          programme_id: programmeId,
          vital: row.vital,
          unit: row.unit.trim(),
          plausible_min: Number(row.min),
          plausible_max: Number(row.max),
        });
        vitals[i] = { ...row, saved: true };
      }

      const appointments = [...draft.appointments];
      for (let i = 0; i < appointments.length; i++) {
        const row = appointments[i];
        if (row.saved || !row.scheduledFor) continue;
        await createAppointment({
          programme_id: programmeId,
          kind: row.kind,
          scheduled_for: toIstIso(row.scheduledFor),
          ...(row.location.trim() ? { location: row.location.trim() } : {}),
          ...(row.preparation.trim() ? { preparation: row.preparation.trim() } : {}),
        });
        appointments[i] = { ...row, saved: true };
      }

      const activatedComponents = [
        ...(medications.some((r) => r.saved) ? ["medication"] : []),
        ...ACTIVITY_SECTIONS.filter((s) => activities[s.kind].some((r) => r.saved)).map(
          (s) => s.kind,
        ),
        ...(vitals.some((r) => r.saved) ? ["vitals"] : []),
        ...(appointments.some((r) => r.saved) ? ["appointments"] : []),
      ];
      await setActivatedComponents(programmeId, { components: activatedComponents });

      updateDraft({ medications, activities, vitals, appointments, activatedComponents });
      onNext();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : (err as Error).message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="step">
      <h2>Care plan</h2>
      <p className="step-hint">
        Add whatever applies to this patient. An empty section is fine — it's just not part of
        the plan.
      </p>

      <MedicationsList
        rows={draft.medications}
        onChange={(medications) => updateDraft({ medications })}
      />

      {ACTIVITY_SECTIONS.map(({ kind, label, placeholder }) => (
        <ActivityList
          key={kind}
          label={label}
          notesPlaceholder={placeholder}
          rows={draft.activities[kind]}
          onChange={(rows) => updateDraft({ activities: { ...draft.activities, [kind]: rows } })}
        />
      ))}

      <VitalsList rows={draft.vitals} onChange={(vitals) => updateDraft({ vitals })} />

      <AppointmentsList
        rows={draft.appointments}
        onChange={(appointments) => updateDraft({ appointments })}
      />

      <ErrorBanner message={error} />

      <div className="step-actions">
        <button type="button" onClick={onBack}>
          Back
        </button>
        <button type="button" onClick={handleSave} disabled={submitting}>
          {submitting ? "Saving…" : "Save & continue: Caregiver"}
        </button>
      </div>
    </section>
  );
}
