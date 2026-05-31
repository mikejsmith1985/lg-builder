"""
Builds Cytoscape.js stylesheets from base node/edge styles combined with
active path overlays (coloured edges + node borders) and domain outline rings.
"""

from graphs import DOMAIN_COLORS, PATH_COLORS

# ── Constants ─────────────────────────────────────────────────────────────────

# Node opacity when it is NOT on any active path (dim everything else)
DIMMED_NODE_OPACITY = 0.2
DIMMED_EDGE_OPACITY = 0.1

# Width (px) for edges that are part of an active path overlay
HIGHLIGHTED_EDGE_WIDTH = 5

# Outline ring drawn outside the node border for domain coloring.
# Outline renders independently of border-color so path and domain overlays coexist.
DOMAIN_OUTLINE_WIDTH  = 6
DOMAIN_OUTLINE_OFFSET = 3  # gap (px) between the border and the outline ring

# ── Base stylesheet ───────────────────────────────────────────────────────────

BASE_STYLESHEET = [
    # ── Nodes ──
    {
        "selector": "node",
        "style": {
            "label": "data(label)",
            "text-wrap": "wrap",
            "text-max-width": "140px",
            "font-size": "11px",
            "font-family": "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
            "background-color": "#1e293b",
            "border-color": "#475569",
            "border-width": 2,
            "color": "#e2e8f0",
            "text-valign": "center",
            "text-halign": "center",
            "padding": "10px",
            "shape": "round-rectangle",
            "width": "label",
            "height": "label",
            "min-width": "90px",
            "min-height": "40px",
        },
    },
    # Compound subgraph containers
    {
        "selector": ".subgraph",
        "style": {
            "background-color": "#0f172a",
            "background-opacity": 0.6,
            "border-color": "#334155",
            "border-width": 1,
            "border-style": "dashed",
            "font-size": "13px",
            "font-weight": "bold",
            "text-valign": "top",
            "text-halign": "center",
            "text-margin-y": "4px",
            "color": "#64748b",
            "padding": "28px",
            "shape": "round-rectangle",
        },
    },
    # ── Node type classes ──
    {"selector": ".ai",       "style": {"background-color": "#172554", "border-color": "#3b82f6", "color": "#93c5fd"}},
    {"selector": ".human",    "style": {"background-color": "#431407", "border-color": "#ea580c", "color": "#fdba74", "shape": "hexagon", "min-width": "100px", "min-height": "50px"}},
    {"selector": ".store",    "style": {"background-color": "#14532d", "border-color": "#22c55e", "color": "#86efac", "shape": "barrel"}},
    {"selector": ".terminal", "style": {"background-color": "#450a0a", "border-color": "#ef4444", "color": "#fca5a5", "shape": "round-rectangle"}},
    {"selector": ".intake",   "style": {"background-color": "#2e1065", "border-color": "#9333ea", "color": "#d8b4fe"}},
    {"selector": ".neutral",  "style": {"background-color": "#1e293b", "border-color": "#64748b", "color": "#cbd5e1"}},
    {"selector": ".ready",    "style": {"background-color": "#14532d", "border-color": "#22c55e", "color": "#86efac", "shape": "round-rectangle"}},
    {"selector": ".channel",  "style": {"background-color": "#7c2d12", "border-color": "#f97316", "color": "#fdba74"}},
    {
        "selector": ".decision",
        "style": {
            "background-color": "#1c1917",
            "border-color": "#ca8a04",
            "color": "#fef08a",
            "shape": "diamond",
            "min-width": "110px",
            "min-height": "70px",
        },
    },
    # ── Edges ──
    {
        "selector": "edge",
        "style": {
            "label": "data(label)",
            "font-size": "9px",
            "font-family": "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
            "curve-style": "bezier",
            "target-arrow-shape": "triangle",
            "line-color": "#334155",
            "target-arrow-color": "#334155",
            "color": "#64748b",
            "text-background-color": "#0f172a",
            "text-background-opacity": 1,
            "text-background-padding": "3px",
            "width": 2,
            "arrow-scale": 1.2,
        },
    },
    # Feedback / dotted edges
    {
        "selector": ".feedback",
        "style": {
            "line-style": "dashed",
            "line-dash-pattern": [6, 3],
            "line-color": "#475569",
            "target-arrow-color": "#475569",
        },
    },
]


# ── Public API ────────────────────────────────────────────────────────────────

def build_stylesheet(diagram_data: dict, active_paths: list, active_domains: list) -> list:
    """
    Assembles a Cytoscape stylesheet by layering path and domain overlays on
    top of BASE_STYLESHEET.

    Domain overlay: adds a coloured outline ring (renders outside the border)
                    so it never conflicts with path border colours.
    Path overlay:   dims everything outside the path, then re-lights path nodes
                    (coloured border) and edges (coloured line, thicker).
                    Applied second so path colours take visual precedence.
    """
    stylesheet = list(BASE_STYLESHEET)

    # Domains applied first — outline ring is separate from path border colour.
    if active_domains:
        stylesheet = _apply_domain_outlines(stylesheet, diagram_data, active_domains)

    if active_paths:
        stylesheet = _apply_path_overlays(stylesheet, diagram_data, active_paths)

    return stylesheet


# ── Private helpers ───────────────────────────────────────────────────────────

def _collect_highlighted_ids(diagram_data: dict, active_paths: list) -> tuple[set, set]:
    """Returns sets of (node_ids, edge_ids) that belong to any active path."""
    highlighted_nodes: set = set()
    highlighted_edges: set = set()
    for path_name in active_paths:
        path = diagram_data["paths"].get(path_name, {})
        highlighted_nodes.update(path.get("nodes", []))
        highlighted_edges.update(path.get("edges", []))
    return highlighted_nodes, highlighted_edges


def _apply_path_overlays(stylesheet: list, diagram_data: dict, active_paths: list) -> list:
    """
    Dims all non-path elements and highlights path elements with their
    respective path colour.
    """
    highlighted_nodes, highlighted_edges = _collect_highlighted_ids(diagram_data, active_paths)

    # Dim everything first
    stylesheet.append({"selector": "node:not(.subgraph)", "style": {"opacity": DIMMED_NODE_OPACITY}})
    stylesheet.append({"selector": "edge",                "style": {"opacity": DIMMED_EDGE_OPACITY}})
    # Keep subgraph containers readable
    stylesheet.append({"selector": ".subgraph",           "style": {"opacity": 0.7}})

    # Restore opacity for all highlighted elements before applying colours
    for node_id in highlighted_nodes:
        stylesheet.append({"selector": f"#{node_id}", "style": {"opacity": 1.0}})
    for edge_id in highlighted_edges:
        stylesheet.append({"selector": f"#{edge_id}", "style": {"opacity": 1.0}})

    # Apply per-path colours — later paths painted on top for shared nodes/edges
    for path_name in active_paths:
        path = diagram_data["paths"].get(path_name, {})
        color = PATH_COLORS.get(path_name, "#ffffff")

        for node_id in path.get("nodes", []):
            stylesheet.append({
                "selector": f"#{node_id}",
                "style": {"border-color": color, "border-width": 4, "opacity": 1.0},
            })

        for edge_id in path.get("edges", []):
            stylesheet.append({
                "selector": f"#{edge_id}",
                "style": {
                    "line-color": color,
                    "target-arrow-color": color,
                    "width": HIGHLIGHTED_EDGE_WIDTH,
                    "opacity": 1.0,
                },
            })

    return stylesheet


def _apply_domain_outlines(stylesheet: list, diagram_data: dict, active_domains: list) -> list:
    """
    Adds a coloured outline ring around nodes in each active domain.
    The outline renders outside the border (controlled by outline-offset), so it
    does not overwrite the node's border-color — path overlays and domain outlines
    can be active simultaneously without visual conflict.
    """
    for domain_name in active_domains:
        domain = diagram_data["domains"].get(domain_name, {})
        color = DOMAIN_COLORS.get(domain_name, "#ffffff")

        for node_id in domain.get("nodes", []):
            stylesheet.append({
                "selector": f"#{node_id}",
                "style": {
                    "outline-color":  color,
                    "outline-width":  DOMAIN_OUTLINE_WIDTH,
                    "outline-style":  "solid",
                    "outline-offset": DOMAIN_OUTLINE_OFFSET,
                    "opacity":        1.0,
                },
            })

    return stylesheet
