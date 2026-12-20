import { useState } from "react";

import { ActingAsPicker } from "./dashboard/ActingAsPicker";
import { DeclineReviewPage } from "./dashboard/DeclineReviewPage";
import { PatientDetailPage } from "./dashboard/PatientDetailPage";
import { PatientListPage } from "./dashboard/PatientListPage";
import { PriorityListPage } from "./dashboard/PriorityListPage";
import { OnboardingWizard } from "./onboarding/OnboardingWizard";
import { RulesPage } from "./rules/RulesPage";

type View =
  | { kind: "onboarding" }
  | { kind: "patients" }
  | { kind: "priority" }
  | { kind: "decline-review" }
  | { kind: "rules" }
  | { kind: "patient"; id: string };

type ListView = "patients" | "priority" | "decline-review";

/**
 * Care-team dashboard shell. Patient onboarding, the patient list, priority
 * ranking, consolidated patient view and alert actioning are all built here
 * (Phase 4). No router yet — see providers.tsx — so this is a plain
 * view-union toggle; deep-linkable URLs are a deliberate, accepted trade-off
 * for now (plan §4).
 */
export function App() {
  const [view, setView] = useState<View>({ kind: "onboarding" });
  // Which list a patient's detail view should return to on "back" — whichever
  // list the row was actually clicked from (plan §4: "keep it simple").
  const [returnTo, setReturnTo] = useState<ListView>("patients");

  const openPatient = (id: string, from: ListView) => {
    setReturnTo(from);
    setView({ kind: "patient", id });
  };

  return (
    <main>
      <h1>Care Companion</h1>
      <ActingAsPicker />
      <nav className="tabs">
        <button
          type="button"
          disabled={view.kind === "onboarding"}
          onClick={() => setView({ kind: "onboarding" })}
        >
          Onboarding
        </button>
        <button
          type="button"
          disabled={view.kind === "patients"}
          onClick={() => setView({ kind: "patients" })}
        >
          Patients
        </button>
        <button
          type="button"
          disabled={view.kind === "priority"}
          onClick={() => setView({ kind: "priority" })}
        >
          Priority
        </button>
        <button
          type="button"
          disabled={view.kind === "decline-review"}
          onClick={() => setView({ kind: "decline-review" })}
        >
          Decline review
        </button>
        <button
          type="button"
          disabled={view.kind === "rules"}
          onClick={() => setView({ kind: "rules" })}
        >
          Rules
        </button>
      </nav>
      {view.kind === "onboarding" && <OnboardingWizard />}
      {view.kind === "rules" && <RulesPage />}
      {view.kind === "patients" && (
        <PatientListPage onSelectPatient={(id) => openPatient(id, "patients")} />
      )}
      {view.kind === "priority" && (
        <PriorityListPage onSelectPatient={(id) => openPatient(id, "priority")} />
      )}
      {view.kind === "decline-review" && (
        <DeclineReviewPage onSelectPatient={(id) => openPatient(id, "decline-review")} />
      )}
      {view.kind === "patient" && (
        <PatientDetailPage patientId={view.id} onBack={() => setView({ kind: returnTo })} />
      )}
    </main>
  );
}
