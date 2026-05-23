"""Main entrypoint: fetch tools, build dependency graph, visualize."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from fetch_tools import fetch_all
from build_graph import build_graph
from visualize import visualize


def main():
    print("=" * 60)
    print("Composio Tool Dependency Graph Builder")
    print("=" * 60)

    print("\n--- Fetching tool schemas ---")
    all_tools = fetch_all()
    for tk, tools in all_tools.items():
        print(f"  {tk}: {len(tools)} tools")

    print("\n--- Building dependency graph ---")
    G = build_graph(all_tools)

    print("\n--- Visualizing ---")
    output_path = visualize(G)

    print(f"\nDone! Open {output_path} in your browser.")


if __name__ == "__main__":
    main()
