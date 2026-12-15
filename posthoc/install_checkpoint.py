"""Import the selected checkpoint from an already authorized local file."""
import argparse
import hashlib
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile

from medlumina_mimic.portable_paths import EXPECTED_CHECKPOINT, PROJECT_ROOT


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def install(source):
    if digest(source) != EXPECTED_CHECKPOINT:
        raise SystemExit("This file does not match the selected fine-tuned checkpoint.")
    destination = PROJECT_ROOT / "medlumina_runs" / "fine_tuned.pt"
    if destination.exists():
        if digest(destination) != EXPECTED_CHECKPOINT:
            raise SystemExit("An existing checkpoint has a different hash. It was preserved.")
        print("Selected checkpoint is already installed and verified.")
        return
    with NamedTemporaryFile(dir=destination.parent, prefix=".checkpoint-", delete=False) as temporary:
        incoming = Path(temporary.name)
        try:
            with source.open("rb") as checkpoint:
                shutil.copyfileobj(checkpoint, temporary)
            temporary.close()
            if digest(incoming) != EXPECTED_CHECKPOINT:
                raise SystemExit("The copy failed verification.")
            incoming.rename(destination)
        finally:
            incoming.unlink(missing_ok=True)
    print("Verified checkpoint installed:", destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="an authorized local copy of fine_tuned.pt")
    args = parser.parse_args()
    install(args.source.expanduser().resolve(strict=True))
