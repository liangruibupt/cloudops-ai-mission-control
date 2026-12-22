from importlib import metadata
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app


def test_version():
    with TestClient(app) as client:
        response = client.get("/version")

    assert response.status_code == 200
    assert response.json() == {
        "name": "cloudops-ai-mission-control",
        "version": metadata.version("cloudops-ai-mission-control"),
    }


def test_version_uses_package_metadata():
    with (
        patch("app.main.metadata.version", return_value="1.2.3") as package_version,
        TestClient(app) as client,
    ):
        response = client.get("/version")

    package_version.assert_called_once_with("cloudops-ai-mission-control")
    assert response.status_code == 200
    assert response.json() == {
        "name": "cloudops-ai-mission-control",
        "version": "1.2.3",
    }


def test_version_without_installed_package():
    with (
        patch("app.main.metadata.version", side_effect=metadata.PackageNotFoundError),
        TestClient(app) as client,
    ):
        response = client.get("/version")

    assert response.status_code == 200
    assert response.json() == {
        "name": "cloudops-ai-mission-control",
        "version": "0.0.0",
    }
