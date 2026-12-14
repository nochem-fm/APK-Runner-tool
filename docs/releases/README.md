# Release notes of the tool

One file per release, named after its tag: `V1.1.31.md` is the body of release `V1.1.31`.
Written in Hebrew, right to left (`<div dir="rtl">`), like the main README.

## Publishing a release (the repository owner)

1. Bump `apk-runner/VERSION` and add the version to `apk-runner/CHANGELOG.md`.
2. Write `docs/releases/V<version>.md` and merge it into main. CI checks that the notes of the current version match it.
3. Actions -> **Tool release** -> Run workflow, on branch `main`, with tag `V<version>`. Tick `dry_run` to run only the
   checks first.

The workflow (`.github/workflows/tool-release.yml`) tags the commit of main it runs on, publishes the release with the
notes file as its body, titled `APK Runner <version>`, and marks it latest. It stops, publishing nothing, when the tag or
the release already exists, when the tag does not match `apk-runner/VERSION`, or when the notes file is missing, empty or
does not mention the version. It never changes an existing release.

A Claude session cannot create a release itself. With the owner's yes it can start the workflow:

```sh
gh api -X POST repos/nochem-fm/APK-Runner-tool/actions/workflows/tool-release.yml/dispatches -f ref=main -f inputs[tag]=V1.1.31
```
