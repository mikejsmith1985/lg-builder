"""
Static site build script for the SDLC Diagram Viewer.

Scans diagrams/*.md, parses each file's Mermaid block + YAML frontmatter,
and emits a dist/ directory containing index.html, app.js, styles.css, and
diagrams-data.js (the generated graph data the JS app reads at runtime).

Usage:
    python build.py                 # builds into diagrams-viewer/dist/
    python build.py --out ./custom  # custom output directory
"""

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    print("ERROR: pyyaml is required. Run: pip install pyyaml")
    sys.exit(1)

# ── Colour tokens (must match src/app.js) ────────────────────────────────────

PATH_COLORS = {
    "happy":    "#22c55e",
    "hitl":     "#f59e0b",
    "rejected": "#ef4444",
}

DOMAIN_COLORS = {
    "business":    "#3b82f6",
    "dev":         "#f87171",
    "convergence": "#c084fc",
}

# ── Mermaid → Cytoscape class mapping ────────────────────────────────────────

# Maps Mermaid classDef names (as used in these diagrams) to Cytoscape class names
_MERMAID_CLASS_MAP = {
    "ai":       "ai",
    "human":    "human",
    "intake":   "intake",
    "terminal": "terminal",
    "store":    "store",
    "channel":  "channel",
    "decision": "decision",
    "ready":    "ready",
}

# Fallback: infer Cytoscape class from node shape when no classDef is assigned
_SHAPE_CLASS_FALLBACK = {
    "diamond":   "decision",
    "hexagon":   "human",
    "barrel":    "store",
    "stadium":   "terminal",
}

# ── Mermaid parser ────────────────────────────────────────────────────────────

_FLOWCHART_RE  = re.compile(r"^flowchart\s+(LR|TB|TD|RL|BT)")
_SUBGRAPH_RE   = re.compile(r'^subgraph\s+(\w+)(?:\s*\["?([^"]*)"?\])?')
_DIRECTION_RE  = re.compile(r"^direction\s+(LR|TB|TD|RL|BT)")
_CLASSDEF_RE   = re.compile(r"^classDef\s+(\w+)\s+(.+)")
_CLASSASSIGN_RE = re.compile(r"^class\s+([\w,\s]+?)\s+(\w+)\s*;?\s*$")
_COMMENT_RE    = re.compile(r"^%%")

# Ordered by specificity to avoid prefix false-matches
_NODE_SHAPE_PATTERNS = [
    (re.compile(r"^\[\((.+)\)\]$"),   "barrel"),    # [(text)]  cylinder/db
    (re.compile(r"^\(\[(.+)\]\)$"),   "stadium"),   # ([text])  pill/terminal
    (re.compile(r"^\{\{(.+)\}\}$"),   "hexagon"),   # {{text}}  hexagon
    (re.compile(r"^\{(.+)\}$"),       "diamond"),   # {text}    diamond
    (re.compile(r"^\[(.+)\]$"),       "rectangle"), # [text]    box
    (re.compile(r"^\((.+)\)$"),       "ellipse"),   # (text)    oval
]


def _clean_label(raw: str) -> str:
    """Convert Mermaid markup to display text."""
    return (raw
            .replace("<br/>", "\n")
            .replace("<br>",  "\n")
            .strip("\"'"))


def _detect_node(token: str):
    """Try to parse 'NodeID[label]' style tokens. Returns (id, label, shape) or None."""
    m = re.match(r"^(\w+)(.+)$", token.strip())
    if not m:
        return None
    node_id, rest = m.group(1), m.group(2).strip()
    for shape_re, shape_name in _NODE_SHAPE_PATTERNS:
        sm = shape_re.match(rest)
        if sm:
            return (node_id, _clean_label(sm.group(1)), shape_name)
    return None


def _normalize_edge_line(line: str) -> str:
    """Normalise the embedded-label edge style -.label.-> to canonical -.->|label|."""
    return re.sub(r"-\.([^.]+)\.->", r"-.->|\1|", line)


def _tokenize_edge_line(line: str) -> list:
    """
    Tokenize 'A -->|x| B --> C' into alternating node/arrow tokens so
    chained edges like 'A --> B --> C' produce two separate edges.
    """
    tokens   = []
    remaining = _normalize_edge_line(line).strip()

    _NODE_RE = re.compile(r"^(\w+)\s*")
    _ARROWS  = [
        (re.compile(r"^(-\.->) ?\|([^|]+)\|\s*"), True,  False),
        (re.compile(r"^(-\.->)\s*"),               True,  False),
        (re.compile(r"^(<-->) ?\|([^|]+)\|\s*"),  False, True),
        (re.compile(r"^(<-->)\s*"),                False, True),
        (re.compile(r"^(-->)\|([^|]+)\|\s*"),      False, False),
        (re.compile(r"^(-->)\s*"),                 False, False),
    ]

    expect_node = True
    while remaining:
        if expect_node:
            nm = _NODE_RE.match(remaining)
            if not nm:
                break
            tokens.append(("node", nm.group(1)))
            remaining    = remaining[nm.end():]
            expect_node  = False
        else:
            matched = False
            for arrow_re, is_dotted, is_bidir in _ARROWS:
                am = arrow_re.match(remaining)
                if am:
                    label = _clean_label(am.group(2)) if am.lastindex >= 2 else ""
                    tokens.append(("arrow", am.group(1), label, is_dotted, is_bidir))
                    remaining   = remaining[am.end():]
                    expect_node = True
                    matched     = True
                    break
            if not matched:
                break

    return tokens


def parse_mermaid(text: str) -> dict:
    """
    Parse a Mermaid flowchart block into structured data.

    Returns a dict with keys:
      direction, subgraphs, nodes, edges, class_defs, class_assignments
    """
    direction          = "LR"
    subgraphs          = {}   # id → label
    nodes              = {}   # id → {label, shape, parent}
    edges              = []   # list of dicts
    class_defs         = {}   # name → css string
    class_assignments  = {}   # node_id → [class_name]
    subgraph_stack     = []

    def current_parent():
        return subgraph_stack[-1] if subgraph_stack else None

    for raw in text.strip().splitlines():
        line = raw.strip()

        if not line or _COMMENT_RE.match(line):
            continue

        fm = _FLOWCHART_RE.match(line)
        if fm:
            direction = fm.group(1)
            continue

        sm = _SUBGRAPH_RE.match(line)
        if sm:
            sg_id    = sm.group(1)
            sg_label = sm.group(2) or sg_id
            subgraphs[sg_id] = _clean_label(sg_label)
            subgraph_stack.append(sg_id)
            continue

        if line == "end":
            if subgraph_stack:
                subgraph_stack.pop()
            continue

        if _DIRECTION_RE.match(line):
            continue

        cdm = _CLASSDEF_RE.match(line)
        if cdm:
            class_defs[cdm.group(1)] = cdm.group(2).strip()
            continue

        cam = _CLASSASSIGN_RE.match(line)
        if cam:
            for nid in [n.strip() for n in cam.group(1).split(",")]:
                class_assignments.setdefault(nid, []).append(cam.group(2))
            continue

        # ".->" catches both -.-> and the embedded-label form -.text.->
        if "-->" in line or ".->" in line or "<-->" in line:
            tokens = _tokenize_edge_line(line)
            for i in range(0, len(tokens) - 2, 2):
                if (tokens[i][0]   == "node"  and
                    tokens[i+1][0] == "arrow" and
                    tokens[i+2][0] == "node"):

                    src, tgt         = tokens[i][1], tokens[i+2][1]
                    label            = tokens[i+1][2]
                    is_dotted        = tokens[i+1][3]
                    is_bidir         = tokens[i+1][4]

                    edges.append({"source": src, "target": tgt,
                                  "label": label, "is_dotted": is_dotted})

                    # Bidirectional: add reverse edge too
                    if is_bidir:
                        edges.append({"source": tgt, "target": src,
                                      "label": label, "is_dotted": False})
            continue

        result = _detect_node(line)
        if result:
            nid, label, shape = result
            nodes[nid] = {"label": label, "shape": shape, "parent": current_parent()}

    return {
        "direction":         direction,
        "subgraphs":         subgraphs,
        "nodes":             nodes,
        "edges":             edges,
        "class_defs":        class_defs,
        "class_assignments": class_assignments,
    }


def build_elements(parsed: dict) -> list:
    """Convert parsed Mermaid data to a Cytoscape.js elements list."""
    elements = []

    # Compound subgraph containers
    for sg_id, sg_label in parsed["subgraphs"].items():
        elements.append({"data": {"id": sg_id, "label": sg_label}, "classes": "subgraph"})

    # Regular nodes
    for node_id, info in parsed["nodes"].items():
        assigned_classes = parsed["class_assignments"].get(node_id, [])
        visual_class = ""
        for cls in assigned_classes:
            mapped = _MERMAID_CLASS_MAP.get(cls)
            if mapped:
                visual_class = mapped
                break
        if not visual_class:
            visual_class = _SHAPE_CLASS_FALLBACK.get(info["shape"], "")

        elem = {"data": {"id": node_id, "label": info["label"]}, "classes": visual_class}
        if info["parent"]:
            elem["data"]["parent"] = info["parent"]
        elements.append(elem)

    # Edges with deterministic IDs
    edge_counter = {}
    for edge in parsed["edges"]:
        src, tgt = edge["source"], edge["target"]
        key      = (src, tgt)
        count    = edge_counter.get(key, 0) + 1
        edge_counter[key] = count

        edge_id = f"e{src}{tgt}" if count == 1 else f"e{src}{tgt}_{count}"
        classes  = "feedback" if edge["is_dotted"] else ""

        elements.append({
            "data": {"id": edge_id, "source": src, "target": tgt, "label": edge["label"]},
            "classes": classes,
        })

    return elements


# ── Frontmatter parsing ───────────────────────────────────────────────────────

def extract_mermaid_block(md_text: str) -> str | None:
    """Extract the first ```mermaid code block from markdown text."""
    m = re.search(r"```mermaid\s*\n(.*?)```", md_text, re.DOTALL)
    return m.group(1) if m else None


def parse_frontmatter(md_text: str) -> dict:
    """Parse YAML frontmatter. Returns the 'viewer' sub-key, or {} if absent."""
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", md_text, re.DOTALL)
    if not m:
        return {}
    try:
        data = yaml.safe_load(m.group(1))
        return (data or {}).get("viewer", {})
    except yaml.YAMLError:
        return {}


def resolve_path_edges(edge_refs: list, elements: list) -> list:
    """
    Convert frontmatter edge references [[source, target], ...] to element IDs.
    Skips refs that don't match any element (warns to stdout).
    """
    # Build lookup: (source, target) → [id, ...]
    lookup: dict = {}
    for elem in elements:
        d = elem.get("data", {})
        if "source" in d:
            lookup.setdefault((d["source"], d["target"]), []).append(d["id"])

    resolved = []
    for ref in (edge_refs or []):
        if isinstance(ref, list) and len(ref) == 2:
            key = (str(ref[0]), str(ref[1]))
            ids = lookup.get(key)
            if ids:
                resolved.extend(ids)
            else:
                print(f"  WARN: edge ref {key} not found in parsed elements")
    return resolved


# ── Diagram assembly ──────────────────────────────────────────────────────────

def build_diagram_data(md_path: str) -> dict | None:
    """
    Build a full diagram dict from a .md file, combining Mermaid graph structure
    with optional YAML frontmatter overlay metadata.
    """
    md_text = Path(md_path).read_text(encoding="utf-8")

    # Title from first H1
    title_m = re.search(r"^#\s+(.+)$", md_text, re.MULTILINE)
    title   = title_m.group(1).strip() if title_m else Path(md_path).stem

    viewer_cfg   = parse_frontmatter(md_text)
    mermaid_text = extract_mermaid_block(md_text)
    if not mermaid_text:
        return None

    parsed   = parse_mermaid(mermaid_text)
    elements = build_elements(parsed)

    rank_dir = "LR" if parsed["direction"] in ("LR", "RL") else "TB"
    layout = {
        "name": "dagre", "rankDir": rank_dir,
        "nodeSep": 60, "rankSep": 130, "padding": 50,
    }

    # Build paths from frontmatter
    paths = {}
    for path_name, path_cfg in viewer_cfg.get("paths", {}).items():
        paths[path_name] = {
            "label": path_cfg.get("label", path_name),
            "color": path_cfg.get("color", PATH_COLORS.get(path_name, "#ffffff")),
            "nodes": [str(n) for n in (path_cfg.get("nodes") or [])],
            "edges": resolve_path_edges(path_cfg.get("edges") or [], elements),
        }

    # Build domains from frontmatter
    domains = {}
    for domain_name, domain_cfg in viewer_cfg.get("domains", {}).items():
        domains[domain_name] = {
            "label": domain_cfg.get("label", domain_name),
            "color": DOMAIN_COLORS.get(domain_name, "#ffffff"),
            "nodes": [str(n) for n in (domain_cfg.get("nodes") or [])],
        }

    return {
        "title":    title,
        "elements": elements,
        "paths":    paths,
        "domains":  domains,
        "layout":   layout,
    }


def generate_diagrams_js(diagrams: dict) -> str:
    """Wrap all diagram data in a JS const assignment for the browser to consume."""
    data_json = json.dumps(diagrams, ensure_ascii=False, indent=2)
    return f"// Auto-generated by build.py — do not edit manually.\nconst DIAGRAMS_DATA = {data_json};\n"


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Build the SDLC Diagram Viewer static site.")
    parser.add_argument("--out", default=None, help="Output directory (default: script_dir/dist)")
    parser.add_argument(
        "--data-only",
        action="store_true",
        help="Only write diagrams-data.js; skip copying index.html / app.js / styles.css. "
             "Used by the GitHub Action so it does not overwrite the docs/ static assets.",
    )
    args = parser.parse_args()

    script_dir   = Path(__file__).parent
    diagrams_dir = script_dir.parent / "diagrams"
    src_dir      = script_dir / "src"
    dist_dir     = Path(args.out) if args.out else script_dir / "dist"

    if not diagrams_dir.is_dir():
        print(f"ERROR: diagrams directory not found at {diagrams_dir}")
        sys.exit(1)

    dist_dir.mkdir(parents=True, exist_ok=True)

    # Parse every .md in diagrams/
    diagrams: dict = {}
    for md_file in sorted(diagrams_dir.glob("*.md")):
        diagram_id = md_file.stem
        print(f"Parsing {md_file.name}...")
        data = build_diagram_data(str(md_file))
        if data:
            diagrams[diagram_id] = data
            n_paths   = len(data["paths"])
            n_domains = len(data["domains"])
            print(f"  OK  '{data['title']}' — "
                  f"{len(data['elements'])} elements, "
                  f"{n_paths} paths, {n_domains} domains")
        else:
            print(f"  SKIP (no Mermaid block found)")

    if not diagrams:
        print("No diagrams found. Nothing to build.")
        sys.exit(0)

    # Write generated data file
    js_path = dist_dir / "diagrams-data.js"
    js_path.write_text(generate_diagrams_js(diagrams), encoding="utf-8")
    print(f"\nWrote {js_path} ({len(diagrams)} diagram(s))")

    # Copy static assets from src/ (skipped when --data-only is set)
    if not args.data_only:
        for filename in ("index.html", "app.js", "styles.css"):
            src_file  = src_dir / filename
            dist_file = dist_dir / filename
            if src_file.exists():
                shutil.copy2(src_file, dist_file)
                print(f"Copied {filename}")
            else:
                print(f"WARN: {src_file} not found — skipping")

    print(f"\nBuild complete -> {dist_dir.resolve()}")


if __name__ == "__main__":
    main()
