#!/usr/bin/env python3
"""Validate and query the non-secret RustDesk trusted-device registry."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

ALIAS = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
REQUIRED = {"alias", "rustdesk_id", "os", "handoff_repo", "enabled"}
VALID_OS = {"linux", "macos", "windows"}


def load_registry(path: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read device registry: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("devices"), list):
        raise ValueError("Registry must contain version 1 and a devices list.")
    result: dict[str, dict[str, Any]] = {}
    for device in data["devices"]:
        if not isinstance(device, dict) or set(device) != REQUIRED:
            raise ValueError("Each device must contain exactly alias, rustdesk_id, os, handoff_repo, enabled.")
        alias = device["alias"]
        if not isinstance(alias, str) or not ALIAS.fullmatch(alias) or alias in result:
            raise ValueError("Device aliases must be unique lowercase hyphenated names.")
        if not isinstance(device["rustdesk_id"], str) or not device["rustdesk_id"].strip():
            raise ValueError(f"Device {alias} has no RustDesk ID.")
        if device["os"] not in VALID_OS or not isinstance(device["handoff_repo"], str) or not device["handoff_repo"].strip() or not isinstance(device["enabled"], bool):
            raise ValueError(f"Device {alias} has invalid fields.")
        result[alias] = device
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("registry", type=Path)
    parser.add_argument("alias", nargs="?")
    args = parser.parse_args()
    devices = load_registry(args.registry.expanduser())
    if args.alias:
        device = devices.get(args.alias)
        if not device or not device["enabled"]:
            raise SystemExit(f"No enabled trusted device named: {args.alias}")
        print(json.dumps(device, indent=2))
    else:
        for alias, device in sorted(devices.items()):
            print(f"{alias}\t{'enabled' if device['enabled'] else 'disabled'}\t{device['os']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
