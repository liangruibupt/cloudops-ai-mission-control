import os
import secrets
from pathlib import Path


def main() -> None:
    path = Path(".env")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise SystemExit(".env already exists; refusing to overwrite it.") from None
    with os.fdopen(fd, "w") as env:
        env.write(
            f"POSTGRES_PASSWORD={secrets.token_urlsafe(32)}\n"
            f"DEV_AUTH_SECRET={secrets.token_urlsafe(48)}\n"
            "DEMO_SEED_USERS=true\n"
        )
    print("Created .env with local development secrets.")


if __name__ == "__main__":
    main()
