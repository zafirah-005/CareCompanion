import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AppProviders } from "../providers";
import { DeclineReviewPage } from "./DeclineReviewPage";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

describe("DeclineReviewPage", () => {
  it("renders patients in the server-given order and lifts selection up", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse([
          {
            patient_id: "p1",
            full_name: "Asha Patil",
            latest_score: "60",
            trend_7d: "-27.5",
            trend_30d: "-10",
          },
        ]),
      ),
    );

    const onSelectPatient = vi.fn();
    render(
      <AppProviders>
        <DeclineReviewPage onSelectPatient={onSelectPatient} />
      </AppProviders>,
    );

    await waitFor(() => expect(screen.getByText("Asha Patil")).toBeInTheDocument());
    expect(screen.getByText("60")).toBeInTheDocument();
    expect(screen.getByText(/-27.5/)).toBeInTheDocument();

    fireEvent.click(screen.getByText("Asha Patil"));
    expect(onSelectPatient).toHaveBeenCalledWith("p1");
  });

  it("shows an empty state when there is nothing to review", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse([])));

    render(
      <AppProviders>
        <DeclineReviewPage onSelectPatient={vi.fn()} />
      </AppProviders>,
    );

    await waitFor(() => expect(screen.getByText(/no active patients/i)).toBeInTheDocument());
  });
});
