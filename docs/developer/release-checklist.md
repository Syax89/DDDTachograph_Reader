# Release Checklist

Follow these steps in order for every release. The release itself is built and
published by [`release.yml`](../../.github/workflows/release.yml) when a `v*`
tag is pushed; what the workflow does is described in
[Testing → Releases](./testing.md#releases-releaseyml). This page covers what
must be true **before** the tag exists and what to check **after** the release
is published.

In the steps below `X.Y.Z` is the new version and `vX.Y.Z` its tag.

## 1. Open pull requests

- [ ] Every open pull request has a decision: merged into `master`, or
      deferred to a later release (say so in the PR).
- [ ] No pull request is left half-done in the release: a change that is only
      partly merged is either finished or reverted before tagging.

## 2. Version

- [ ] `__version__` in [`core/utils/version.py`](../../core/utils/version.py)
      is `X.Y.Z`. This is the only place the version is written: the window
      title, the About box, `--version`, the exports and the PDF footer all
      read it.
- [ ] The tag will be `v` + that value. `release.yml` stops the release when the
      tag and `__version__` differ.

### List of revoked certificates

The program checks certificates against a copy of what the JRC marks as revoked
([`certs/revoked_certificates.json`](../../certs/revoked_certificates.json)); it
looks nothing up while running. The copy is only as new as the release.

- [ ] Run `python scripts/update_revoked_certificates.py` (it reads the two JRC
      pages named in the file, and writes the day it read them). Read the diff: a
      certificate that appears is a new revocation, one that disappears needs an
      explanation, an empty `G1` or `G2` list when the page still marks rows is a
      layout change the script should have refused.
- [ ] The file is committed with the release, and a new entry is mentioned in the
      CHANGELOG (which authority, which generation; nothing else is known).
- [ ] If the script refuses the page ("not the table this script reads"), do not
      edit the file by hand without saying so in the pull request: update the
      script instead.

## 3. CHANGELOG

- [ ] The heading `## [X.Y.Z] - Unreleased` in [`CHANGELOG.md`](../../CHANGELOG.md)
      carries the release date instead: `## [X.Y.Z] - YYYY-MM-DD`. Keep the
      `## [X.Y.Z]` start unchanged: `release.yml` finds the section by it.
- [ ] The section has a `<!-- release-notes:start -->` …
      `<!-- release-notes:end -->` block with a short summary for users. This
      block, and nothing else, becomes the text of the GitHub release. Without
      the markers the whole section is used.
- [ ] The `[Full changelog]` link at the end of the block points to
      `blob/vX.Y.Z/CHANGELOG.md`.
- [ ] The detailed sections (`### Added`, `### Fixed`, …) below the block list
      every user-visible change.

## 4. Screenshots and README

Only when the user interface changed in this release:

- [ ] The images in [`docs/screenshots/`](../screenshots/) show the current
      UI. [`scripts/make_screenshots.py`](../../scripts/make_screenshots.py)
      (macOS) replaces the names on the screen with test data; the `.ddd`
      files it reads stay outside the repository. Check every image by eye
      before committing it.
- [ ] [`README.md`](../../README.md) describes the current features and
      links the current images.

## 5. Real data

- [ ] No `.ddd` file is committed, not even in a test or a screenshot
      folder. Real downloads hold driver names, card numbers, plates and VINs
      (see [`SECURITY.md`](../../SECURITY.md)). `.gitignore` ignores them and
      the privacy check in `test.yml` fails on a tracked `.ddd` file; do not
      work around either.

## 6. Green `master`

- [ ] The version bump and the CHANGELOG change are merged into `master`.
- [ ] The latest `master` run of `build.yml` is green, including the
      **All platforms verified** job (tests, Windows, macOS and Linux Flatpak).
- [ ] The tag goes on that exact commit. `release.yml` refuses a tag whose
      commit is not on `master`, and it runs the tests and the three builds
      again before publishing anything. Never tag a branch or an untested
      commit.

## 7. Maintainer approval

- [ ] The maintainer has said an explicit **yes** to this release: the
      version, the commit and the release notes. Nobody creates or pushes a
      release tag without it.

## 8. Tag

```bash
git checkout master
git pull
git log -1 --oneline   # must be the green commit from step 6
python -c "from core.utils.version import __version__; print(__version__)"  # X.Y.Z
git tag vX.Y.Z
git push origin vX.Y.Z
```

- [ ] The **Build & Release** run for the tag is green. If a job fails, nothing
      is published: delete the tag, fix the cause on `master` and start again
      from step 6.

## 9. After publishing

- [ ] The [release page](https://github.com/Syax89/DDDTachograph_Reader/releases/latest)
      shows `vX.Y.Z` with the three assets, each with a non-zero size, plus
      `SHA256SUMS`:
  - `TachoReader-vX.Y.Z-windows-x64.zip`
  - `TachoReader-vX.Y.Z-macos.dmg`
  - `TachoReader-vX.Y.Z-linux-x86_64.flatpak`
  - `SHA256SUMS`
- [ ] Download `SHA256SUMS` and the three packages, then run
      `sha256sum -c SHA256SUMS` (Linux) or compare the printed hash from
      `Get-FileHash -Algorithm SHA256` (Windows); all three must match.
- [ ] The release page shows a build-provenance attestation for each package.
      With the GitHub CLI: `gh attestation verify <package> --repo Syax89/DDDTachograph_Reader`.
      The workflow prints the attestation IDs; a missing attestation is a failed release.
- [ ] The release text is the summary from the release-notes block.
- [ ] Download the package for your platform, start the app and check that it shows
      version `X.Y.Z`: in the window title (`Tacho Explorer vX.Y.Z`) and in
      the About text of Help.
