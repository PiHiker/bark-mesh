"""Validate local documentation links and anchors without network access."""
from functools import lru_cache
from pathlib import Path
import re
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r'(?:\]\(|(?:href|src)=")([^\s)"]+)')


def prose(file):
    fence = None
    for i, line in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
        if fence:
            if line.startswith(fence):
                fence = None
        elif line.startswith(("~~~", "```")):
            fence = line[:3]
        else:
            yield i, line


@lru_cache(None)
def anchors(file):
    seen = set()
    for _, line in prose(file):
        if m := re.match(r"^#{1,6} (.+)$", line):
            title = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", m[1])
            slug = re.sub(r"[^\w\s-]", "", title.strip().lower()).replace(" ", "-")
            anchor, n = slug, 0
            while anchor in seen:
                n += 1
                anchor = f"{slug}-{n}"
            seen.add(anchor)
    return seen


def main():
    errors = count = 0
    for pattern in ("*.md", ".github/**/*.md", "docs/*.md", "docs/results/*.md"):
        for file in sorted(ROOT.glob(pattern)):
            for i, line in prose(file):
                for link in LINK.findall(line):
                    if re.match(r"^[a-zA-Z][\w+.-]*:", link):
                        continue
                    path, _, anchor = link.partition("#")
                    target = (file.parent / unquote(path)).resolve() if path else file
                    count += 1
                    if (not target.is_relative_to(ROOT) or not target.exists() or
                            (anchor and target.suffix == ".md" and unquote(anchor) not in anchors(target))):
                        print(f"{file.relative_to(ROOT)}:{i}  {link}")
                        errors += 1
    print(f"{count} local links checked, {errors} unresolved")
    return int(errors != 0)


if __name__ == "__main__":
    raise SystemExit(main())
