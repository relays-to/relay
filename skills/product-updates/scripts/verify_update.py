#!/usr/bin/env python3
"""Validate a relay product update in the station log format."""

import re
import struct
import sys
from pathlib import Path

REQUIRED_KEYS = ("name", "description", "image", "author", "date", "modified_at")
EXPECTED_SIZE = (1280, 640)
IMAGE_PATTERN = re.compile(
    r'<img src="\{%\s*static\s+[\'"]([^\'"]+)[\'"]\s*%\}" alt="([^"]*)"'
    r'(?: width="\d+")?>'
)
HEADLINE_PATTERN = re.compile(
    r"^# relay station log, stardate \d{4}\.\d{3}$",
    re.MULTILINE,
)
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
SLUG_PATTERN = re.compile(r"\d{4}-\d{2}")
# mdformat rewrites `---` as a long underscore run, so accept either form.
DIVIDER_PATTERN = re.compile(r"^(?:-{3,}|\*{3,}|_{3,})$")
INTERNAL_LINK_PATTERN = re.compile(r'(?:\]\(|href=")https?://relays\.to/')
BANNED = {"\u2014": "em dash", "\u2013": "en dash", ";": "semicolon"}


class NotAPngError(ValueError):
    """Signal a file that does not start with a PNG header."""


def report(message: str) -> None:
    """Write one line to standard output."""
    sys.stdout.write(f"{message}\n")


def read_png_size(path: Path) -> tuple[int, int]:
    """Return the pixel size of a PNG without an image library."""
    with path.open("rb") as handle:
        header = handle.read(24)
    if header[:8] != b"\x89PNG\r\n\x1a\n":
        raise NotAPngError
    return struct.unpack(">II", header[16:24])


def strip_code(text: str) -> str:
    """Return text with fenced blocks and inline code removed."""
    fence = "`" * 3
    text = re.sub(f"{fence}.*?{fence}", "", text, flags=re.DOTALL)
    return re.sub(r"`[^`]*`", "", text)


def mark_prose_lines(lines: list[str]) -> list[bool]:
    """Mark lines that are outside fenced code blocks."""
    prose_lines = []
    in_fence = False
    for line in lines:
        if line.strip().startswith("```"):
            prose_lines.append(False)
            in_fence = not in_fence
        else:
            prose_lines.append(not in_fence)
    return prose_lines


def read_frontmatter(
    lines: list[str],
) -> tuple[dict[str, str], list[str], list[str]]:
    """Return the metadata, the body lines, and any structure problems."""
    if not lines or lines[0].strip() != "---":
        return {}, lines, ["missing frontmatter"]
    try:
        end_index = next(
            index for index in range(1, len(lines)) if lines[index].strip() == "---"
        )
    except StopIteration:
        return {}, lines, ["unterminated frontmatter"]
    metadata: dict[str, str] = {}
    for line in lines[1:end_index]:
        key, separator, value = line.partition(":")
        if separator:
            metadata[key.strip()] = value.strip()
    return metadata, lines[end_index + 1 :], []


def resolve_static_path(markdown_path: Path, source: str) -> Path:
    """Resolve an app static path from a product update."""
    repo_root = markdown_path.parent.parent.parent
    return (repo_root / "captains_log" / "static" / source).resolve()


def check_image(image_path: Path, label: str, problems: list[str]) -> None:
    """Record a missing image, a non-PNG file, or a wrong size."""
    if not image_path.is_file():
        problems.append(f"missing image: {label}")
        return
    try:
        size = read_png_size(image_path)
    except NotAPngError:
        problems.append(f"{label}: not a PNG file")
        return
    if size != EXPECTED_SIZE:
        width, height = size
        problems.append(f"{label} is {width}x{height}, expected 1280x640")


def check_frontmatter(
    metadata: dict[str, str],
    path: Path,
    problems: list[str],
) -> None:
    """Require the metadata keys and a PNG for the social image."""
    problems.extend(
        f"frontmatter is missing {key}"
        for key in REQUIRED_KEYS
        if not metadata.get(key)
    )
    date = metadata.get("date", "")
    if date and not DATE_PATTERN.fullmatch(date):
        problems.append("frontmatter date must be YYYY-MM-DD")
    modified_at = metadata.get("modified_at", "")
    if modified_at and not DATE_PATTERN.fullmatch(modified_at):
        problems.append("frontmatter modified_at must be YYYY-MM-DD")
    image = metadata.get("image", "")
    if image and not image.startswith("captains_log/"):
        problems.append("frontmatter image must start with captains_log/")
    elif image:
        check_image(resolve_static_path(path, image), image, problems)


def check_headline(body: str, problems: list[str]) -> None:
    """Require the stardate headline."""
    if not HEADLINE_PATTERN.search(body):
        problems.append("missing the relay station log headline")


def check_section_images(
    body_lines: list[str],
    prose_lines: list[bool],
    heading_indexes: list[int],
    problems: list[str],
) -> None:
    """Require a screenshot above every heading."""
    non_empty = [
        (index, line.strip())
        for index, line in enumerate(body_lines)
        if prose_lines[index] and line.strip()
    ]
    for index in heading_indexes:
        before = [line for line_index, line in non_empty if line_index < index]
        if not before or not IMAGE_PATTERN.fullmatch(before[-1]):
            title = body_lines[index].removeprefix("## ")
            problems.append(f"section '{title}' does not start with an image")


def check_section_titles(heading_lines: list[str], problems: list[str]) -> None:
    """Require a title only, with no stardate, on each section heading."""
    problems.extend(
        f"section heading repeats the stardate: {line}"
        for line in heading_lines
        if re.match(r"^## Stardate\b", line)
    )


def check_images(path: Path, body: str, problems: list[str]) -> None:
    """Require alt text, a file, and the exact size for every image."""
    for source, alt_text in IMAGE_PATTERN.findall(body):
        if not alt_text.strip():
            problems.append(f"image {source} has no alt text")
        check_image(resolve_static_path(path, source), source, problems)


def get_last_body_line(body_lines: list[str], prose_lines: list[bool]) -> str:
    """Return the last line outside a fenced block."""
    return next(
        (
            body_lines[index].strip()
            for index in range(len(body_lines) - 1, -1, -1)
            if prose_lines[index] and body_lines[index].strip()
        ),
        "",
    )


def check_dividers(
    body_lines: list[str],
    prose_lines: list[bool],
    heading_indexes: list[int],
    problems: list[str],
) -> None:
    """Require one divider per gap and no divider at the end."""
    dividers = [
        index
        for index, line in enumerate(body_lines)
        if prose_lines[index] and DIVIDER_PATTERN.fullmatch(line.strip())
    ]
    expected_count = len(heading_indexes) - 1
    if len(dividers) != expected_count:
        problems.append(
            f"expected {expected_count} section dividers, found {len(dividers)}"
        )
    last = get_last_body_line(body_lines, prose_lines)
    if DIVIDER_PATTERN.fullmatch(last):
        problems.append("the file ends with a divider")
    elif last != "relay station out.":
        problems.append("the file does not end with 'relay station out.'")


def check_links(body: str, problems: list[str]) -> None:
    """Require the url tag for internal links."""
    problems.extend(
        f"internal link hard-codes the site: {match.group(0)}"
        for match in INTERNAL_LINK_PATTERN.finditer(body)
    )


def check_prose(text: str, problems: list[str]) -> None:
    """Record banned punctuation in prose, ignoring code."""
    prose = strip_code(text)
    problems.extend(
        f"found a {name}" for character, name in BANNED.items() if character in prose
    )


def get_first_paragraph(lines: list[str], prose_lines: list[bool]) -> str:
    """Return the first paragraph after the H1."""
    heading = next(
        (
            index
            for index, line in enumerate(lines)
            if prose_lines[index] and line.startswith("# ")
        ),
        -1,
    )
    start_index = next(
        (
            index
            for index in range(heading + 1, len(lines))
            if prose_lines[index] and lines[index].strip()
        ),
        len(lines),
    )
    end_index = next(
        (
            index
            for index in range(start_index, len(lines))
            if prose_lines[index] and not lines[index].strip()
        ),
        len(lines),
    )
    return " ".join(
        lines[index].strip()
        for index in range(start_index, end_index)
        if prose_lines[index] and lines[index].strip()
    )


def get_section_titles(heading_lines: list[str]) -> set[str]:
    """Return the title of each section heading."""
    return {
        line.removeprefix("## ").strip().lower()
        for line in heading_lines
        if not line.startswith("## Supplemental log")
    }


def check_fresh_hooks(
    path: Path,
    body_lines: list[str],
    prose_lines: list[bool],
    heading_lines: list[str],
    problems: list[str],
) -> None:
    """Reject an intro or section title reused from an earlier update."""
    current_intro = " ".join(
        get_first_paragraph(body_lines, prose_lines).split()
    ).lower()
    current_titles = get_section_titles(heading_lines)
    earlier_paths = [
        earlier
        for earlier in sorted(path.parent.glob("*.md"))
        if earlier.resolve() != path.resolve()
    ]
    for earlier in earlier_paths:
        earlier_lines = earlier.read_text(encoding="utf-8").splitlines()
        _, earlier_body, _ = read_frontmatter(earlier_lines)
        earlier_prose_lines = mark_prose_lines(earlier_body)
        earlier_intro = " ".join(
            get_first_paragraph(earlier_body, earlier_prose_lines).split()
        )
        if current_intro and current_intro == earlier_intro.lower():
            problems.append(f"intro repeats {earlier.name}")
        earlier_headings = [
            line
            for index, line in enumerate(earlier_body)
            if earlier_prose_lines[index] and line.startswith("## ")
        ]
        problems.extend(
            f"section title repeats {earlier.name}: {title}"
            for title in sorted(current_titles & get_section_titles(earlier_headings))
        )


def report_result(
    path: Path,
    section_count: int,
    screenshot_count: int,
    problems: list[str],
) -> int:
    """Print every problem or the summary, and return the exit code."""
    if problems:
        for problem in problems:
            report(f"FAIL {problem}")
        return 1
    report(f"OK {path.name}: {section_count} sections, {screenshot_count} screenshots")
    report("OK frontmatter, headline, image-before-headline, 1280x640, dividers, links")
    report("OK no em dashes, no en dashes, no semicolons, closing line")
    return 0


def main() -> int:
    if len(sys.argv) != 2:
        report("usage: verify_update.py <path-to-update.md>")
        return 2

    path = Path(sys.argv[1])
    if not path.is_file():
        report(f"FAIL {path} not found")
        return 1

    text = path.read_text(encoding="utf-8")
    metadata, body_lines, problems = read_frontmatter(text.splitlines())
    check_frontmatter(metadata, path, problems)

    prose_lines = mark_prose_lines(body_lines)
    body = "\n".join(
        line for index, line in enumerate(body_lines) if prose_lines[index]
    )
    check_headline(body, problems)

    heading_indexes = [
        index
        for index, line in enumerate(body_lines)
        if prose_lines[index] and line.startswith("## ")
    ]
    if not heading_indexes:
        problems.append("no sections found")
    check_section_images(body_lines, prose_lines, heading_indexes, problems)
    check_section_titles([body_lines[index] for index in heading_indexes], problems)
    check_images(path, body, problems)
    check_dividers(body_lines, prose_lines, heading_indexes, problems)
    check_links(body, problems)
    check_fresh_hooks(
        path,
        body_lines,
        prose_lines,
        [body_lines[index] for index in heading_indexes],
        problems,
    )
    check_prose(text, problems)

    if SLUG_PATTERN.fullmatch(path.stem) is None:
        problems.append(f"file name '{path.name}' should look like YYYY-MM.md")

    return report_result(
        path,
        len(heading_indexes),
        len(IMAGE_PATTERN.findall(body)),
        problems,
    )


if __name__ == "__main__":
    raise SystemExit(main())
