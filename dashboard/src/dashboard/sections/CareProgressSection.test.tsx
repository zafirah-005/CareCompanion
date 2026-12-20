import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AppProviders } from "../../providers";
import { CareProgressSection } from "./CareProgressSection";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

describe("CareProgressSection", () => {
  it("renders the trend numbers and the daily recovery journey verbatim", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse({
          daily: [
            { on_date: "2026-09-08", score: "60", components: {}, weights_used: {}, computed_at: "2026-09-08T00:00:00Z" },
            { on_date: "2026-09-09", score: "90", components: {}, weights_used: {}, computed_at: "2026-09-09T00:00:00Z" },
          ],
          latest_score: "95",
          trend_7d: "27.5",
          trend_30d: "27.5",
        }),
      ),
    );

    render(
      <AppProviders>
        <CareProgressSection patientId="p1" />
      </AppProviders>,
    );

    await waitFor(() => expect(screen.getByText("95")).toBeInTheDocument());
    expect(screen.getAllByText(/27.5/)).toHaveLength(2);
    expect(screen.getByText("60")).toBeInTheDocument();
    expect(screen.getByText("90")).toBeInTheDocument();
  });

  it("shows an empty state when nothing has been materialised yet", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse({ daily: [], latest_score: null, trend_7d: null, trend_30d: null }),
      ),
    );

    render(
      <AppProviders>
        <CareProgressSection patientId="p1" />
      </AppProviders>,
    );

    await waitFor(() =>
      expect(screen.getByText(/no care progress score/i)).toBeInTheDocument(),
    );
  });
});
