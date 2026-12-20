import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AppProviders } from "../providers";
import { RuleEditor } from "./RuleEditor";

const CATALOG = {
  entries: [
    {
      path: "vitals.spo2.latest_value",
      label: "spo2: latest value",
      value_kind: "number",
      group: "vitals",
      available: true,
    },
  ],
};

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

describe("RuleEditor", () => {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  let postedBody: any;

  beforeEach(() => {
    postedBody = undefined;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.endsWith("/rules/fact-catalog")) {
          return jsonResponse(CATALOG);
        }
        if (url.endsWith("/rules/versions") && init?.method === "POST") {
          postedBody = JSON.parse(String(init.body));
          return jsonResponse(
            {
              id: "rv-1",
              rule_key: postedBody.rule_key,
              version: 1,
              scope_kind: postedBody.scope_kind,
              scope_ref: postedBody.scope_ref ?? null,
              condition: {},
              severity: postedBody.severity,
              sla_minutes: postedBody.sla_minutes,
              pathway: postedBody.pathway,
              hot: postedBody.hot,
              emergency_content_key: postedBody.emergency_content_key ?? null,
              authored_by_user_id: null,
              effective_from: "2026-01-01T00:00:00Z",
              created_at: "2026-01-01T00:00:00Z",
            },
            201,
          );
        }
        return jsonResponse([]);
      }),
    );
  });

  it("submits a flat ConditionSet, never a nested condition tree, for a new rule", async () => {
    const onSaved = vi.fn();
    render(
      <AppProviders>
        <RuleEditor onSaved={onSaved} />
      </AppProviders>,
    );

    await screen.findByLabelText(/rule key/i);

    fireEvent.change(screen.getByLabelText(/rule key/i), {
      target: { value: "spo2-drop" },
    });
    fireEvent.change(screen.getByLabelText("Operator"), { target: { value: "lt" } });
    fireEvent.change(screen.getByLabelText("Value"), { target: { value: "92" } });
    fireEvent.change(screen.getByLabelText(/sla \(minutes\)/i), { target: { value: "30" } });
    fireEvent.click(screen.getByLabelText(/caregiver/i));

    fireEvent.click(screen.getByRole("button", { name: /create rule/i }));

    await waitFor(() => expect(onSaved).toHaveBeenCalledWith("spo2-drop"));

    expect(postedBody).toMatchObject({
      rule_key: "spo2-drop",
      scope_kind: "global",
      conditions: {
        join: "all_of",
        rows: [{ fact: "vitals.spo2.latest_value", op: "lt", value: 92, negate: false }],
      },
      severity: "medium",
      sla_minutes: 30,
      pathway: ["caregiver"],
      hot: false,
    });
  });

  it("requires an emergency content key when the rule is marked hot", async () => {
    render(
      <AppProviders>
        <RuleEditor onSaved={vi.fn()} />
      </AppProviders>,
    );

    await screen.findByLabelText(/rule key/i);

    fireEvent.change(screen.getByLabelText(/rule key/i), { target: { value: "x" } });
    fireEvent.change(screen.getByLabelText("Value"), { target: { value: "92" } });
    fireEvent.click(screen.getByLabelText(/caregiver/i));
    fireEvent.click(screen.getByLabelText(/check this mid-call/i));

    expect(screen.getByRole("button", { name: /create rule/i })).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/emergency content key/i), {
      target: { value: "emergency-breathlessness" },
    });

    expect(screen.getByRole("button", { name: /create rule/i })).not.toBeDisabled();
  });
});
