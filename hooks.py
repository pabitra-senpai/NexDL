"""MkDocs hook: generate the Supported sites page from data/sites.json."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def on_pre_build(config: dict[str, Any]) -> None:
    docs_dir = Path(config.get("docs_dir", "docs"))
    root = docs_dir.parent
    data = json.loads((root / "data" / "sites.json").read_text(encoding="utf-8"))

    lines = [
        "# Supported sites",
        "",
        "This page is generated from [`data/sites.json`](https://github.com/"
        "pabitra-senpai/NexDL/blob/main/data/sites.json) at build time.",
        "",
        "## Implemented extractors",
        "",
        "| Extractor | Hosts | Method |",
        "| --- | --- | --- |",
    ]
    for site in data.get("implemented", []):
        hosts = ", ".join(f"`{host}`" for host in site.get("hosts", []))
        lines.append(f"| {site.get('name', '')} | {hosts} | {site.get('method', '')} |")

    lines += ["", "## Realistic future targets", ""]
    lines += [f"- `{host}`" for host in data.get("observed_but_not_implemented", [])]
    lines += ["", "## Other known sites", ""]
    lines += [f"- {name}" for name in data.get("other_known_sites", [])]
    lines += [
        "",
        "Not listed? The `generic` extractor still scans pages for JSON-LD, "
        "`og:video`, media elements and direct media URLs. Add a declarative "
        "rule with `--update-rules` (see [Adding an extractor](guides/extractors.md)).",
        "",
    ]
    (docs_dir / "supported-sites.md").write_text("\n".join(lines), encoding="utf-8")
