"""Print production secrets for local .env.prod.local (do not commit output)."""

import secrets


def main() -> None:
    print(f"SECRET_KEY={secrets.token_urlsafe(48)}")
    print(f"INTERNAL_API_KEY={secrets.token_urlsafe(32)}")


if __name__ == "__main__":
    main()
