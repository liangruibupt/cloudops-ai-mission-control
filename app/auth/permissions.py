from app.persistence.models import Role

PERMISSIONS = {
    "read": frozenset({Role.viewer, Role.operator, Role.admin}),
    "incidents_write": frozenset({Role.operator, Role.admin}),
    "investigation_start": frozenset({Role.operator, Role.admin}),
    "approval_request": frozenset({Role.operator, Role.admin}),
    "approval_decide": frozenset({Role.admin}),
    "automation_read": frozenset({Role.viewer, Role.operator, Role.admin}),
    "audit_read": frozenset({Role.admin}),
}
