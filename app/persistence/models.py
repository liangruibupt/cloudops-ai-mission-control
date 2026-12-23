from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import (
    DDL,
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    event,
    false,
    func,
    true,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.persistence.base import Base


class Role(str, Enum):
    viewer = "viewer"
    operator = "operator"
    admin = "admin"


class Provider(str, Enum):
    azure = "azure"
    aws = "aws"


class ApprovalSource(str, Enum):
    user = "user"
    agent = "agent"


class ApprovalOperation(str, Enum):
    start_vm = "start_vm"
    stop_vm = "stop_vm"
    restart_vm = "restart_vm"
    create_incident = "create_incident"
    add_tag = "add_tag"
    generate_report = "generate_report"


class ApprovalStatus(str, Enum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    expired = "expired"
    executing = "executing"
    succeeded = "succeeded"
    failed = "failed"
    compensated = "compensated"


def enum_type(enum_class: type[Enum]) -> SAEnum:
    return SAEnum(
        enum_class,
        native_enum=False,
        create_constraint=True,
        validate_strings=True,
        values_callable=lambda members: [member.value for member in members],
    )


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))

    users: Mapped[list["User"]] = relationship(back_populates="tenant")
    cloud_accounts: Mapped[list["CloudAccount"]] = relationship(back_populates="tenant")
    resources: Mapped[list["Resource"]] = relationship(back_populates="tenant")
    activity_events: Mapped[list["ActivityEvent"]] = relationship(back_populates="tenant")
    metric_samples: Mapped[list["MetricSample"]] = relationship(back_populates="tenant")
    incidents: Mapped[list["Incident"]] = relationship(back_populates="tenant")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (Index("uq_users_tenant_external_id", "tenant_id", "external_id", unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    role: Mapped[Role] = mapped_column(enum_type(Role))
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    auth_disabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    tenant: Mapped["Tenant"] = relationship(back_populates="users")


class CloudAccount(Base):
    __tablename__ = "cloud_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    provider: Mapped[Provider] = mapped_column(enum_type(Provider))

    tenant: Mapped["Tenant"] = relationship(back_populates="cloud_accounts")
    resources: Mapped[list["Resource"]] = relationship(back_populates="cloud_account")


class Resource(Base):
    __tablename__ = "resources"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    cloud_account_id: Mapped[int] = mapped_column(ForeignKey("cloud_accounts.id"))
    provider: Mapped[Provider] = mapped_column(enum_type(Provider))
    resource_type: Mapped[str] = mapped_column(String(255))
    region: Mapped[str] = mapped_column(String(255))
    state: Mapped[str] = mapped_column(String(255))
    tags: Mapped[dict] = mapped_column(JSON, default=dict)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    tenant: Mapped["Tenant"] = relationship(back_populates="resources")
    cloud_account: Mapped["CloudAccount"] = relationship(back_populates="resources")
    activity_events: Mapped[list["ActivityEvent"]] = relationship(back_populates="resource")
    metric_samples: Mapped[list["MetricSample"]] = relationship(back_populates="resource")
    incident_links: Mapped[list["IncidentResource"]] = relationship(back_populates="resource")


class ResourceRelationship(Base):
    __tablename__ = "resource_relationships"

    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    resource_id: Mapped[int] = mapped_column(ForeignKey("resources.id"), primary_key=True)
    related_resource_id: Mapped[int] = mapped_column(
        ForeignKey("resources.id"), primary_key=True
    )
    relationship_type: Mapped[str] = mapped_column(String(255))


class CostRecord(Base):
    __tablename__ = "cost_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    resource_id: Mapped[int | None] = mapped_column(ForeignKey("resources.id"))
    cloud_account_id: Mapped[int] = mapped_column(ForeignKey("cloud_accounts.id"))
    resource_group_id: Mapped[int | None] = mapped_column(ForeignKey("resources.id"))
    provider: Mapped[Provider] = mapped_column(enum_type(Provider))
    date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3))
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())


class ActivityEvent(Base):
    __tablename__ = "activity_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    resource_id: Mapped[int] = mapped_column(ForeignKey("resources.id"))
    correlation_id: Mapped[str] = mapped_column(String(255))
    caller: Mapped[str] = mapped_column(String(255))
    operation: Mapped[str] = mapped_column(String(255))
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)

    tenant: Mapped["Tenant"] = relationship(back_populates="activity_events")
    resource: Mapped["Resource"] = relationship(back_populates="activity_events")


class MetricSample(Base):
    __tablename__ = "metric_samples"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    resource_id: Mapped[int] = mapped_column(ForeignKey("resources.id"))
    metric_name: Mapped[str] = mapped_column(String(255))
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    value: Mapped[float] = mapped_column(Float)

    tenant: Mapped["Tenant"] = relationship(back_populates="metric_samples")
    resource: Mapped["Resource"] = relationship(back_populates="metric_samples")


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    severity: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(255))
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    summary: Mapped[str] = mapped_column(String)
    root_cause_hypothesis: Mapped[str | None] = mapped_column(String)
    hypothesis_confidence: Mapped[str | None] = mapped_column(String(255))
    recommended_remediation: Mapped[str | None] = mapped_column(String)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    tenant: Mapped["Tenant"] = relationship(back_populates="incidents")
    resource_links: Mapped[list["IncidentResource"]] = relationship(back_populates="incident")
    event_links: Mapped[list["IncidentEvent"]] = relationship(back_populates="incident")
    notes: Mapped[list["InvestigationNote"]] = relationship(back_populates="incident")
    evidence: Mapped[list["EvidenceItem"]] = relationship(back_populates="incident")


class IncidentResource(Base):
    __tablename__ = "incident_resources"

    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id"), primary_key=True)
    resource_id: Mapped[int] = mapped_column(ForeignKey("resources.id"), primary_key=True)

    tenant: Mapped["Tenant"] = relationship()
    incident: Mapped["Incident"] = relationship(back_populates="resource_links")
    resource: Mapped["Resource"] = relationship(back_populates="incident_links")


class IncidentEvent(Base):
    __tablename__ = "incident_events"

    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id"), primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("activity_events.id"), primary_key=True)

    tenant: Mapped["Tenant"] = relationship()
    incident: Mapped["Incident"] = relationship(back_populates="event_links")
    event: Mapped["ActivityEvent"] = relationship()


class InvestigationNote(Base):
    __tablename__ = "investigation_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id"))
    author: Mapped[str] = mapped_column(String(255))
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    text: Mapped[str] = mapped_column(String)

    tenant: Mapped["Tenant"] = relationship()
    incident: Mapped["Incident"] = relationship(back_populates="notes")


class EvidenceItem(Base):
    __tablename__ = "evidence_items"
    __table_args__ = (
        CheckConstraint(
            "(kind = 'observation' AND activity_event_id IS NOT NULL "
            "AND metric_sample_id IS NULL) OR "
            "(kind = 'metric' AND metric_sample_id IS NOT NULL "
            "AND activity_event_id IS NULL)",
            name="ck_evidence_items_kind_reference",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id"))
    kind: Mapped[str] = mapped_column(String(20))
    activity_event_id: Mapped[int | None] = mapped_column(ForeignKey("activity_events.id"))
    metric_sample_id: Mapped[int | None] = mapped_column(ForeignKey("metric_samples.id"))
    description: Mapped[str] = mapped_column(String)

    tenant: Mapped["Tenant"] = relationship()
    incident: Mapped["Incident"] = relationship(back_populates="evidence")
    activity_event: Mapped["ActivityEvent | None"] = relationship()
    metric_sample: Mapped["MetricSample | None"] = relationship()


class Investigation(Base):
    __tablename__ = "investigations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'cancelled', "
            "'timed_out', 'interrupted')",
            name="ck_investigations_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    question: Mapped[str] = mapped_column(String)
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id"))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    progress: Mapped[int] = mapped_column(default=0)
    result: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(String)
    provider: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class InvestigationStep(Base):
    __tablename__ = "investigation_steps"
    __table_args__ = (UniqueConstraint("investigation_id", "sequence"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    investigation_id: Mapped[int] = mapped_column(ForeignKey("investigations.id"), index=True)
    sequence: Mapped[int] = mapped_column()
    kind: Mapped[str] = mapped_column(String(50))
    tool_name: Mapped[str] = mapped_column(String(255))
    arguments: Mapped[dict] = mapped_column(JSON)
    result_summary: Mapped[str] = mapped_column(String)
    cited_evidence_ids: Mapped[list[str]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key"),
        ForeignKeyConstraint(["tenant_id", "requester_user_id"], ["users.tenant_id", "users.id"]),
        ForeignKeyConstraint(["tenant_id", "decided_by_user_id"], ["users.tenant_id", "users.id"]),
        ForeignKeyConstraint(
            ["tenant_id", "investigation_id"], ["investigations.tenant_id", "investigations.id"]
        ),
        ForeignKeyConstraint(
            ["tenant_id", "investigation_note_id"],
            ["investigation_notes.tenant_id", "investigation_notes.id"],
        ),
        ForeignKeyConstraint(
            ["tenant_id", "target_resource_id"], ["resources.tenant_id", "resources.id"]
        ),
        Index("ux_approval_requests_tenant_id_id", "tenant_id", "id", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    requester_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    source: Mapped[ApprovalSource] = mapped_column(enum_type(ApprovalSource))
    investigation_id: Mapped[int | None] = mapped_column(ForeignKey("investigations.id"))
    investigation_note_id: Mapped[int | None] = mapped_column(
        ForeignKey("investigation_notes.id"), unique=True
    )
    operation: Mapped[ApprovalOperation] = mapped_column(enum_type(ApprovalOperation))
    target_resource_id: Mapped[int | None] = mapped_column(ForeignKey("resources.id"))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    change_preview: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[ApprovalStatus] = mapped_column(enum_type(ApprovalStatus), default=ApprovalStatus.pending)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_comment: Mapped[str | None] = mapped_column(String)
    idempotency_key: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AutomationExecution(Base):
    __tablename__ = "automation_executions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "approval_request_id", "idempotency_key"),
        ForeignKeyConstraint(
            ["tenant_id", "approval_request_id"],
            ["approval_requests.tenant_id", "approval_requests.id"],
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    approval_request_id: Mapped[int] = mapped_column(ForeignKey("approval_requests.id"))
    attempt: Mapped[int] = mapped_column()
    status: Mapped[str] = mapped_column(String(50))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String)
    result: Mapped[dict | None] = mapped_column(JSON)
    compensation_status: Mapped[str | None] = mapped_column(String(50))
    compensation_result: Mapped[dict | None] = mapped_column(JSON)
    idempotency_key: Mapped[str] = mapped_column(String(255))


class AuditLog(Base):
    __tablename__ = "audit_log"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "actor_user_id"], ["users.tenant_id", "users.id"]),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    event_type: Mapped[str] = mapped_column(String(255))
    action: Mapped[str] = mapped_column(String(255))
    resource_type: Mapped[str] = mapped_column(String(255))
    resource_id: Mapped[str] = mapped_column(String(255))
    outcome: Mapped[str] = mapped_column(String(255))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    ip: Mapped[str | None] = mapped_column(String(45))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


for model in (User, Resource, Investigation, InvestigationNote):
    Index(f"ux_{model.__tablename__}_tenant_id_id", model.tenant_id, model.id, unique=True)


for operation in ("UPDATE", "DELETE"):
    event.listen(
        AuditLog.__table__,
        "after_create",
        DDL(
            f"CREATE TRIGGER audit_log_no_{operation.lower()} BEFORE {operation} ON audit_log "
            "BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END"
        ).execute_if(dialect="sqlite"),
    )

event.listen(
    AuditLog.__table__,
    "after_create",
    DDL(
        "CREATE FUNCTION audit_log_append_only() RETURNS trigger AS $$ "
        "BEGIN RAISE EXCEPTION 'audit_log is append-only'; END; $$ LANGUAGE plpgsql"
    ).execute_if(dialect="postgresql"),
)
event.listen(
    AuditLog.__table__,
    "after_create",
    DDL(
        "CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log "
        "FOR EACH ROW EXECUTE FUNCTION audit_log_append_only()"
    ).execute_if(dialect="postgresql"),
)
event.listen(
    AuditLog.__table__,
    "after_drop",
    DDL("DROP FUNCTION audit_log_append_only()").execute_if(dialect="postgresql"),
)
