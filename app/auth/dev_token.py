import argparse

from sqlalchemy import select

from app.auth.dev import mint_dev_token
from app.core.config import get_settings
from app.persistence.models import User


def main() -> None:
    parser = argparse.ArgumentParser(description="Mint a token for a seeded demo user.")
    parser.add_argument("--user", required=True, choices=[
        "viewer", "operator", "requester", "approval-admin", "tenant2"
    ])
    parser.add_argument("--ttl", type=int, default=3600)
    args = parser.parse_args()
    settings = get_settings()
    if settings.auth_mode != "dev" or (settings.app_env or "").lower() != "development":
        parser.exit(1, "Demo tokens require development and dev authentication.\n")

    from app.persistence.session import engine

    tenant_id = 2 if args.user == "tenant2" else 1
    with engine.connect() as connection:
        user_id = connection.scalar(select(User.id).where(
            User.tenant_id == tenant_id, User.external_id == f"demo:{args.user}",
            User.auth_disabled.is_not(True),
        ))
    if user_id is None:
        parser.exit(1, "Demo user not found or disabled; seed demo users first.\n")
    try:
        token = mint_dev_token(user_id, expires_in=args.ttl, settings=settings)
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    print(token)


if __name__ == "__main__":
    main()
