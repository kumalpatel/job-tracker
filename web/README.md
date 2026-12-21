# Job Tracker dashboard

The Next.js dashboard for Job Tracker. How to install, run and use it is in the [README at the root of the repo](../README.md).

```bash
npm run dev          # http://127.0.0.1:3000
npm test             # Vitest
npm run test:e2e     # Playwright, Chromium: scroll and focus stay put (builds to .next-e2e, port 3217)
npm run lint && npm run typecheck
npm run screenshots  # every page, light and dark, 1440px and 390px
```

Set `JOB_TRACKER_DB` to point it at another database file (the tests do).
