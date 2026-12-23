from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from test_automation import FakeClock, create_approval

from app.domain import automation
from app.persistence.models import (
    ApprovalOperation,
    ApprovalRequest,
    ApprovalStatus,
    AutomationExecution,
)

pytest_plugins = ["test_automation"]


@pytest.mark.parametrize("failure", ["timeout", "adapter_error"])
def test_adapter_failure_is_recorded_without_retry(database, monkeypatch, failure):
    _, factory = database
    approval_id = create_approval(factory, operation=ApprovalOperation.restart_vm)
    clock = FakeClock()
    calls = []
    sleeps = []

    def restart_vm(resource_id):
        calls.append(resource_id)
        if failure == "adapter_error":
            raise ConnectionError("adapter unavailable")
        clock.value += timedelta(seconds=31)
        return SimpleNamespace(id=resource_id, state="running", tags={})

    monkeypatch.setattr(
        automation, "get_cloud_adapter",
        lambda *args: SimpleNamespace(restart_vm=restart_vm),
    )
    with factory() as session:
        result = automation.execute_approval(
            session, approval_id, clock=clock, sleep=sleeps.append, timeout_seconds=30
        )
        attempts = session.scalars(
            select(AutomationExecution).where(AutomationExecution.approval_request_id == approval_id)
        ).all()
        assert result == {"status": "failed", "result": None}
        assert session.get(ApprovalRequest, approval_id).status == ApprovalStatus.failed
        assert calls == [1]
        assert sleeps == []
        assert len(attempts) == 1
        assert attempts[0].status == "failed"
        assert attempts[0].error == (
            "Operation timed out." if failure == "timeout" else "Automation failed."
        )
