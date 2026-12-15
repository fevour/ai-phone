"""Update keys in a ``.env`` file without disturbing comments or other lines."""

from __future__ import annotations

import json
import re
from pathlib import Path

_KEY_LINE = re.compile(r"^(\s*(?:export\s+)?)([A-Za-z_][A-Za-z0-9_]*)(\s*=\s*)(.*)$")


def quote_env_value(value: object) -> str:
    """Render a value safely for python-dotenv (quotes only when needed)."""
    text = "" if value is None else str(value)
    if text == "" or re.search(r"""[\s#"'$\\\n\r]""", text):
        # JSON escaping is close enough to dotenv's double-quote escapes.
        return json.dumps(text)
    return text


def update_env(path: Path | str, updates: dict[str, object | None]) -> Path:
    """Set (or delete, when value is ``None``) keys in ``path``.

    Existing comments and unrelated lines are preserved. Missing keys are
    appended at the end. The file is written atomically.
    """
    target = Path(path)
    existing = target.read_text(encoding="utf-8").splitlines() if target.exists() else []
    remaining = dict(updates)
    output: list[str] = []

    for line in existing:
        match = _KEY_LINE.match(line)
        if match and match.group(2) in remaining:
            key = match.group(2)
            value = remaining.pop(key)
            if value is None:
                continue
            output.append(f"{match.group(1)}{key}={quote_env_value(value)}")
        else:
            output.append(line)

    if remaining:
        if output and output[-1].strip():
            output.append("")
        output.append("# Updated by the TalkMe web interface")
        for key, value in remaining.items():
            if value is not None:
                output.append(f"{key}={quote_env_value(value)}")

    target.write_text("\n".join(output).rstrip("\n") + "\n", encoding="utf-8")
    return target
