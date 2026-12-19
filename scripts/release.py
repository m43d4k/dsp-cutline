"""Build, package and publish Cutline for macOS arm64 via mise."""

import argparse
import fcntl
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

CMAKE = Path("CMakeLists.txt")
BUILD = Path("build")
ARTIFACTS = BUILD / "Cutline_artefacts/Release"
BUNDLES = (ARTIFACTS / "VST3/Cutline.vst3", ARTIFACTS / "CLAP/Cutline.clap")
DRAFT = "<!-- DRAFT -->"
VERSION = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
PROJECT = re.compile(rf"^project\(Cutline VERSION ({VERSION}) LANGUAGES C CXX\)$", re.MULTILINE)


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def check_build_dir():
    cache = BUILD / "CMakeCache.txt"
    if cache.exists():
        for line in cache.read_text().splitlines():
            if line.startswith("CMAKE_GENERATOR:INTERNAL="):
                if line.partition("=")[2] != "Ninja Multi-Config":
                    sys.exit(f"{cache} uses another generator. Cutline requires a clean build/ for Ninja Multi-Config.")
            if line.startswith("CMAKE_HOME_DIRECTORY:INTERNAL="):
                source = Path(line.partition("=")[2])
                if source.resolve() != Path.cwd():
                    sys.exit(f"{cache} belongs to {source}. Review and move the old build tree first.")


def build_plugins(*, version, verify=False):
    targets = ["Cutline_VST3", "Cutline_CLAP"]
    if verify:
        targets.extend(["CutlineDspTests", "CutlineStateTests", "CutlineProcessorTests",
                        "CutlineDspBenchmark"])
    run("cmake", "--preset", "cutline", "-DCUTLINE_BUILD_CLAP=ON", "-DBUILD_TESTING=ON")
    run("cmake", "--build", "--preset", "release", "--target", *targets)
    for bundle in BUNDLES:
        fmt = bundle.parent.name
        suffix = fmt.capitalize()
        contents = bundle / "Contents"
        binary = contents / "MacOS/Cutline"
        if output("lipo", "-archs", binary) != "arm64":
            sys.exit(f"Expected arm64 only in {binary}.")
        info = plistlib.loads((contents / "Info.plist").read_bytes())
        if (info.get("CFBundleIdentifier") != f"com.warfarcana.cutline.{suffix}"
                or info.get("CFBundleShortVersionString") != version):
            sys.exit(f"Unexpected bundle ID or version in {bundle}.")
        if fmt == "VST3":
            manifest = contents / "Resources/moduleinfo.json"
            run("grep", "-F", '"Vendor": "Warf"', manifest)
            run("grep", "-F", '"CID": "ABCDEF019182FAEB5761726643746C6E"', manifest)
        elif "com.warfarcana.cutline" not in output("strings", binary).splitlines():
            sys.exit(f"Unexpected CLAP ID in {binary}.")
        if verify:
            for notice in ("LICENSE", "THIRD_PARTY_NOTICES"):
                shutil.copyfile(notice, contents / "Resources" / notice)
        run("codesign", "--force", "--sign", "-", bundle)
        run("codesign", "--verify", "--strict", bundle)
        print(f"Verified {bundle}")

    if verify:
        run("ctest", "--preset", "release")
        run(BUILD / "Release/CutlineDspBenchmark")


def build_package(tag):
    build_plugins(version=tag[1:], verify=True)
    archive = BUILD / f"Cutline-{tag}-macOS-arm64.zip"
    files = {}
    for bundle in BUNDLES:
        if bundle.is_symlink():
            sys.exit(f"Unexpected symlink: {bundle}")
        for path in sorted(bundle.rglob("*")):
            if path.is_symlink():
                sys.exit(f"Unexpected symlink: {path}")
            if path.is_file() and path.name != ".DS_Store":
                files[path.relative_to(bundle.parent).as_posix()] = path

    # Replace the previous ZIP only after checking the newly written archive.
    with NamedTemporaryFile(dir=BUILD, suffix=".zip", delete_on_close=False) as temp:
        temp.close()
        with ZipFile(temp.name, "w", compression=ZIP_DEFLATED) as package:
            for name, path in files.items():
                package.write(path, name)
        with ZipFile(temp.name) as package:
            if set(package.namelist()) != files.keys() or package.testzip() is not None:
                sys.exit("Invalid Cutline ZIP contents.")
            for bundle in BUNDLES:
                prefix = f"{bundle.name}/Contents/"
                for name in ("Info.plist", "MacOS/Cutline", "_CodeSignature/CodeResources"):
                    if prefix + name not in files or not package.getinfo(prefix + name).file_size:
                        sys.exit(f"Missing or empty ZIP entry: {prefix}{name}")
                if not (package.getinfo(prefix + "MacOS/Cutline").external_attr >> 16 & 0o111):
                    sys.exit(f"Missing executable permissions in {bundle.name}.")
        Path(temp.name).replace(archive)
    print(f"Verified {archive} (Cutline.vst3, Cutline.clap)")
    return archive


def number(version):
    if not re.fullmatch(VERSION, version):
        sys.exit(f"Expected X.Y.Z, got {version!r}")
    return tuple(map(int, version.split(".")))


def repository():
    origin = output("git", "remote", "get-url", "origin")
    match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
                         r"([\w.-]+/[\w.-]+?)(?:\.git)?/?", origin)
    if not match:
        sys.exit("Expected a github.com origin (HTTPS or SSH).")
    return match[1]


def previous_release(repo, tag):
    rows = output("gh", "api", f"repos/{repo}/releases", "--paginate",
                  "--jq", ".[] | [.tag_name, .draft] | @tsv")
    if not rows:
        return None
    published = []
    for row in rows.splitlines():
        name, draft = row.split("\t")
        if name == tag:
            sys.exit(f"{tag} already exists on GitHub. Check published and draft releases.")
        if draft == "false" and re.fullmatch("v" + VERSION, name):
            published.append(name)
    if not published:
        sys.exit("No published vX.Y.Z release found. Check existing releases and drafts.")
    previous = max(published, key=lambda name: number(name[1:]))
    if number(tag[1:]) <= number(previous[1:]):
        sys.exit(f"{tag} must be newer than {previous}.")
    return previous


def prepare_notes(notes, tag, previous):
    if notes.is_file():
        print(f"Keeping existing {notes}")
        return
    revisions = "HEAD"
    if previous:
        run("git", "fetch", "--no-tags", "origin", f"refs/tags/{previous}")
        base = output("git", "rev-parse", "FETCH_HEAD^{commit}")
        run("git", "merge-base", "--is-ancestor", base, "HEAD")
        revisions = f"{base}..HEAD"
    changes = output("git", "log", "--format=- %s", revisions)
    notes.parent.mkdir(exist_ok=True)
    with notes.open("x", encoding="utf-8") as file:
        file.write(f"# Cutline {tag}\n\n{DRAFT}\n{changes}\n")


def check_clean():
    if output("git", "status", "--porcelain", "--untracked-files=all"):
        sys.exit("Commit the reviewed changes before publishing.")


def publish(repo, notes, tag, commit, dry_run):
    run("git", "ls-files", "--error-unmatch", notes)
    if notes.is_symlink():
        sys.exit(f"Expected a regular file for {notes}.")
    heading, _, body = notes.read_text(encoding="utf-8").partition("\n")
    title = heading.removeprefix("# ").strip()
    if not heading.startswith("# ") or not title or not body.strip() or DRAFT in heading + body:
        sys.exit(f"Finish the title and description in {notes} before publishing.")
    ref = f"refs/tags/{tag}"
    if output("git", "tag", "--list", tag) and output("git", "rev-parse", ref) != commit:
        sys.exit(f"Local {tag} is not a lightweight tag at HEAD.")
    api = f"repos/{repo}/git"
    run("gh", "api", f"{api}/commits/{commit}", "--silent")
    archive = build_package(tag)
    check_clean()
    if output("git", "rev-parse", "HEAD") != commit:
        sys.exit("HEAD changed during the build.")
    remote = output("gh", "api", f"{api}/matching-refs/tags/{tag}",
                    "--jq", f'.[] | select(.ref == "{ref}") | .object.sha')
    if remote and remote != commit:
        sys.exit(f"GitHub {tag} does not point to {commit}.")
    print(f"{repo} {tag} at {commit}\n{title}\n\n{body.strip()}", flush=True)
    if dry_run:
        return
    if not remote:
        run("gh", "api", "--method", "POST", f"{api}/refs", "--silent",
            "-f", f"ref={ref}", "-f", f"sha={commit}")
    run("gh", "release", "create", tag, archive, "--repo", repo, "--verify-tag",
        "--title", title, "--notes-file", "-", input=body.strip() + "\n", text=True)


def main(argv=None):
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build")
    commands.add_parser("prepare").add_argument("version")
    commands.add_parser("publish").add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    check_build_dir()
    source = CMAKE.read_text(encoding="utf-8")
    project = PROJECT.search(source)
    if not project:
        sys.exit("Cannot read Cutline VERSION from CMakeLists.txt.")
    current = project[1]
    if args.command == "build":
        build_plugins(version=current)
        return

    if args.command == "publish":
        check_clean()
        commit = output("git", "rev-parse", "HEAD")
    version = args.version if args.command == "prepare" else current
    if number(version) < number(current):
        sys.exit(f"Cannot downgrade from {current} to {version}.")
    tag = f"v{version}"
    notes = Path(f"release-notes/{tag}.md")
    repo = repository()
    previous = previous_release(repo, tag)
    if args.command == "prepare":
        prepare_notes(notes, tag, previous)
        if current != version:
            CMAKE.write_text(source[:project.start(1)] + version + source[project.end(1):], encoding="utf-8")
        build_package(tag)
        print(f"Review {notes} and the build results before publishing.")
    else:
        publish(repo, notes, tag, commit, args.dry_run)


if __name__ == "__main__":
    try:
        with CMAKE.open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            main()
    except BlockingIOError:
        sys.exit("Another Cutline build or release task is running.")
    except (OSError, BadZipFile, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
