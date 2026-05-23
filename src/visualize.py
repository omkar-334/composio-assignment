"""Render the dependency graph as an interactive HTML file using pyvis."""

import networkx as nx
from pyvis.network import Network

from config import OUTPUT_DIR

TOOLKIT_COLORS = {
    "googlesuper": "#4285F4",
    "github": "#24292e",
}


def visualize(G: nx.DiGraph, output_path: str | None = None) -> str:
    """Render graph to an interactive HTML file. Returns the output path."""
    if output_path is None:
        output_path = str(OUTPUT_DIR / "dep_graph.html")

    net = Network(
        height="900px",
        width="100%",
        directed=True,
        bgcolor="#ffffff",
        font_color="#333333",
        notebook=False,
    )

    net.set_options("""
    {
      "physics": {
        "forceAtlas2Based": {
          "gravitationalConstant": -100,
          "centralGravity": 0.01,
          "springLength": 200,
          "springConstant": 0.02
        },
        "solver": "forceAtlas2Based",
        "stabilization": { "iterations": 200 }
      },
      "edges": {
        "arrows": { "to": { "enabled": true, "scaleFactor": 0.8 } },
        "color": { "inherit": false, "color": "#999999" },
        "smooth": { "type": "curvedCW", "roundness": 0.15 },
        "font": { "size": 10, "color": "#666666", "strokeWidth": 0 }
      },
      "nodes": {
        "shape": "dot",
        "font": { "size": 11, "face": "monospace" },
        "scaling": { "min": 10, "max": 30 }
      },
      "interaction": {
        "hover": true,
        "tooltipDelay": 100,
        "navigationButtons": true,
        "keyboard": true
      }
    }
    """)

    for node, data in G.nodes(data=True):
        toolkit = data.get("toolkit", "unknown")
        color = TOOLKIT_COLORS.get(toolkit, "#888888")
        degree = G.in_degree(node) + G.out_degree(node)
        size = max(10, min(30, 10 + degree * 3))
        label = node.replace("GOOGLESUPER_", "G:").replace("GITHUB_", "GH:")

        precursors = [f"  <- {p} ({G.edges[p, node].get('param', '?')})"
                      for p in G.predecessors(node)]
        dependents = [f"  -> {s} ({G.edges[node, s].get('param', '?')})"
                      for s in G.successors(node)]

        tooltip = f"{node}\n{data.get('description', '')}\n\nToolkit: {toolkit}"
        if precursors:
            tooltip += f"\n\nPrecursors ({len(precursors)}):\n" + "\n".join(precursors)
        else:
            tooltip += "\n\nPrecursors: none"
        if dependents:
            tooltip += f"\n\nDependents ({len(dependents)}):\n" + "\n".join(dependents)
        else:
            tooltip += "\n\nDependents: none"

        net.add_node(node, label=label, title=tooltip, color=color, size=size)

    for u, v, data in G.edges(data=True):
        param = data.get("param", "")
        net.add_edge(u, v, title=param, label=param)

    net.save_graph(output_path)
    print(f"[viz] Saved to {output_path}")
    return output_path
