"""Resolve one uninstalled local or public GitHub skill for a single experiment."""

import io
import re
import stat
import zipfile
import zlib
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from http.client import HTTPException, HTTPSConnection
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from .author_source import valid_dataset_name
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


def _check_type(entry: zipfile.ZipInfo) -> None:
    kind = stat.S_IFMT(entry.external_attr >> 16)
    expected = stat.S_IFDIR if entry.is_dir() else stat.S_IFREG
    if kind not in (0, expected):
        raise ValueError("Link or special file in GitHub skill")


def _author_entries(
    members: dict[PurePosixPath, zipfile.ZipInfo], root: PurePosixPath
) -> Iterator[PurePosixPath]:
    """Only include assets beside direct or one-level author manifests."""
    manifests = {
        path
        for path in members
        if path.name == "evals.json"
        and (
            path.parent == root
            or (path.parent.parent == root and valid_dataset_name(path.parent.name))
        )
    }
    assets = {p.parent / name for p in manifests for name in ("files", "fixtures")}
    for path, entry in members.items():
        if not path.is_relative_to(root):
            continue
        if not manifests.isdisjoint(path.parents):
            raise ValueError("Conflicting GitHub evals paths")
        if path in manifests or path in assets:
            _check_type(entry)
            if entry.is_dir() != (path in assets):
                raise ValueError("Conflicting GitHub evals paths")
            yield path
        elif not assets.isdisjoint(path.parents):
            yield path


def _stage(archive: zipfile.ZipFile, subdir: list[str], root: Path) -> Skill:
    entries = archive.infolist()
    if not entries or len(entries) > _MAX_ENTRIES:
        raise ValueError("Empty GitHub archive or too many entries")
    prefix = entries[0].orig_filename.partition("/")[0]
    members: dict[PurePosixPath, zipfile.ZipInfo] = {}
    for entry in entries:
        top, *parts = _parts(entry.orig_filename.removesuffix("/"))
        if top != prefix or (not parts and not entry.is_dir()):
            raise ValueError("Expected one GitHub archive root")
        path = PurePosixPath(*parts)
        if path in members:
            raise ValueError("Duplicate or conflicting GitHub archive paths")
        members[path] = entry

    package = PurePosixPath(*subdir)
    manifest = package / "SKILL.md"
    size = count = 0

    def extract(paths: Iterable[PurePosixPath], *, executable: bool) -> None:
        nonlocal size, count
        for path in paths:
            entry = members[path]
            _check_type(entry)
            for parent in path.parents:
                if parent in members:
                    _check_type(members[parent])
                    if not members[parent].is_dir():
                        raise ValueError("Duplicate or conflicting GitHub archive paths")
            if entry.is_dir():
                continue
            if path == package:
                raise ValueError("Expected a skill directory in the GitHub repository")
            if path == manifest and entry.file_size > 256 * 1024:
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
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as output:
                output.write(archive.read(entry))
            if executable and (entry.external_attr >> 16) & 0o111:
                target.chmod(0o700)

    extract((p for p in members if p.is_relative_to(package)), executable=True)
    if manifest not in members or members[manifest].is_dir():
        raise ValueError("No SKILL.md at this GitHub path. Specify the exact skill directory.")
    skill = resolve_skill(str(root / package), [])
    if package.parent.name == "skills":
        companion = package.parent.parent / "evals" / skill.name
        extract(_author_entries(members, companion), executable=False)
    return skill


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
                skill = _stage(archive, subdir, root)
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, UnicodeError) as exc:
            raise ValueError("Invalid GitHub archive") from exc
        except (FileExistsError, NotADirectoryError, IsADirectoryError) as exc:
            raise ValueError("Duplicate or conflicting GitHub archive paths") from exc
        yield skill
