# Accessibility checks

WCAG 2.2 AA is a target, not a claim of conformance. Automated checks cannot
establish conformance or replace testing with assistive technology.

## What was checked

- Component tests run axe on the dashboard, resource list and detail, incident
  list and workspace, approvals, automation, audit logs, and cost views in light
  and dark themes. They also check the open search results, notification center,
  AI panel, and approval decision controls. The tests use mocked responses and
  charts; jsdom does not verify visual contrast or layout.
- Existing component tests exercise loading, empty, error, and permission-denied
  states, as well as keyboard search and navigation interactions.
- A browser spot check with the backend unavailable confirmed that the dashboard
  skip link receives keyboard focus and moves it to the main landmark, the theme
  toggle changes theme, and the dashboard error view fits a 320 CSS-pixel viewport.

## Bounded manual checklist

With representative data and both an authorized and restricted account:

- [ ] Keyboard only: traverse dashboard, resources and resource detail,
  incidents and incident workspace, approvals, automation, audit logs, and cost.
  Exercise skip link, collapsed navigation, search arrows/Enter/Escape,
  notifications, AI panel, filters, pagination, retries, and approval controls.
- [ ] Check focus is visible and follows a logical order, including after opening
  and closing panels and after navigation.
- [ ] At 200% browser zoom, check reflow and access to controls and chart data
  on those pages; check narrow screens and horizontally scrolling tables.
- [ ] Measure text, focus indicators, and control contrast in light and dark
  themes, including badges, disabled states, charts, and overlays.
- [ ] With a screen reader, spot-check landmarks, headings, labels, search
  results, status/error announcements, chart alternatives, and approval actions
  on the named pages.

## Limits and known gaps

The full checklist, 200% zoom, measured contrast, and screen-reader checks have
not been completed. The browser spot check used an unavailable backend, so it
did not exercise live data, permissions, streaming, or real chart rendering.
AI Agent and Settings now have screens (see
[Compose acceptance tests](../web/e2e/compose/stack.spec.ts)), but those
screens have not completed this manual checklist. Further manual testing may
reveal additional issues.
