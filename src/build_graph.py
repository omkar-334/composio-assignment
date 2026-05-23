"""Build a dependency graph by matching tool output schemas to input requirements.

Three strategies, applied in priority order:
  1. Schema match  — tool A's output schema has a field that tool B requires as input
  2. Name match    — param entity name (e.g. thread from thread_id) matches a producer tool name
  3. Desc match    — param description explicitly references another tool/action
"""

import json
import re
from pathlib import Path

import networkx as nx

from config import DATA_DIR

# --- Constants ---

# Params that are always user-provided (not outputs of other tools)
USER_PROVIDED_PARAMS = {
    # GitHub common
    "owner", "repo", "org", "username", "body", "title", "message",
    "content", "description", "name", "emails", "account_urls",
    "branch", "path", "query", "q", "sort", "direction", "per_page",
    "page", "since", "until", "state", "labels", "assignees",
    "milestone", "creator", "mentioned", "type", "permission",
    "role", "affiliation", "visibility", "filter", "accept",
    "media_type", "text", "note", "environment_name", "package_type",
    "package_name", "namespace", "encrypted_value", "key",
    "new_owner", "new_name", "base", "head", "basehead",
    # Google common
    "maxresults", "orderby", "pagetoken", "fields",
    "sendupdates", "calendarid", "timemin", "timemax", "summary",
    "location", "start", "end", "attendees", "subject", "to",
    "cc", "bcc", "htmlbody", "textbody", "supportsalldrives",
    "range", "values", "data", "requests", "resource",
    "newenrichmentitem", "emailaddress",
}

# Output keys too generic to be meaningful for schema matching
GENERIC_OUTPUT_KEYS = {
    "id", "data", "status", "type", "name", "url", "value",
    "properties", "parent", "kind", "limit", "error", "result",
    "response", "body", "title", "description", "created_at", "updated_at",
}

# Tool name verbs that indicate the tool produces/fetches data
PRODUCER_VERBS = {"LIST", "GET", "SEARCH", "CREATE", "FETCH", "FIND"}

# Noise words stripped from tool names when extracting entities
_NOISE_WORDS = {
    "A", "AN", "THE", "FOR", "OF", "IN", "TO", "FROM", "BY",
    "ALL", "REPO", "REPOSITORY", "REPOSITORIES", "ORGANIZATION",
    "ORG", "AUTHENTICATED", "USER", "USERS", "S", "TEAM", "TEAMS",
    "PUBLIC", "PENDING", "SPECIFIC", "GIVEN", "THEIR", "YOUR",
    "OR", "AND", "ON", "WITH", "THAT", "THIS",
}

# Words to skip when extracting keywords from descriptions
_DESC_SKIP_WORDS = {
    "the", "a", "an", "all", "for", "of", "by", "this", "that",
    "from", "e", "g", "or", "and", "api", "endpoint", "action",
    "github", "listing", "getting", "searching", "fetching",
    "creating", "finding", "list", "get", "search", "fetch",
    "create", "find",
}

_VERB_MAP = {
    "listing": "LIST", "list": "LIST",
    "getting": "GET", "get": "GET",
    "searching": "SEARCH", "search": "SEARCH",
    "fetching": "FETCH", "fetch": "FETCH",
    "creating": "CREATE", "create": "CREATE",
    "finding": "FIND", "find": "FIND",
}

_DESC_PATTERNS = [
    r"obtain(?:ed|able)?\s+by\s+listing\s+(.+?)(?:\.|,|;|$)",
    r"obtain(?:ed|able)?\s+by\s+(?:calling|using|querying)\s+(.+?)(?:\.|,|;|$)",
    r"(?:from|via)\s+the\s+'([^']+)'\s+(?:api|endpoint|action|github)",
    r"(?:from|via)\s+the\s+\"([^\"]+)\"\s+(?:api|endpoint|action|github)",
    r"retrieved?\s+(?:from|by)\s+(.+?)(?:\.|,|;|$)",
    r"can\s+be\s+(?:obtained|retrieved|found|gotten)\s+(?:from|by|via)\s+(.+?)(?:\.|,|;|$)",
]


# --- Output schema extraction ---

def _walk_schema_keys(schema: dict, keys: set[str]):
    """Recursively collect property names from a JSON schema."""
    for key, val in schema.get("properties", {}).items():
        if key not in ("error", "successful"):
            keys.add(key.lower())
            if isinstance(val, dict):
                _walk_schema_keys(val, keys)
                items = val.get("items", {})
                if isinstance(items, dict):
                    _walk_schema_keys(items, keys)


def _extract_output_keys(tool: dict) -> set[str]:
    """Get output field names from typed schema + description-quoted fields."""
    keys: set[str] = set()

    # From typed schema
    _walk_schema_keys(tool.get("output_parameters", {}), keys)

    # From description prose (e.g. "fields like 'id', 'tag_name'")
    out_data = (tool.get("output_parameters", {})
                    .get("properties", {})
                    .get("data", {}))
    for match in re.finditer(r"['\"](\w+)['\"]", out_data.get("description", "")):
        keys.add(match.group(1).lower())

    return keys - GENERIC_OUTPUT_KEYS


# --- Input param analysis ---

def _entity_from_param(param: str) -> str | None:
    """Extract entity from param name: 'thread_id' -> 'thread', 'albumId' -> 'album'."""
    for suffix in ("_id", "_ids", "_number", "_sha", "_ref"):
        if param.endswith(suffix):
            return param[:-len(suffix)].lower()
    m = re.match(r"(.+?)(Id|Number|Sha|Ref)$", param)
    if m:
        return re.sub(r"([a-z])([A-Z])", r"\1_\2", m.group(1)).lower()
    return None


def _entity_from_tool_name(tool_name: str) -> str | None:
    """Extract produced entity from a producer tool name (singularized)."""
    stripped = re.sub(r"^(GITHUB|GOOGLESUPER)_", "", tool_name)
    parts = stripped.split("_")
    if not parts or parts[0].upper() not in PRODUCER_VERBS:
        return None

    entity_parts = [p.lower() for p in parts[1:] if p.upper() not in _NOISE_WORDS]
    if not entity_parts:
        return None

    full = "_".join(entity_parts)
    if full.endswith("ies"):
        return full[:-3] + "y"
    if full.endswith("s") and not full.endswith("ss") and not full.endswith("us"):
        return full[:-1]
    return full


def _is_producer(slug: str) -> bool:
    """Check if a tool name indicates it produces/fetches data."""
    stripped = re.sub(r"^(GITHUB|GOOGLESUPER)_", "", slug.upper())
    return stripped.split("_")[0] in PRODUCER_VERBS if stripped else False


def _precursors_from_description(description: str, all_names: set[str]) -> list[str]:
    """Parse a param description for references to other tools."""
    results = []
    desc_lower = description.lower()

    for pattern in _DESC_PATTERNS:
        m = re.search(pattern, desc_lower)
        if not m:
            continue

        hint = m.group(1).strip()
        hint_verb = next((v for w in hint.split() if (v := _VERB_MAP.get(w.lower()))), None)
        keywords = [w.upper() for w in re.findall(r"\w+", hint) if w.lower() not in _DESC_SKIP_WORDS]

        if keywords:
            for name in all_names:
                has_verb = hint_verb is None or hint_verb in name
                if has_verb and all(kw in name for kw in keywords):
                    results.append(name)

    return results


# --- Graph construction ---

def load_tools() -> dict[str, list[dict]]:
    """Load cached tool data."""
    result = {}
    for toolkit in ["googlesuper", "github"]:
        path = DATA_DIR / f"{toolkit}_tools_v2.json"
        if path.exists():
            with open(path) as f:
                result[toolkit] = json.load(f)
    return result


def build_graph(all_tools: dict[str, list[dict]]) -> nx.DiGraph:
    """Build the dependency graph."""
    G = nx.DiGraph()
    tool_names: set[str] = set()
    tools_flat: list[tuple[str, str, dict]] = []  # (slug, toolkit, tool)

    # Indexes
    output_key_index: dict[str, list[str]] = {}   # output_field -> [producer slugs]
    entity_producers: dict[str, list[str]] = {}    # entity -> [producer slugs]

    # Pass 1: index all tools
    for toolkit, tools in all_tools.items():
        for tool in tools:
            slug = tool.get("slug") or tool.get("name", "UNKNOWN")
            tool_names.add(slug)
            tools_flat.append((slug, toolkit, tool))
            G.add_node(slug, toolkit=toolkit, description=tool.get("description", "")[:200])

            if _is_producer(slug):
                for key in _extract_output_keys(tool):
                    output_key_index.setdefault(key, []).append(slug)

            entity = _entity_from_tool_name(slug)
            if entity:
                entity_producers.setdefault(entity, []).append(slug)

    print(f"[graph] {len(tools_flat)} tools | "
          f"{len(output_key_index)} output keys | "
          f"{len(entity_producers)} entity producers")

    # Pass 2: find edges
    edges: list[tuple[str, str, str, str]] = []  # (provider, consumer, param, method)

    for slug, toolkit, tool in tools_flat:
        tk_prefix = slug.split("_")[0].lower()
        params = tool.get("input_parameters", {})
        required = params.get("required") or []
        props = params.get("properties") or {}

        for param in required:
            if param.lower() in USER_PROVIDED_PARAMS:
                continue

            found_schema = False

            # Strategy 1: schema match
            if param.lower() in output_key_index:
                for provider in output_key_index[param.lower()]:
                    if provider != slug and provider.split("_")[0].lower() == tk_prefix:
                        edges.append((provider, slug, param, "schema"))
                        found_schema = True

            # Strategy 2: name match (fallback)
            if not found_schema:
                entity = _entity_from_param(param)
                if entity and entity in entity_producers:
                    for provider in entity_producers[entity]:
                        if provider != slug and provider.split("_")[0].lower() == tk_prefix:
                            edges.append((provider, slug, param, "name"))

            # Strategy 3: description match (always, highest signal)
            desc = props.get(param, {}).get("description", "")
            if desc:
                for provider in _precursors_from_description(desc, tool_names):
                    if provider != slug:
                        edges.append((provider, slug, param, "desc"))

    # Deduplicate, keep highest priority method per edge
    priority = {"desc": 3, "schema": 2, "name": 1}
    best: dict[tuple[str, str, str], str] = {}
    for provider, consumer, param, method in edges:
        key = (provider, consumer, param)
        if key not in best or priority[method] > priority[best[key]]:
            best[key] = method

    for (provider, consumer, param), method in best.items():
        G.add_edge(provider, consumer, param=param, method=method)

    # Remove isolated nodes
    isolates = list(nx.isolates(G))
    G.remove_nodes_from(isolates)

    # Stats
    counts = {"schema": 0, "name": 0, "desc": 0}
    for _, _, d in G.edges(data=True):
        counts[d["method"]] += 1

    print(f"[graph] {G.number_of_nodes()} nodes, {G.number_of_edges()} edges "
          f"({len(isolates)} isolated removed)")
    print(f"[graph] Edges by method: {counts}")
    return G


if __name__ == "__main__":
    G = build_graph(load_tools())
    print("\nSample edges:")
    for u, v, d in list(G.edges(data=True))[:15]:
        print(f"  {u} -> {v} ({d['param']}) [{d['method']}]")
