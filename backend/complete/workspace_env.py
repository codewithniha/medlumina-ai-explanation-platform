"""Load private hosted credentials for the port 3004 workspace backend."""

import os
import stat
import sys
from pathlib import Path

from dotenv import dotenv_values


APPROVAL = "MEDLUMINA_APPROVED_HOSTED_PROCESSING"
HOSTED_SETTINGS = ("MEDGEMMA_API_URL", "MEDGEMMA_API_TOKEN", "GEMINI_API_KEY")


def load_hosted_environment(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, encoding="utf-8") as settings:
            info = os.fstat(settings.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) & 0o077):
                raise PermissionError("Hosted settings must be owner-only")
            values = dotenv_values(stream=settings, interpolate=False)
    except FileNotFoundError:
        # Keep existing environment-based configuration when no file exists.
        values = os.environ.copy()
    except (OSError, UnicodeError):
        print("Hosted settings could not be read securely. Hosted Q&A remains disabled.",
              file=sys.stderr)
        values = {}

    approved = values.get(APPROVAL) == "1"
    os.environ[APPROVAL] = "1" if approved else "0"
    for name in HOSTED_SETTINGS:
        os.environ[name] = (values.get(name) or "") if approved else ""


if __name__ == "__main__":
    load_hosted_environment(Path(sys.argv[1]))
    os.execv(sys.executable, [
        sys.executable, "-m", "uvicorn", "backend.complete.workspace_service:app",
        "--host", "127.0.0.1", "--port", "8004", "--no-access-log",
    ])
