"""Offline checks for resolving an uninstalled Skill. Never contact GitHub here."""

import io
import stat
import zipfile

import pytest

from skillabl8 import candidates
from skillabl8.candidates import candidate_skill

MANIFEST = b"---\nname: ticket-code\ndescription: Route tickets.\n---\nUse the mapping.\n"


def archive(*entries: tuple[str | zipfile.ZipInfo, bytes]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in entries:
            z.writestr(name, body)
    return data.getvalue()


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("unexpected network call")

    monkeypatch.setattr(candidates, "HTTPSConnection", fail)


def public_repo(monkeypatch, expected, data, status=200):
    class Response(io.BytesIO):
        def __init__(self):
            super().__init__(data)
            self.status = status

    class Connection:
        def __init__(self, host, timeout):
            assert host == "codeload.github.com"
            assert timeout > 0

        def request(self, method, url, headers):
            assert method == "GET"
            assert url == expected
            assert headers == {"User-Agent": "SkillAbl8"}

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(candidates, "HTTPSConnection", Connection)


def test_local_directory_and_manifest_are_read_only(tmp_path, monkeypatch):
    root = tmp_path / "candidate"
    root.mkdir()
    manifest = root / "SKILL.md"
    manifest.write_bytes(MANIFEST)
    monkeypatch.chdir(tmp_path)
    with candidate_skill("./candidate") as local, candidate_skill(str(manifest)) as direct:
        assert local == direct
        assert direct.path == root.resolve()
    assert manifest.read_bytes() == MANIFEST
    with pytest.raises(ValueError):
        with candidate_skill("ticket-code"):
            pass


def test_local_links_are_not_followed(tmp_path):
    (tmp_path / "SKILL.md").write_bytes(MANIFEST)
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    for ref in [alias, alias / "SKILL.md", tmp_path]:
        with pytest.raises(ValueError):
            with candidate_skill(str(ref)):
                pass


@pytest.mark.parametrize(
    ("ref", "rev"),
    [
        ("github:owner/repo/skills/a", "HEAD"),
        ("github:owner/repo/skills/a/SKILL.md@v0.1.0", "v0.1.0"),
        ("github:owner/repo/skills/a@fix/issue-7", "fix/issue-7"),
        ("github:owner/repo/skills/a@" + "f" * 40, "f" * 40),
    ],
)
def test_public_download_only_stages_selected_skill(monkeypatch, tmp_path, ref, rev):
    monkeypatch.setenv("GITHUB_TOKEN", "should-never-be-forwarded")
    script = zipfile.ZipInfo("repo-main/skills/a/scripts/hello")
    script.external_attr = (stat.S_IFREG | 0o755) << 16
    data = archive(
        ("repo-main/", b""),
        ("repo-main/skills/a/SKILL.md", MANIFEST),
        ("repo-main/skills/abc/SKILL.md", MANIFEST),
        ("repo-main/skills/b/secret.txt", b"sibling"),
        ("repo-main/.github/workflows/ci.yml", b"unrelated"),
        (script, b"#!/bin/sh\nexit 1"),
    )

    public_repo(monkeypatch, f"/owner/repo/zip/{rev}", data)
    monkeypatch.setenv("HOME", str(tmp_path))
    with candidate_skill(ref) as skill:
        assert skill.name == "ticket-code"
        assert {file.relative_to(skill.path).as_posix() for file in skill.path.rglob("*")} == {
            "SKILL.md",
            "scripts",
            "scripts/hello",
        }
        assert (skill.path / "scripts/hello").read_bytes() == b"#!/bin/sh\nexit 1"
    assert not skill.path.exists()
    assert not any(tmp_path.iterdir())


def test_remote_root_and_cleanup_on_failure(monkeypatch, tmp_path):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.setattr(
        candidates, "_download", lambda _: archive(("repo-main/SKILL.md", MANIFEST))
    )
    with pytest.raises(RuntimeError, match="interrupted"):
        with candidate_skill("github:owner/repo") as skill:
            assert skill.path.exists()
            raise RuntimeError("interrupted")
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize(
    "ref",
    [
        "github:owner",
        "github:/repo",
        "github:example.com:443/owner/repo",
        "github:owner/repo@",
        "github:owner/repo/../s",
        "github:owner/repo//tmp",
        "github:owner/repo@bad?token=123",
        "github:owner/repo@ref#fragment",
        "github:owner/repo@../abc",
        "github:owner/repo@unsafe\nheader",
        "github:owner/repo@/bad",
    ],
)
def test_reject_bad_refs_before_network(ref):
    with pytest.raises(ValueError):
        with candidate_skill(ref):
            pass


@pytest.mark.parametrize(
    "entry",
    [
        "r/../escaped",
        "r/a/../../escaped",
        "r/a/./bad",
        "r/a//escaped",
        "r/a/C:/escaped",
        "r/a/..\\bad",
        "/r/a/absolute",
        "r/a/link\nname",
        "different/file",
        "r/a/SKILL.md/nested",
    ],
)
def test_reject_unsafe_archives_and_cleanup(monkeypatch, tmp_path, entry):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    data = archive(("r/a/SKILL.md", MANIFEST), (entry, b"bad"))
    monkeypatch.setattr(candidates, "_download", lambda _: data)
    with pytest.raises(ValueError):
        with candidate_skill("github:o/r/a"):
            pass
    assert not any(tmp_path.iterdir())


@pytest.mark.parametrize("kind", [stat.S_IFLNK, stat.S_IFIFO, stat.S_IFCHR])
def test_reject_special_files(monkeypatch, kind):
    item = zipfile.ZipInfo("r/data")
    item.external_attr = (kind | 0o777) << 16
    data = archive(("r/SKILL.md", MANIFEST), (item, b"../../elsewhere"))
    monkeypatch.setattr(candidates, "_download", lambda _: data)
    with pytest.raises(ValueError, match="Link or special"):
        with candidate_skill("github:o/r"):
            pass


@pytest.mark.parametrize("field", ["_MAX_FILES", "_MAX_ENTRIES", "_MAX_PACKAGE"])
def test_enforce_expansion_limits(monkeypatch, field):
    monkeypatch.setattr(candidates, field, 1)
    data = archive(("r/SKILL.md", MANIFEST), ("r/data", b"body"))
    monkeypatch.setattr(candidates, "_download", lambda _: data)
    with pytest.raises(ValueError):
        with candidate_skill("github:o/r"):
            pass


def test_exact_path_required_no_search_for_nested_skills(monkeypatch):
    data = archive(("r/s/SKILL.md", MANIFEST))
    monkeypatch.setattr(candidates, "_download", lambda _: data)
    with pytest.raises(ValueError, match="exact skill directory"):
        with candidate_skill("github:o/r"):
            pass


@pytest.mark.parametrize("status", [200, 302, 404])
def test_download_rejects_large_responses_and_redirects(monkeypatch, status):
    monkeypatch.setattr(candidates, "_MAX_DOWNLOAD", 10)

    public_repo(monkeypatch, "/o/r/zip/HEAD", b"x" * 11, status)
    with pytest.raises(ValueError, match="exceeds" if status == 200 else str(status)):
        with candidate_skill("github:o/r"):
            pass


def test_invalid_zip_is_a_clean_error(monkeypatch):
    monkeypatch.setattr(candidates, "_download", lambda _: b"invalid")
    with pytest.raises(ValueError, match="Invalid GitHub archive"):
        with candidate_skill("github:o/r"):
            pass


def test_reject_duplicate_manifest(monkeypatch):
    with pytest.warns(UserWarning, match="Duplicate name"):
        data = archive(("r/SKILL.md", MANIFEST), ("r/SKILL.md", MANIFEST))
    monkeypatch.setattr(candidates, "_download", lambda _: data)
    with pytest.raises(ValueError, match="Duplicate"):
        with candidate_skill("github:o/r"):
            pass


def test_bound_manifest_before_parsing_front_matter(monkeypatch):
    data = archive(("r/SKILL.md", MANIFEST + b"x" * (256 * 1024)))
    monkeypatch.setattr(candidates, "_download", lambda _: data)
    with pytest.raises(ValueError, match="256 KiB"):
        with candidate_skill("github:o/r"):
            pass
