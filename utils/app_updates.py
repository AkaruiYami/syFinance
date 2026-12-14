"""Check and install tagged syFinance updates in a source checkout."""

import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import NamedTuple

REPOSITORY = "https://github.com/AkaruiYami/syFinance.git"
RELEASES = "https://github.com/AkaruiYami/syFinance/releases"
ROOT = Path(__file__).resolve().parent.parent
VERSION_TAG = re.compile(r"v?([0-9]+)\.([0-9]+)\.([0-9]+)")


class UpdateError(RuntimeError):
    """An update check or installation could not finish."""


class Release(NamedTuple):
    tag: str
    object_id: str


def installed_version(root: Path = ROOT) -> str:
    with (root / "pyproject.toml").open("rb") as manifest:
        return tomllib.load(manifest)["project"]["version"]


def is_source_checkout(root: Path = ROOT) -> bool:
    return not getattr(sys, "frozen", False) and (root / ".git").exists()


def _git(root: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
    except FileNotFoundError as exc:
        raise UpdateError("Git is required to update this installation.") from exc
    except subprocess.TimeoutExpired as exc:
        raise UpdateError("Git timed out. Check your connection and try again.") from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.strip()
        raise UpdateError(detail or "Git could not complete the update operation.") from exc
    return result.stdout.strip()


def _version_key(tag: str) -> tuple[int, ...]:
    match = VERSION_TAG.fullmatch(tag)
    return tuple(map(int, match.groups())) if match else ()


def check_for_update(root: Path = ROOT) -> Release | None:
    current = _version_key(installed_version(root))
    if not current:
        raise UpdateError("The installed version must be a stable version number.")

    tags = _git(root, "ls-remote", "--tags", "--refs", REPOSITORY)
    latest = None
    for line in tags.splitlines():
        object_id, ref = line.split("\t", 1)
        tag = ref.removeprefix("refs/tags/")
        version = _version_key(tag)
        if version > current:
            current = version
            latest = Release(tag, object_id)
    return latest


def install_update(release: Release, root: Path = ROOT) -> None:
    if not is_source_checkout(root):
        raise UpdateError("This installation cannot update through Git.")
    if _version_key(release.tag) <= _version_key(installed_version(root)):
        raise UpdateError("This release is no longer newer than the installed version.")
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", release.object_id):
        raise UpdateError("The release has an invalid Git object ID.")
    if _git(root, "status", "--porcelain", "--untracked-files=all"):
        raise UpdateError("Save or commit your local changes before updating.")

    # Fetch the tag without changing any local tags or branches.
    _git(root, "fetch", "--no-tags", REPOSITORY, f"refs/tags/{release.tag}")
    if _git(root, "rev-parse", "FETCH_HEAD") != release.object_id:
        raise UpdateError("The release changed. Check for updates again.")

    current_head = _git(root, "rev-parse", "HEAD")
    commit = _git(root, "rev-parse", f"{release.object_id}^{{commit}}")
    try:
        _git(root, "merge-base", "--is-ancestor", current_head, commit)
    except UpdateError as exc:
        raise UpdateError(
            "This checkout cannot fast-forward to the release. Update it manually."
        ) from exc
    if _git(root, "status", "--porcelain", "--untracked-files=all"):
        raise UpdateError("Save or commit your local changes before updating.")
    _git(root, "merge", "--ff-only", "--no-overwrite-ignore", commit)
