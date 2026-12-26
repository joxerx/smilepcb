"""Content-addressed archive cache, usable with the stock macOS CLT interpreter."""
import hashlib
import os
from pathlib import Path
import subprocess
from urllib.parse import urlsplit


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def valid(path, spec):
    return (not path.is_symlink() and path.is_file() and path.stat().st_size == spec["size"]
            and digest(path) == spec["sha256"])


def fetch(cache, name, spec):
    """Only use URLs from the packaged lock. Never execute an unchecked download."""
    url = spec["url"]
    if urlsplit(url).scheme != "https":
        raise ValueError("Expected an HTTPS URL")
    suffix = ".dmg" if name == "kicad" else ".archive"
    path = cache / (spec["sha256"] + suffix)
    if valid(path, spec):
        return path
    partial = path.with_suffix(".part")
    if partial.is_symlink() or (partial.exists() and partial.stat().st_size >= spec["size"]):
        partial.unlink()
    command = ["/usr/bin/curl", "-q", "--proto", "=https", "--proto-redir", "=https",
               "--fail", "--location", "--show-error", "--silent", "--retry", "5",
               "--retry-all-errors", "--connect-timeout", "15", "--max-time", "2400",
               "--speed-limit", "1024", "--speed-time", "90", "--output", str(partial)]
    resume = partial.exists() and partial.stat().st_size > 0
    if resume:
        result = subprocess.run(command + ["--continue-at", "-", url])
        if result.returncode or not valid(partial, spec):
            partial.unlink(missing_ok=True)
    if not partial.exists():
        subprocess.run(command + [url], check=True)
    if not valid(partial, spec):
        partial.unlink(missing_ok=True)
        raise ValueError("Download failed verification for " + name + ". Nothing was installed.")
    os.replace(partial, path)
    return path
