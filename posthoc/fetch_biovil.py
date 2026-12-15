"""Fetch only the public BioViL-T resources at the exact verified revision."""
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env", override=False)

from huggingface_hub import snapshot_download
from medlumina_mimic.model import REPO, REVISION
from medlumina_mimic.portable_paths import BASE_CACHE, PRETRAINED, verify_pretrained


if __name__ == "__main__":
    directory = snapshot_download(REPO, revision=REVISION, allow_patterns=list(PRETRAINED),
                                  cache_dir=BASE_CACHE, token=False, max_workers=2)
    print("Verified BioViL-T resources:", verify_pretrained(Path(directory)))
