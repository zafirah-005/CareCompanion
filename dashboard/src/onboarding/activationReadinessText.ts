import type { ActivationReadiness } from "../api/types";
import { CARE_PLAN_COMPONENT_LABELS, CONSENT_PURPOSE_LABELS } from "./constants";

/**
 * Translates ActivationReadiness (services/activation.py::check_activation_readiness,
 * ON-06) into sentences a nurse can act on without knowing requirement codes.
 * Pure function — same input always produces the same output, easy to test
 * exhaustively without a server.
 */
export function describeBlockingReasons(readiness: ActivationReadiness): string[] {
  const reasons: string[] = [];

  if (!readiness.has_activated_components) {
    reasons.push(
      "No care plan has been added yet — add at least one medication, activity, vitals check, or appointment.",
    );
  }

  for (const kind of readiness.missing_care_plan_components) {
    const label = CARE_PLAN_COMPONENT_LABELS[kind] ?? kind;
    reasons.push(`${label} was marked as part of the plan, but no details have been entered for it yet.`);
  }

  if (!readiness.contact_number_complete) {
    reasons.push("The patient's phone number is missing or not in a valid format.");
  }

  for (const purpose of readiness.missing_consent_purposes) {
    const label = CONSENT_PURPOSE_LABELS[purpose] ?? purpose;
    reasons.push(`${label} has not been granted yet.`);
  }

  return reasons;
}
