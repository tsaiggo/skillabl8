"""Resolve one uninstalled local or public GitHub skill for a single experiment."""

import io
import re
import stat
import zipfile
import zlib
from collections.abc import Iterator
from contextlib import closing, contextmanager
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from tempfile import TemporaryDirectory

from .skills import Skill, resolve_skill

_MAX_DOWNLOAD = 16 * 1024 * 1024
_MAX_PACKAGE = 8 * 1024 * 1024
_MAX_ENTRIES = 10_000
_MAX_FILES = 512
_GITHUB_FORMAT = "Expected github:owner/repo[/path/to/skill][@ref]"


def _parts(name: str) -> list[str]:
    # Validate original ZIP names before pathlib or zipfile can normalize them.
    parts = name.split("/")
    if (
        len(parts) > 64
        or re.search(r"[\\:\x00-\x1f\x7f]", name)
        or any(not part or part.endswith((".", " ")) for part in parts)
    ):
        raise ValueError("Unsafe path in GitHub skill or archive")
    return parts


def _github(ref: str) -> tuple[str, list[str]]:
    location, separator, revision = ref.removeprefix("github:").partition("@")
    parts = _parts(location)
    if not separator:
        revision = "HEAD"
    if (
        len(parts) < 2
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", parts[0])
        or not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", parts[1])
        or not re.fullmatch(r"[A-Za-z0-9._/+\-]{1,255}", revision)
        or ".." in revision
    ):
        raise ValueError(_GITHUB_FORMAT)
    _parts(revision)
    if len(parts) > 2 and parts[-1] == "SKILL.md":
        parts.pop()
    return f"/{parts[0]}/{parts[1]}/zip/{revision}", parts[2:]


def _download(path: str) -> bytes:
    # Fixed HTTPS endpoint. No redirects, Git config, credential helpers or local hooks.
    try:
        with closing(HTTPSConnection("codeload.github.com", timeout=30)) as connection:
            connection.request("GET", path, headers={"User-Agent": "SkillAbl8"})
            with connection.getresponse() as response:
                if response.status != 200:
                    raise ValueError(
                        f"GitHub download failed (HTTP {response.status}). Check the public repo and ref."
                    )
                data = response.read(_MAX_DOWNLOAD + 1)
    except (OSError, HTTPException) as exc:
        raise ValueError("Could not download the public GitHub archive") from exc
    if len(data) > _MAX_DOWNLOAD:
        raise ValueError("GitHub archive exceeds 16 MiB. Use a local skill directory instead.")
    return data


def _stage(archive: zipfile.ZipFile, subdir: list[str], root: Path) -> None:
    entries = archive.infolist()
    if not entries or len(entries) > _MAX_ENTRIES:
        raise ValueError("Empty GitHub archive or too many entries")
    prefix = entries[0].orig_filename.partition("/")[0]
    size = count = 0
    has_manifest = False
    for entry in entries:
        top, *parts = _parts(entry.orig_filename.removesuffix("/"))
        if top != prefix or (not parts and not entry.is_dir()):
            raise ValueError("Expected one GitHub archive root")
        if parts[: len(subdir)] != subdir:
            continue
        mode = entry.external_attr >> 16
        kind = stat.S_IFMT(mode)
        expected = stat.S_IFDIR if entry.is_dir() else stat.S_IFREG
        if kind not in (0, expected):
            raise ValueError("Link or special file in GitHub skill")
        if entry.is_dir():
            continue
        relative = parts[len(subdir) :]
        if not relative:
            raise ValueError("Expected a skill directory in the GitHub repository")
        if relative == ["SKILL.md"]:
            has_manifest = True
            if entry.file_size > 256 * 1024:
                raise ValueError("GitHub SKILL.md exceeds 256 KiB")
        count += 1
        size += entry.file_size
        if count > _MAX_FILES or size > _MAX_PACKAGE:
            raise ValueError("GitHub skill exceeds 512 files or 8 MiB")
        if entry.flag_bits & 1 or entry.compress_type not in (
            zipfile.ZIP_STORED,
            zipfile.ZIP_DEFLATED,
        ):
            raise ValueError("Unsupported GitHub archive encoding")
        # Never extract archive metadata, links, or arbitrary permissions.
        target = root.joinpath(*relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as output:
            output.write(archive.read(entry))
        if mode & 0o111:
            target.chmod(0o700)
    if not has_manifest:
        raise ValueError("No SKILL.md at this GitHub path. Specify the exact skill directory.")


@contextmanager
def candidate_skill(ref: str) -> Iterator[Skill]:
    """Return a verified skill without installing it or searching installed skill roots."""
    if not ref.startswith("github:"):
        path = Path(ref).expanduser()
        root = path.parent if path.name == "SKILL.md" else path
        if not ref.strip() or root.is_symlink() or root.is_junction() or not root.is_dir():
            raise ValueError("Expected a local skill directory, SKILL.md or github:owner/repo")
        yield resolve_skill(str(root), [])
        return

    path, subdir = _github(ref)
    with TemporaryDirectory(prefix="skillabl8-candidate-") as folder:
        root = Path(folder)
        try:
            with zipfile.ZipFile(io.BytesIO(_download(path))) as archive:
                _stage(archive, subdir, root)
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, UnicodeError) as exc:
            raise ValueError("Invalid GitHub archive") from exc
        except (FileExistsError, NotADirectoryError, IsADirectoryError) as exc:
            raise ValueError("Duplicate or conflicting GitHub archive paths") from exc
        yield resolve_skill(str(root), [])
