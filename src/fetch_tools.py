"""Fetch tool schemas from the Composio REST API."""

import json

import requests

from config import COMPOSIO_API_KEY, DATA_DIR

TOOLS_URL = "https://backend.composio.dev/api/v3/tools"
TOOLKITS = ["googlesuper", "github"]


def fetch_toolkit(toolkit_slug: str) -> list[dict]:
    """Fetch all tools for a toolkit, with local JSON caching."""
    cache_path = DATA_DIR / f"{toolkit_slug}_tools_v2.json"

    if cache_path.exists():
        print(f"[cache] Loading {toolkit_slug} from {cache_path.name}")
        with open(cache_path) as f:
            return json.load(f)

    print(f"[fetch] Fetching {toolkit_slug} from Composio API...")
    items: list[dict] = []
    cursor = None

    while True:
        params = {"toolkit_slug": toolkit_slug, "limit": 100}
        if cursor:
            params["cursor"] = cursor

        resp = requests.get(
            TOOLS_URL,
            headers={"x-api-key": COMPOSIO_API_KEY},
            params=params,
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()

        items.extend(data.get("items", []))
        cursor = data.get("next_cursor")
        if not cursor or not data.get("items"):
            break

    with open(cache_path, "w") as f:
        json.dump(items, f, indent=2)
    print(f"[cache] Saved {len(items)} tools to {cache_path.name}")
    return items


def fetch_all() -> dict[str, list[dict]]:
    """Fetch tools for all configured toolkits."""
    return {tk: fetch_toolkit(tk) for tk in TOOLKITS}


if __name__ == "__main__":
    for tk, tools in fetch_all().items():
        print(f"{tk}: {len(tools)} tools")
