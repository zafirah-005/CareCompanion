# Dashboard

Care-team dashboard SPA — React + Vite + TypeScript + TanStack Query.

This is the Phase 1 scaffold: a shell component, the provider tree, one passing
test. The actual dashboard (patient list, priority ranking, consolidated patient
view, alert actioning, RBAC) is built in Phase 4 — see `docs/phases.md`.

## Commands

```bash
npm install        # once
npm run dev        # Vite dev server
npm run lint       # eslint (flat config)
npm run typecheck  # tsc -b, no emit
npm run test       # vitest (jsdom + testing-library)
npm run build      # tsc -b && vite build
```

CI runs `lint`, `typecheck`, `test` and `build` on every push and PR.
