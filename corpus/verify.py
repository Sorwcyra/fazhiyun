"""Verify the original upstream bytes without a database or third-party dependencies."""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parent
manifest = json.loads((root / "manifest.json").read_text(encoding="utf8"))
for category, spec in manifest.items():
    digest = hashlib.sha256()
    for name in spec["parts"]:
        digest.update((root / name).read_bytes())
    if digest.hexdigest() != spec["sha256"]:
        raise SystemExit(f"{category} SHA-256 mismatch")
    print(category, spec["rows"], "OK")
