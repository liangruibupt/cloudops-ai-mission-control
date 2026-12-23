# Incident API

All endpoints require authentication. Viewers can read; operators and admins
can also write. Incidents and linked records are restricted to the caller's
tenant. Missing or cross-tenant incidents and resources return 404.

* `GET /api/v1/incidents` lists incidents. Optional filters: `severity`,
  `status`, `resource_id`, and inclusive detection-time `start` and `end`.
  `page` (1-based), `page_size` (1–100), and `sort` control pagination and
  ordering. Sort fields are `id`, `severity`, `status`, and `detected_at`;
  prefix with `-` for descending. Default is `-detected_at`.
* `GET /api/v1/incidents/{id}` returns resources, chronological timeline,
  related events, evidence, notes, a separate tentative hypothesis and its
  confidence, and recommended remediation.
* `POST /api/v1/incidents` accepts `severity`, `status`, `detected_at`,
  `summary`, optional `resource_ids`, and optional boolean `synthetic` (default
  false). Severity and status are nonempty strings.
* `POST /api/v1/incidents/{id}/notes` accepts `{"text": "..."}`. The
  authenticated user and current timestamp are recorded.
* `PATCH /api/v1/incidents/{id}/status` accepts `{"status": "..."}`.
* `POST /api/v1/incidents/{id}/investigate` accepts `resource_id` and `when`
  and runs the synchronous Azure VM deallocation investigation. It commits the
  result to the incident and returns its timeline, tentative hypothesis,
  missing evidence, next steps and confidence. See
  [investigation-engine.md](investigation-engine.md) for the engine's scope and
  repeat-run behavior.

Incident and investigation responses include a boolean `synthetic` label.
Timestamps without a timezone are treated as UTC. Invalid inputs return 422.
