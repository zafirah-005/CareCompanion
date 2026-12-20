import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { AppProviders } from "./providers";

describe("App", () => {
  beforeEach(() => {
    // OnboardingWizard's first step loads the facility list on mount.
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(JSON.stringify([]), { status: 200 })),
    );
  });

  it("renders the dashboard shell inside the providers", () => {
    render(
      <AppProviders>
        <App />
      </AppProviders>,
    );

    expect(screen.getByRole("heading", { name: /care companion/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /patient details/i })).toBeInTheDocument();
  });
});
