import { describe, expect, it } from "vitest";

import type { ActivationReadiness } from "../api/types";
import { describeBlockingReasons } from "./activationReadinessText";

const READY: ActivationReadiness = {
  ready: true,
  has_activated_components: true,
  missing_care_plan_components: [],
  contact_number_complete: true,
  missing_consent_purposes: [],
};

describe("describeBlockingReasons", () => {
  it("returns nothing when the programme is ready", () => {
    expect(describeBlockingReasons(READY)).toEqual([]);
  });

  it("explains a missing care plan in plain language, not a code", () => {
    const reasons = describeBlockingReasons({
      ...READY,
      ready: false,
      has_activated_components: false,
    });

    expect(reasons).toEqual([
      "No care plan has been added yet — add at least one medication, activity, vitals check, or appointment.",
    ]);
  });

  it("names each activated-but-empty component by its plain-language label", () => {
    const reasons = describeBlockingReasons({
      ...READY,
      ready: false,
      missing_care_plan_components: ["medication", "vitals"],
    });

    expect(reasons).toEqual([
      "Medications was marked as part of the plan, but no details have been entered for it yet.",
      "Vitals to monitor was marked as part of the plan, but no details have been entered for it yet.",
    ]);
  });

  it("falls back to the raw kind if a component has no known label", () => {
    const reasons = describeBlockingReasons({
      ...READY,
      ready: false,
      missing_care_plan_components: ["unknown_kind"],
    });

    expect(reasons).toEqual([
      "unknown_kind was marked as part of the plan, but no details have been entered for it yet.",
    ]);
  });

  it("explains an incomplete contact number in plain language", () => {
    const reasons = describeBlockingReasons({
      ...READY,
      ready: false,
      contact_number_complete: false,
    });

    expect(reasons).toEqual(["The patient's phone number is missing or not in a valid format."]);
  });

  it("names each missing consent purpose by its plain-language label", () => {
    const reasons = describeBlockingReasons({
      ...READY,
      ready: false,
      missing_consent_purposes: ["voice_contact", "caregiver_disclosure"],
    });

    expect(reasons).toEqual([
      "Permission to call the patient has not been granted yet.",
      "Permission to share updates with the caregiver has not been granted yet.",
    ]);
  });

  it("combines every reason when several things are missing at once", () => {
    const reasons = describeBlockingReasons({
      ready: false,
      has_activated_components: false,
      missing_care_plan_components: [],
      contact_number_complete: false,
      missing_consent_purposes: ["data_processing"],
    });

    expect(reasons).toEqual([
      "No care plan has been added yet — add at least one medication, activity, vitals check, or appointment.",
      "The patient's phone number is missing or not in a valid format.",
      "Permission to process the patient's health information has not been granted yet.",
    ]);
  });
});
