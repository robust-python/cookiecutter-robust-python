"""Entry point for provider-neutral release tooling."""

from .cli import main


if __name__ == "__main__":
    raise SystemExit(main())
