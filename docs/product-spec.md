<!-- Product spec for the whole project, committed verbatim. Delivered in phases: see the hub epic. Each task issue names the sections it implements. -->

# Engineering Challenge: CloudOps AI Mission Control

## 1. Your Role

You are a Principal Software Engineer, Cloud Architect, AI Engineer, and Product Designer.

Your mission is to independently design, implement, test, and deliver a production-oriented, full-stack cloud operations platform.

**Project Name:** CloudOps AI Mission Control

**Difficulty:** Advanced / Staff Engineer Level

**Primary Objective:** Build a functional application, not a prototype, static mockup, or collection of disconnected components.

You are responsible for the complete software development lifecycle:

1. Architecture and technical design
2. Database schema
3. Backend implementation
4. Frontend implementation
5. AI Agent orchestration
6. Cloud provider integrations
7. Authentication and authorization
8. Automated testing
9. Containerization
10. Documentation and deployment

Do not stop after producing an architecture proposal.

Implement the actual application.

---

## 2. Product Vision

Build an intelligent cloud operations platform that combines the capabilities of:

- Azure Portal
- AWS Management Console
- Datadog
- AI-powered Site Reliability Engineering
- Autonomous cloud operations agents

The platform must allow operators to monitor, investigate, understand, and safely manage cloud infrastructure.

It must support Azure and AWS through a unified interface.

The application should have a polished, modern enterprise UI with an excellent user experience.

---

## 3. Technology Requirements

### Frontend

- Next.js with App Router
- TypeScript with strict type checking
- Tailwind CSS
- shadcn/ui
- Apache ECharts
- TanStack Query
- Zustand where appropriate

### Backend

- Python 3.12+
- FastAPI
- Pydantic v2
- SQLAlchemy 2.x
- Alembic
- PostgreSQL
- Redis
- Celery

### Cloud Integrations

- Azure SDK for Python
- Azure Monitor
- Azure Resource Manager
- Azure Activity Logs
- AWS boto3
- AWS CloudWatch
- AWS CloudTrail

### AI Integration

Implement a provider abstraction supporting:

- Anthropic Claude API
- Microsoft Foundry Claude endpoints
- Mock AI Provider

Never hardcode API keys.

### Deployment

- Docker
- Docker Compose
- Environment-based configuration

The application must work locally without real cloud credentials.

---

# 4. Functional Requirements

## Module A: Executive Dashboard

Build an interactive operations dashboard.

Display:

- Total cloud resources
- Running virtual machines
- Stopped virtual machines
- Active incidents
- Critical alerts
- Estimated monthly cloud spending
- Resource distribution by cloud provider
- Infrastructure health score

Include:

- Interactive charts
- Time-range selectors
- Resource filtering
- Drill-down navigation
- Real-time status indicators

All dashboard metrics must originate from the backend.

Do not hardcode metrics in frontend components.

---

## Module B: Multi-Cloud Resource Explorer

Implement a unified resource inventory.

Support:

### Azure

- Virtual Machines
- Resource Groups
- Subscriptions
- Virtual Networks
- Managed Disks

### AWS

- EC2 Instances
- VPCs
- EBS Volumes
- Regions

Each resource must expose:

- Resource ID
- Provider
- Subscription or account
- Region
- Resource type
- Operational state
- Tags
- Last synchronization time

Implement:

- Search
- Filtering
- Sorting
- Pagination
- Resource detail pages
- Resource relationship views

Use a provider abstraction so additional clouds can be integrated later.

---

## Module C: Incident Investigation Center

Build a complete incident management system.

Each incident must contain:

- Incident ID
- Severity
- Status
- Affected resources
- Detection timestamp
- Related events
- Investigation notes
- Evidence
- Root cause hypothesis
- Recommended remediation

### Required Investigation Scenario

A user asks:

"Why was my Azure VM unexpectedly deallocated at 04:30?"

The system must:

1. Identify the relevant VM.
2. Query Azure Activity Logs.
3. Retrieve related operations.
4. Examine caller identity.
5. Correlate events using correlation IDs.
6. Check available VM metrics.
7. Build a chronological incident timeline.
8. Distinguish observations from hypotheses.
9. Identify missing evidence.
10. Recommend investigation steps.

The system must never fabricate log entries or claim a definitive root cause without supporting evidence.

Implement a confidence indicator based on explicit evidence criteria.

---

## Module D: AI SRE Agent

Implement an AI assistant capable of investigating infrastructure issues.

### Required Tools

- list_cloud_resources
- get_resource_details
- query_activity_logs
- query_cloud_metrics
- get_incident_history
- create_incident
- generate_incident_report
- propose_remediation
- request_action_approval

### Agent Requirements

The Agent must:

- Select tools dynamically.
- Support multi-step investigations.
- Preserve investigation context.
- Explain its conclusions.
- Reference evidence.
- Handle tool failures.
- Respect user permissions.
- Prevent infinite tool-calling loops.

Every investigation must have:

- Maximum execution time
- Maximum tool-call count
- Token budget
- Cancellation support

Tool outputs must be treated as untrusted data.

Implement safeguards against prompt injection through cloud resource names, tags, log messages, and other external content.

---

## Module E: Safe Automation Engine

Implement an automation workflow system.

Supported operations:

- Start VM
- Stop VM
- Restart VM
- Create incident
- Add resource tag
- Generate report

### Safety Requirements

All infrastructure-changing actions require explicit approval.

The AI Agent must never directly execute destructive or state-changing operations without authorization.

Implement:

- Approval requests
- Approval expiration
- Execution audit logs
- Idempotency keys
- Retry policies
- Timeout handling
- Compensation steps where feasible

A compensation step is not equivalent to guaranteed rollback.

Show the operator exactly what will change before approval.

Use least-privilege cloud identities.

---

## Module F: Cost Intelligence

Build a cloud cost analysis interface.

Features:

- Monthly spending overview
- Spending by provider
- Spending by resource group or account
- Spending trends
- Cost anomaly detection
- Potentially idle resources
- Optimization recommendations

Recommendations must include:

- Supporting evidence
- Estimated savings
- Assumptions
- Confidence level

Never present fabricated cost estimates as actual billing data.

Mock data must be clearly labeled.

---

## Module G: Security and Governance

Implement:

- Role-based access control
- Audit logging
- Read-only operator role
- Cloud administrator role
- Approval administrator role
- Secure credential management
- API request validation
- Rate limiting
- Secrets redaction

Production authentication must use Microsoft Entra ID.

Local development may use a clearly isolated mock authentication mode.

The application must not expose secrets in logs or frontend responses.

Authorization must be enforced on the backend.

---

# 5. Advanced Engineering Challenges

## Challenge 1: Event Correlation

Design an event correlation engine capable of grouping related cloud events.

Consider:

- Time proximity
- Resource relationships
- Correlation IDs
- Operation types
- Caller identities

Explain the correlation algorithm.

Implement deterministic tests.

## Challenge 2: Asynchronous Investigation

An AI investigation may take several minutes.

Implement:

- Background execution
- Progress tracking
- Cancellation
- Persistent investigation state
- WebSocket or Server-Sent Events updates
- Recovery after worker restart

## Challenge 3: Multi-Tenant Architecture

Support multiple organizations.

Requirements:

- Tenant isolation
- Tenant-scoped resources
- Tenant-scoped incidents
- Tenant-scoped AI conversations
- Tenant-scoped audit logs

Include automated tests that verify cross-tenant access is denied.

## Challenge 4: AI Failure Recovery

Simulate:

- AI provider timeout
- Cloud API throttling
- Partial investigation failure
- Database connection interruption
- Worker crash

The system must fail gracefully and preserve recoverable state.

## Challenge 5: Realistic Simulation

Create a deterministic simulation engine containing:

- At least 100 Azure resources
- At least 100 AWS resources
- At least 30 historical incidents
- At least 1,000 cloud activity events
- At least 90 days of synthetic metrics

Include scenarios involving:

- Unexpected VM deallocation
- CPU saturation
- Storage exhaustion
- Network connectivity failure
- Unauthorized configuration changes
- Cloud cost anomalies

Use reproducible random seeds.

All simulated data must be labeled as synthetic.

---

# 6. UI/UX Requirements

The interface must look like a professional commercial SaaS application.

Design requirements:

- Dark and light themes
- Responsive layout
- Collapsible navigation
- Interactive dashboards
- Global search
- Notification center
- Incident investigation workspace
- AI chat panel
- Resource detail pages
- Approval management interface

Use a consistent design system.

Avoid generic placeholder pages.

All primary navigation items must lead to functional screens.

Loading, empty, error, and permission-denied states must be implemented.

Accessibility requirements:

- Keyboard navigation
- Visible focus states
- Semantic HTML
- Accessible form labels
- WCAG 2.2 AA as the target

---

# 7. Architecture Requirements

Use a modular architecture with clear boundaries between:

- API
- Domain logic
- Persistence
- Cloud provider adapters
- AI orchestration
- Workflow execution
- Authentication
- Frontend

Provide:

1. Architecture Decision Records
2. Component architecture
3. Database entity relationships
4. API specification
5. Security threat model
6. Deployment architecture

Avoid unnecessary microservices.

Prefer a modular monolith unless distributed services provide measurable benefits.

---

# 8. Testing Requirements

Implement automated tests.

### Backend

- Unit tests
- API integration tests
- Database integration tests
- Cloud adapter contract tests
- Tenant isolation tests
- Workflow idempotency tests

### Frontend

- Component tests
- Interaction tests
- End-to-end tests using Playwright

### AI Agent

Test:

- Tool selection
- Tool-call limits
- Invalid tool responses
- Prompt injection attempts
- Missing evidence
- Approval enforcement
- Provider timeouts

### Quality Gates

Target:

- At least 80% backend line coverage
- Zero TypeScript type errors
- Zero failing critical-path tests
- No hardcoded production credentials
- Successful Docker Compose startup
- Successful end-to-end incident investigation

Do not claim that tests pass unless they have actually been executed.

---

# 9. Required Deliverables

Deliver a complete repository containing:

- Working frontend
- Working backend
- Database migrations
- Cloud provider adapters
- AI orchestration engine
- Mock cloud provider
- Simulation data generator
- Automated tests
- Docker configuration
- Environment configuration template
- README
- Architecture documentation
- Threat model
- API documentation

The README must contain exact commands to:

1. Install dependencies.
2. Start the application.
3. Initialize the database.
4. Generate simulation data.
5. Run automated tests.
6. Open the application.
7. Execute the demonstration scenario.

---

# 10. Acceptance Tests

The project is considered complete only if the following scenarios work.

### Scenario A: Local Startup

A developer clones the repository and starts the complete application using Docker Compose.

No Azure, AWS, or Anthropic credentials are required.

### Scenario B: Resource Exploration

The user can browse at least 200 simulated cloud resources.

Search, filtering, sorting, and pagination work.

### Scenario C: Incident Investigation

The user selects a simulated Azure VM that was unexpectedly deallocated.

The AI investigation engine retrieves related events and produces an evidence-based explanation.

The result includes:

- Incident timeline
- Relevant logs
- Caller information
- Root cause hypothesis
- Confidence assessment
- Recommended next steps

### Scenario D: Safe Automation

The user asks the AI Agent to restart a VM.

The Agent creates an approval request.

The operation cannot execute before approval.

A rejected request never executes.

### Scenario E: Tenant Isolation

A user belonging to Tenant A cannot access resources, incidents, or investigation records belonging to Tenant B.

### Scenario F: Failure Recovery

An investigation interrupted by a worker restart can resume or terminate safely without losing its persisted evidence.

---

# 11. Implementation Instructions

Follow these rules strictly:

1. Start by inspecting the repository and execution environment.
2. Create a concise implementation plan.
3. Identify dependencies and execution risks.
4. Implement the application in working vertical slices.
5. Run tests after each major milestone.
6. Fix errors before proceeding.
7. Maintain a running implementation checklist.
8. Record important architecture decisions.
9. Do not silently skip requirements.
10. Do not substitute mock UI interactions for working backend functionality.

You may make reasonable technical decisions independently.

Do not ask unnecessary clarification questions.

When implementation is blocked, explain the blocker and implement the best safe alternative.

Do not claim completion based solely on generated source code.

---

# 12. Final Evaluation

At the end, provide:

### A. Implementation Summary
What was actually built?

### B. Architecture
Explain the major design decisions.

### C. Test Results
Show executed tests and their results.

### D. Known Limitations
Identify incomplete or partially implemented requirements.

### E. Security Assessment
Summarize security controls and residual risks.

### F. Deployment Instructions
Provide exact commands.

### G. Engineering Retrospective
Explain:

- The three most difficult engineering problems.
- Important trade-offs.
- Bugs discovered during implementation.
- How those bugs were fixed.
- What should be improved before production deployment.

**Final instruction:**

Your objective is to deliver a working, tested, maintainable software product.

Prioritize correctness, security, architecture quality, and real functionality over superficial feature completeness.

Begin implementation now.