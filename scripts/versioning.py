"""Two-part release numbers; minor components are integers, never decimals."""
import re


def parse_version(value: str | int) -> tuple[int, int]:
    text = str(value).strip()
    match = re.fullmatch(r"([1-9]\d*)(?:\.(0|[1-9]\d*))?", text)
    if not match:
        raise ValueError(f"Invalid version {text!r}; expected 28 or 28.1 (without V).")
    return int(match[1]), int(match[2] or 0)


def normalize_version(value: str | int) -> str:
    major, minor = parse_version(value)
    return f"{major}.{minor}" if minor else str(major)


def bump_version(value: str | int, level: str = "minor") -> str:
    major, minor = parse_version(value)
    if level == "minor":
        return f"{major}.{minor + 1}"
    if level == "major":
        return str(major + 1)
    raise ValueError("Version bump must be minor or major.")
