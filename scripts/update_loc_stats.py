#!/usr/bin/env python3

import argparse
import json
import os
import subprocess
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath


OWNER = "colbas007"
START_MARKER = "<!-- PUBLIC_LOC_STATS:START -->"
END_MARKER = "<!-- PUBLIC_LOC_STATS:END -->"
SOURCE_EXTENSIONS = {
    ".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx",
    ".cs", ".fs", ".go", ".java", ".js", ".jsx", ".kt", ".kts",
    ".lua", ".m", ".mm", ".php", ".ps1", ".psm1", ".py", ".pyi",
    ".rb", ".rs", ".sass", ".scss", ".sh", ".sql", ".swift",
    ".ts", ".tsx", ".vue", ".svelte", ".css", ".html",
}
IGNORED_DIRECTORIES = {
    ".git", ".next", ".nuxt", ".turbo", ".venv", "__pycache__",
    "bin", "build", "coverage", "dist", "generated", "node_modules",
    "obj", "out", "target", "third_party", "vendor", "venv",
}
IGNORED_SUFFIXES = (".min.js", ".min.css")


def line_word(total):
    last_two_digits = total % 100
    if 11 <= last_two_digits <= 14:
        return "строк"

    last_digit = total % 10
    if last_digit == 1:
        return "строка"
    if 2 <= last_digit <= 4:
        return "строки"
    return "строк"


def github_json(url):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "colbas007-public-loc-stats",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def public_repositories():
    repositories = []
    page = 1

    while True:
        url = (
            f"https://api.github.com/users/{OWNER}/repos"
            f"?type=owner&per_page=100&page={page}"
        )
        page_repositories = github_json(url)
        if not isinstance(page_repositories, list):
            raise RuntimeError(f"Unexpected repository response for page {page}")

        repositories.extend(
            repository
            for repository in page_repositories
            if not repository.get("private")
            and not repository.get("fork")
            and repository.get("owner", {}).get("login", "").lower() == OWNER.lower()
        )
        if len(page_repositories) < 100:
            break
        page += 1

    return repositories


def count_source_lines(repository_path):
    tracked_files = subprocess.run(
        ["git", "-C", str(repository_path), "ls-files", "-z"],
        check=True,
        stdout=subprocess.PIPE,
    ).stdout
    total = 0

    for encoded_path in tracked_files.split(b"\0"):
        if not encoded_path:
            continue

        relative_path = PurePosixPath(os.fsdecode(encoded_path))
        if any(part.lower() in IGNORED_DIRECTORIES for part in relative_path.parts):
            continue

        filename = relative_path.name.lower()
        if filename.endswith(IGNORED_SUFFIXES):
            continue
        if relative_path.suffix.lower() not in SOURCE_EXTENSIONS:
            continue

        source_path = repository_path.joinpath(*relative_path.parts)
        if source_path.is_symlink():
            continue

        content = source_path.read_bytes()
        if b"\0" in content:
            continue

        text = content.decode("utf-8", errors="replace")
        total += sum(1 for line in text.splitlines() if line.strip())

    return total


def calculate_total(repositories):
    total = 0
    with tempfile.TemporaryDirectory(prefix="public-loc-stats-") as temporary_directory:
        root = Path(temporary_directory)

        for repository in repositories:
            destination = root / repository["full_name"].replace("/", "__")
            subprocess.run(
                [
                    "git",
                    "clone",
                    "--quiet",
                    "--depth",
                    "1",
                    "--single-branch",
                    repository["clone_url"],
                    str(destination),
                ],
                check=True,
            )
            total += count_source_lines(destination)

    return total


def update_readme(readme_path, total, updated_at):
    readme = readme_path.read_text(encoding="utf-8")
    if readme.count(START_MARKER) != 1 or readme.count(END_MARKER) != 1:
        raise RuntimeError("README must contain exactly one pair of LOC stat markers")

    start = readme.index(START_MARKER)
    end = readme.index(END_MARKER)
    if end < start:
        raise RuntimeError("README LOC stat markers are out of order")

    formatted_total = f"{total:,}".replace(",", " ")
    replacement = (
        f"{START_MARKER}\n"
        f"<p><strong>🏁 Кодовой пробег: {formatted_total} "
        f"{line_word(total)} кода</strong>"
        f"<br /><sub>непустые строки в публичных репозиториях · "
        f"обновлено {updated_at} UTC</sub></p>\n"
        f"{END_MARKER}"
    )
    updated = (
        readme[:start]
        + replacement
        + readme[end + len(END_MARKER):]
    )
    if updated != readme:
        readme_path.write_text(updated, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Calculate the total without editing README.md",
    )
    arguments = parser.parse_args()

    repositories = public_repositories()
    total = calculate_total(repositories)
    print(
        f"Counted {total:,} non-empty source lines "
        f"across {len(repositories)} public repositories."
    )

    if not arguments.dry_run:
        readme_path = Path(__file__).resolve().parent.parent / "README.md"
        update_readme(
            readme_path,
            total,
            datetime.now(timezone.utc).date().isoformat(),
        )


if __name__ == "__main__":
    main()
