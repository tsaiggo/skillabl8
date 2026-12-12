# Releasing SkillAbl8

The [release workflow](.github/workflows/release.yml) runs when a GitHub Release is published. Pushes, pull requests, and tag creation alone do not trigger it. Drafts and prereleases do not publish packages.

## One-time setup

Use the GitHub environment named `pypi`. Its deployment rule permits only tags matching `v*.*.*`.

Before the first release, register a [pending publisher on PyPI](https://pypi.org/manage/account/publishing/) under **GitHub**. The first successful upload creates the project and converts the pending publisher to a regular one.

| PyPI field | Value |
| --- | --- |
| PyPI Project Name | `skillabl8` |
| Owner | `tsaiggo` |
| Repository name | `skillabl8` |
| Workflow name | `release.yml` |
| Environment name | `pypi` |

The workflow uses [Trusted Publishing](https://docs.pypi.org/trusted-publishers/using-a-publisher/). Only the publish job receives OIDC permission. No PyPI API token is stored in GitHub.

## Publish a stable version

1. Set the version in `pyproject.toml` and update `uv.lock` with `uv lock`. Commit the version change and the code to release.
2. On [GitHub Releases](https://github.com/tsaiggo/skillabl8/releases), create a release for that commit. Use the tag `v` followed by the exact package version, for example `v0.1.0` for `0.1.0`. Review the notes, leave the prerelease box unchecked, and publish.
3. Check the [workflow run](https://github.com/tsaiggo/skillabl8/actions/workflows/release.yml). The build job checks the version, runs the tests, builds the source distribution and wheel, and exercises the installed wheel. The publish job uploads those same files.
4. Verify the version on [PyPI](https://pypi.org/project/skillabl8/) and try the released package in an empty directory. Replace the example version with the one you published.

```sh
uvx --refresh skillabl8@0.1.0 --version
uvx skillabl8@0.1.0 demo --compare
```

If authentication fails, check the five publisher fields above and rerun the failed job while the build artifact is available (one day). If a published package needs a code change, release a new version.
