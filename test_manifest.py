"""
Validate MCP manifest against Django Ninja API conventions.
Run: python test_manifest.py

The client API is Django Ninja, and Django does not APPEND_SLASH on POST,
so every path must match the registered route exactly:

- Most collection routes are registered WITH a trailing slash ("/pilots/"),
  so create actions and entity list paths keep the slash.
- Detail routes are registered WITHOUT one ("/pilots/<id>"), so any path
  containing {id} must not end with a slash.
- Some collection routes are registered without a slash (e.g. the flat
  "/campaigns/memberships" route) — mirror the registration, no slash.

GETs to a slash-mismatched path sometimes survive via redirect; POSTs 404.
"""

import json
import sys


def test_manifest():
    with open("manifest.json") as f:
        m = json.load(f)

    errors = []

    for entity, config in m.get("entities", {}).items():
        base_path = config.get("path", "")
        if not base_path.startswith("/"):
            errors.append(f"{entity}: base path '{base_path}' must start with /")

        for action, aconfig in config.get("actions", {}).items():
            path = aconfig.get("path", "")
            method = aconfig.get("method", "")

            if "{id}" in path and path.endswith("/"):
                errors.append(
                    f"{entity}.{action}: {method} '{path}' has a trailing slash — "
                    "Ninja detail routes are registered without one and would 404"
                )

    if errors:
        print(f"FAILED: {len(errors)} issues found:\n")
        for e in errors:
            print(f"  ✗ {e}")
        return 1
    else:
        print(f"OK: all paths valid ({len(m.get('entities', {}))} entities checked)")
        return 0


if __name__ == "__main__":
    sys.exit(test_manifest())
