from app.workflows.celery_app import celery_app, ping


def test_ping_in_eager_mode(monkeypatch):
    monkeypatch.setitem(celery_app.conf, "task_always_eager", True)
    monkeypatch.setitem(celery_app.conf, "task_eager_propagates", True)
    result = ping.delay()
    assert result.successful()
    assert result.get() == "pong"
