"""
Interactive SDLC Diagram Viewer — Dash application.

Renders AI-Augmented SDLC diagrams with toggleable path overlays
(Happy / HITL / Rejected) and domain coloring (Business / Dev / Convergence).
Run with: python app.py   →  http://localhost:8052
"""

import dash
import dash_cytoscape as cyto
from dash import Input, Output, dcc, html

from graphs import DIAGRAMS, DOMAIN_COLORS, PATH_COLORS
from styles import build_stylesheet

# Load dagre layout engine (required for directed-graph ranking)
cyto.load_extra_layouts()

app = dash.Dash(
    __name__,
    title="SDLC Diagram Viewer",
    meta_tags=[{"name": "viewport", "content": "width=device-width, initial-scale=1"}],
)

# ── Design tokens ─────────────────────────────────────────────────────────────

COLOR_BG_APP    = "#0f172a"
COLOR_BG_PANEL  = "#1e293b"
COLOR_BORDER    = "#334155"
COLOR_TEXT      = "#e2e8f0"
COLOR_TEXT_MUTED = "#94a3b8"
COLOR_ACCENT    = "#3b82f6"

FONT_STACK = "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif"
HEADER_HEIGHT_PX = 60
PANEL_WIDTH_PX   = 260


# ── Component builders ────────────────────────────────────────────────────────

def build_header() -> html.Div:
    """Top bar with app title and diagram title (updated by callback)."""
    return html.Div(
        id="header",
        children=[
            html.Div([
                html.Span("SDLC", style={"color": COLOR_ACCENT, "fontWeight": "700"}),
                html.Span(" Diagram Viewer", style={"color": COLOR_TEXT, "fontWeight": "400"}),
            ], style={"fontSize": "18px", "letterSpacing": "-0.02em"}),
            html.Span(id="header-subtitle", style={"color": COLOR_TEXT_MUTED, "fontSize": "13px"}),
        ],
        style={
            "height": f"{HEADER_HEIGHT_PX}px",
            "display": "flex",
            "alignItems": "center",
            "justifyContent": "space-between",
            "padding": "0 24px",
            "backgroundColor": COLOR_BG_PANEL,
            "borderBottom": f"1px solid {COLOR_BORDER}",
            "fontFamily": FONT_STACK,
            "flexShrink": 0,
        },
    )


def build_section_label(text: str) -> html.P:
    """Small uppercase section header for the control panel."""
    return html.P(text, style={
        "color": COLOR_TEXT_MUTED,
        "fontSize": "10px",
        "fontWeight": "600",
        "textTransform": "uppercase",
        "letterSpacing": "0.1em",
        "margin": "0 0 10px 0",
    })


def build_path_dot(color: str, label: str) -> html.Div:
    """Coloured dot + label for checklist entries."""
    return html.Span([
        html.Span(style={
            "display": "inline-block",
            "width": "10px",
            "height": "10px",
            "borderRadius": "50%",
            "backgroundColor": color,
            "marginRight": "8px",
            "verticalAlign": "middle",
        }),
        label,
    ])


def build_control_panel() -> html.Div:
    """Left-hand panel: diagram selector, path toggles, domain toggles, legend."""
    divider = html.Hr(style={"borderColor": COLOR_BORDER, "margin": "18px 0"})

    return html.Div(
        children=[
            # Diagram selector
            build_section_label("Diagram"),
            dcc.RadioItems(
                id="diagram-selector",
                options=[
                    {"label": "SDLC Vision",      "value": "lifecycle-overview"},
                    {"label": "Early Adoption",    "value": "lifecycle-early"},
                    {"label": "Intake Detail",     "value": "intake-detail"},
                ],
                value="lifecycle-overview",
                labelStyle={"display": "block", "marginBottom": "8px", "cursor": "pointer",
                            "color": COLOR_TEXT, "fontSize": "13px"},
                inputStyle={"marginRight": "8px", "accentColor": COLOR_ACCENT},
            ),
            divider,

            # Path overlays
            build_section_label("Path Overlays"),
            dcc.Checklist(
                id="path-toggles",
                options=[
                    {"label": build_path_dot(PATH_COLORS["happy"],    "Happy Path"),    "value": "happy"},
                    {"label": build_path_dot(PATH_COLORS["hitl"],     "HITL Path"),     "value": "hitl"},
                    {"label": build_path_dot(PATH_COLORS["rejected"],  "Rejected Path"), "value": "rejected"},
                ],
                value=["happy"],  # Happy path shown by default, per product requirement
                labelStyle={"display": "block", "marginBottom": "10px", "cursor": "pointer",
                            "color": COLOR_TEXT, "fontSize": "13px"},
                inputStyle={"marginRight": "8px", "accentColor": COLOR_ACCENT},
            ),
            divider,

            # Domain coloring
            build_section_label("Domain Coloring"),
            dcc.Checklist(
                id="domain-toggles",
                options=[
                    {"label": build_path_dot(DOMAIN_COLORS["business"],    "Business"),    "value": "business"},
                    {"label": build_path_dot(DOMAIN_COLORS["dev"],         "Development"), "value": "dev"},
                    {"label": build_path_dot(DOMAIN_COLORS["convergence"], "Convergence"), "value": "convergence"},
                ],
                value=[],
                labelStyle={"display": "block", "marginBottom": "10px", "cursor": "pointer",
                            "color": COLOR_TEXT, "fontSize": "13px"},
                inputStyle={"marginRight": "8px", "accentColor": COLOR_ACCENT},
            ),
            divider,

            # Reset zoom button
            html.Button(
                "Reset View",
                id="btn-reset",
                n_clicks=0,
                style={
                    "width": "100%",
                    "padding": "8px",
                    "backgroundColor": "#1e3a5f",
                    "color": "#93c5fd",
                    "border": f"1px solid {COLOR_ACCENT}",
                    "borderRadius": "6px",
                    "cursor": "pointer",
                    "fontSize": "12px",
                    "fontFamily": FONT_STACK,
                    "marginBottom": "18px",
                },
            ),
            divider,

            # Legend
            build_section_label("Node Types"),
            *[
                html.Div([
                    html.Span(style={
                        "display": "inline-block",
                        "width": "12px", "height": "12px",
                        "backgroundColor": bg,
                        "border": f"2px solid {border}",
                        "borderRadius": "3px",
                        "marginRight": "8px",
                        "verticalAlign": "middle",
                    }),
                    html.Span(label, style={"color": COLOR_TEXT_MUTED, "fontSize": "11px"}),
                ], style={"marginBottom": "6px"})
                for bg, border, label in [
                    ("#172554", "#3b82f6", "AI Agent"),
                    ("#431407", "#ea580c", "Human Checkpoint"),
                    ("#14532d", "#22c55e", "Work Item Store"),
                    ("#2e1065", "#9333ea", "Submission Channel"),
                    ("#450a0a", "#ef4444", "Auto-Rejected"),
                ]
            ],
        ],
        style={
            "width": f"{PANEL_WIDTH_PX}px",
            "minWidth": f"{PANEL_WIDTH_PX}px",
            "padding": "20px 18px",
            "backgroundColor": COLOR_BG_PANEL,
            "borderRight": f"1px solid {COLOR_BORDER}",
            "height": f"calc(100vh - {HEADER_HEIGHT_PX}px)",
            "overflowY": "auto",
            "boxSizing": "border-box",
            "fontFamily": FONT_STACK,
        },
    )


def build_diagram_pane() -> html.Div:
    """The Cytoscape graph canvas with a fit-to-view help hint."""
    return html.Div(
        children=[
            cyto.Cytoscape(
                id="diagram",
                layout={"name": "dagre", "rankDir": "LR"},
                style={"width": "100%", "height": "100%"},
                elements=[],
                stylesheet=[],
                minZoom=0.1,
                maxZoom=4.0,
                autoungrabify=False,
                userZoomingEnabled=True,
                userPanningEnabled=True,
                responsive=True,
            ),
            html.Div(
                "Scroll to zoom · Drag to pan · Drag nodes to rearrange",
                style={
                    "position": "absolute",
                    "bottom": "14px",
                    "right": "18px",
                    "color": COLOR_TEXT_MUTED,
                    "fontSize": "11px",
                    "fontFamily": FONT_STACK,
                    "pointerEvents": "none",
                },
            ),
        ],
        style={
            "flex": 1,
            "position": "relative",
            "height": f"calc(100vh - {HEADER_HEIGHT_PX}px)",
            "backgroundColor": COLOR_BG_APP,
            "overflow": "hidden",
        },
    )


# ── App layout ────────────────────────────────────────────────────────────────

app.layout = html.Div(
    children=[
        build_header(),
        html.Div(
            children=[build_control_panel(), build_diagram_pane()],
            style={"display": "flex", "height": f"calc(100vh - {HEADER_HEIGHT_PX}px)"},
        ),
    ],
    style={
        "fontFamily": FONT_STACK,
        "backgroundColor": COLOR_BG_APP,
        "height": "100vh",
        "overflow": "hidden",
        "margin": 0,
        "padding": 0,
    },
)


# ── Callbacks ─────────────────────────────────────────────────────────────────

@app.callback(
    Output("diagram",          "elements"),
    Output("diagram",          "stylesheet"),
    Output("diagram",          "layout"),
    Output("header-subtitle",  "children"),
    Input("diagram-selector",  "value"),
    Input("path-toggles",      "value"),
    Input("domain-toggles",    "value"),
)
def update_diagram(selected_diagram: str, active_paths: list, active_domains: list):
    """
    Rebuilds diagram elements, stylesheet, and layout whenever the user changes
    the diagram, path overlays, or domain coloring.
    """
    diagram_data = DIAGRAMS[selected_diagram]
    elements     = diagram_data["nodes"] + diagram_data["edges"]
    stylesheet   = build_stylesheet(
        diagram_data,
        active_paths   or [],
        active_domains or [],
    )
    layout    = diagram_data["layout"]
    subtitle  = diagram_data["title"]
    return elements, stylesheet, layout, subtitle


@app.callback(
    Output("diagram", "zoom"),
    Output("diagram", "pan"),
    Input("btn-reset", "n_clicks"),
    prevent_initial_call=True,
)
def reset_view(_n_clicks: int):
    """Returns the graph to default zoom and pan when the Reset View button is clicked."""
    return 1.0, {"x": 0, "y": 0}


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app.run(debug=True, port=8052)
