"""Offline documentation and release-artifact checks."""

import argparse
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path


class HtmlLinks(HTMLParser):
    """Collect README assets and navigation written as GitHub-supported HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.targets: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.targets.extend(value for key, value in attrs if key in {"href", "src"} and value)


def check_docs(root: Path) -> None:
    for path in [root / "README.md", root / "CONTRIBUTING.md", *(root / "docs").glob("*.md")]:
        text = path.read_text(encoding="utf-8")
        html = HtmlLinks()
        html.feed(text)
        targets = re.findall(r"\]\(([^)]+)\)", text) + html.targets
        for target in targets:
            if target.startswith(("https://", "http://", "#", "mailto:")):
                continue
            target = target.split("#")[0]
            if not (path.parent / target).exists():
                raise ValueError(f"Broken documentation link: {path.name}: {target}")


def check_wheel(path: Path) -> None:
    with zipfile.ZipFile(path) as wheel:
        names = wheel.namelist()
        for name in names:
            if not (name.startswith(("jobmailgate/", "jobtracker/")) or ".dist-info/" in name):
                raise ValueError(f"Unexpected wheel member: {name}")
            if name.endswith((".json", ".jsonl", ".sqlite3", ".xlsx", ".pyc")):
                raise ValueError(f"Private data or cache in wheel: {name}")
        if not any(name.endswith(".dist-info/entry_points.txt") for name in names):
            raise ValueError("Console entrypoint missing")
        if not any(name.endswith("/LICENSE") for name in names):
            raise ValueError("License missing from wheel")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--wheel", type=Path)
    args = parser.parse_args()
    check_docs(Path(__file__).resolve().parents[1])
    if args.wheel:
        check_wheel(args.wheel)
    print("Repository checks passed.")


if __name__ == "__main__":
    main()
