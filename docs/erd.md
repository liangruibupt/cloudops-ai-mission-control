# Entity relationship diagram

Derived from `app.persistence.models` and SQLAlchemy `Base.metadata`; names are
database column names. Types are simplified SQLAlchemy types; constraints,
indexes, enum values, nullability and composite tenant foreign keys are not
fully represented here. The foreign-key edges show references, not a guarantee
that all referenced rows share a tenant. Alembic's version table is not an
application model. See [tenancy](adr/0005-tenancy.md) and
[architecture](architecture.md).

```mermaid
erDiagram
    tenants {
        int id PK
        string name
    }
    users {
        int id PK
        int tenant_id FK
        string role
        string external_id
        boolean auth_disabled
    }
    cloud_accounts {
        int id PK
        int tenant_id FK
        string provider
    }
    resources {
        int id PK
        int tenant_id FK
        int cloud_account_id FK
        string provider
        string resource_type
        string region
        string state
        json tags
        datetime last_synced_at
    }
    resource_relationships {
        int tenant_id FK
        int resource_id PK,FK
        int related_resource_id PK,FK
        string relationship_type
    }
    cost_records {
        int id PK
        int tenant_id FK
        int resource_id FK
        int cloud_account_id FK
        int resource_group_id FK
        string provider
        date date
        decimal amount
        string currency
        boolean is_simulated
    }
    activity_events {
        int id PK
        int tenant_id FK
        int resource_id FK
        string correlation_id
        string caller
        string operation
        datetime timestamp
        json payload
    }
    metric_samples {
        int id PK
        int tenant_id FK
        int resource_id FK
        string metric_name
        datetime timestamp
        float value
    }
    incidents {
        int id PK
        int tenant_id FK
        string severity
        string status
        datetime detected_at
        string summary
        string root_cause_hypothesis
        string hypothesis_confidence
        string recommended_remediation
        boolean is_synthetic
    }
    incident_resources {
        int tenant_id FK
        int incident_id PK,FK
        int resource_id PK,FK
    }
    incident_events {
        int tenant_id FK
        int incident_id PK,FK
        int event_id PK,FK
    }
    investigation_notes {
        int id PK
        int tenant_id FK
        int incident_id FK
        string author
        datetime timestamp
        string text
    }
    evidence_items {
        int id PK
        int tenant_id FK
        int incident_id FK
        string kind
        int activity_event_id FK
        int metric_sample_id FK
        string description
    }
    investigations {
        int id PK
        int tenant_id FK
        int created_by FK
        string question
        int incident_id FK
        string status
        int progress
        json result
        string error
        string provider
        datetime created_at
        datetime started_at
        datetime finished_at
        datetime heartbeat_at
        boolean cancel_requested
    }
    investigation_steps {
        int id PK
        int tenant_id FK
        int investigation_id FK
        int sequence
        string kind
        string tool_name
        json arguments
        string result_summary
        json cited_evidence_ids
        datetime created_at
    }
    approval_requests {
        int id PK
        int tenant_id FK
        int requester_user_id FK
        string source
        int investigation_id FK
        int investigation_note_id FK
        string operation
        int target_resource_id FK
        json params
        json change_preview
        string status
        datetime expires_at
        int decided_by_user_id FK
        datetime decided_at
        string decision_comment
        string idempotency_key
        datetime created_at
        datetime updated_at
    }
    automation_executions {
        int id PK
        int tenant_id FK
        int approval_request_id FK
        int attempt
        string status
        datetime started_at
        datetime finished_at
        string error
        json result
        string compensation_status
        json compensation_result
        string idempotency_key
    }
    audit_log {
        int id PK
        int tenant_id FK
        int actor_user_id FK
        string event_type
        string action
        string resource_type
        string resource_id
        string outcome
        json details
        string ip
        datetime created_at
    }
    tenants ||--o{ users : owns
    tenants ||--o{ cloud_accounts : owns
    tenants ||--o{ resources : owns
    tenants ||--o{ resource_relationships : owns
    tenants ||--o{ cost_records : owns
    tenants ||--o{ activity_events : owns
    tenants ||--o{ metric_samples : owns
    tenants ||--o{ incidents : owns
    tenants ||--o{ incident_resources : owns
    tenants ||--o{ incident_events : owns
    tenants ||--o{ investigation_notes : owns
    tenants ||--o{ evidence_items : owns
    tenants ||--o{ investigations : owns
    tenants ||--o{ investigation_steps : owns
    tenants ||--o{ approval_requests : owns
    tenants ||--o{ automation_executions : owns
    tenants ||--o{ audit_log : owns
    cloud_accounts ||--o{ resources : contains
    cloud_accounts ||--o{ cost_records : billed
    resources ||--o{ resource_relationships : source
    resources ||--o{ resource_relationships : target
    resources o|--o{ cost_records : resource
    resources o|--o{ cost_records : group
    resources ||--o{ activity_events : records
    resources ||--o{ metric_samples : records
    resources ||--o{ incident_resources : links
    incidents ||--o{ incident_resources : links
    incidents ||--o{ incident_events : links
    activity_events ||--o{ incident_events : links
    incidents ||--o{ investigation_notes : has
    incidents ||--o{ evidence_items : has
    activity_events o|--o{ evidence_items : cites
    metric_samples o|--o{ evidence_items : cites
    users ||--o{ investigations : creates
    incidents o|--o{ investigations : concerns
    investigations ||--o{ investigation_steps : contains
    users ||--o{ approval_requests : requests
    users o|--o{ approval_requests : decides
    investigations o|--o{ approval_requests : source
    investigation_notes o|--o{ approval_requests : source
    resources o|--o{ approval_requests : target
    approval_requests ||--o{ automation_executions : attempts
    users o|--o{ audit_log : actor
```
