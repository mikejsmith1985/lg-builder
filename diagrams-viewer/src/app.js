/**
 * SDLC Diagram Viewer — interactive Cytoscape.js application.
 *
 * Reads DIAGRAMS_DATA (injected by diagrams-data.js) and renders an interactive
 * graph with toggleable path overlays and domain coloring.
 */

// ── Constants ─────────────────────────────────────────────────────────────────

const PATH_COLORS = {
  happy:    "#22c55e",
  hitl:     "#f59e0b",
  rejected: "#ef4444",
};

const DOMAIN_COLORS = {
  business:    "#3b82f6",
  dev:         "#f87171",
  convergence: "#c084fc",
};

// Default overlay state shown when the app first loads
const DEFAULT_ACTIVE_PATHS   = new Set(["happy"]);
const DEFAULT_ACTIVE_DOMAINS = new Set();

// ── Stylesheet ────────────────────────────────────────────────────────────────

const BASE_STYLESHEET = [
  {
    selector: "node",
    style: {
      label:           "data(label)",
      "text-wrap":     "wrap",
      "text-max-width": "140px",
      "font-size":     "11px",
      "font-family":   "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
      "background-color": "#1e293b",
      "border-color":  "#475569",
      "border-width":  2,
      color:           "#e2e8f0",
      "text-valign":   "center",
      "text-halign":   "center",
      padding:         "10px",
      shape:           "round-rectangle",
      width:           "label",
      height:          "label",
      "min-width":     "90px",
      "min-height":    "40px",
    },
  },
  {
    selector: ".subgraph",
    style: {
      "background-color":   "#0f172a",
      "background-opacity": 0.6,
      "border-color":       "#334155",
      "border-width":       1,
      "border-style":       "dashed",
      "font-size":          "13px",
      "font-weight":        "bold",
      "text-valign":        "top",
      "text-halign":        "center",
      "text-margin-y":      "4px",
      color:                "#64748b",
      padding:              "28px",
      shape:                "round-rectangle",
    },
  },
  // Node type classes
  { selector: ".ai",       style: { "background-color": "#172554", "border-color": "#3b82f6", color: "#93c5fd" } },
  { selector: ".human",    style: { "background-color": "#431407", "border-color": "#ea580c", color: "#fdba74", shape: "hexagon", "min-width": "100px", "min-height": "50px" } },
  { selector: ".store",    style: { "background-color": "#14532d", "border-color": "#22c55e", color: "#86efac", shape: "barrel" } },
  { selector: ".terminal", style: { "background-color": "#450a0a", "border-color": "#ef4444", color: "#fca5a5", shape: "round-rectangle" } },
  { selector: ".intake",   style: { "background-color": "#2e1065", "border-color": "#9333ea", color: "#d8b4fe" } },
  { selector: ".neutral",  style: { "background-color": "#1e293b", "border-color": "#64748b", color: "#cbd5e1" } },
  { selector: ".ready",    style: { "background-color": "#14532d", "border-color": "#22c55e", color: "#86efac", shape: "round-rectangle" } },
  { selector: ".channel",  style: { "background-color": "#7c2d12", "border-color": "#f97316", color: "#fdba74" } },
  { selector: ".decision", style: { "background-color": "#1c1917", "border-color": "#ca8a04", color: "#fef08a", shape: "diamond", "min-width": "110px", "min-height": "70px" } },
  // Edges
  {
    selector: "edge",
    style: {
      label:                "data(label)",
      "font-size":          "9px",
      "font-family":        "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
      "curve-style":        "bezier",
      "target-arrow-shape": "triangle",
      "line-color":         "#334155",
      "target-arrow-color": "#334155",
      color:                "#64748b",
      "text-background-color":   "#0f172a",
      "text-background-opacity": 1,
      "text-background-padding": "3px",
      width:                2,
      "arrow-scale":        1.2,
    },
  },
  {
    selector: ".feedback",
    style: {
      "line-style":         "dashed",
      "line-dash-pattern":  [6, 3],
      "line-color":         "#475569",
      "target-arrow-color": "#475569",
    },
  },
];

/**
 * Assembles the full Cytoscape stylesheet for the current overlay state.
 * Domain outlines are applied first; path overlays are applied on top
 * so path border colours take precedence on shared nodes.
 */
function buildStylesheet(diagramData, activePaths, activeDomains) {
  const stylesheet = [...BASE_STYLESHEET];

  if (activeDomains.size > 0) {
    applyDomainOutlines(stylesheet, diagramData, activeDomains);
  }
  if (activePaths.size > 0) {
    applyPathOverlays(stylesheet, diagramData, activePaths);
  }

  return stylesheet;
}

/**
 * Adds an outline ring (rendered outside the border) to nodes in each
 * active domain so it never visually conflicts with path border colours.
 */
function applyDomainOutlines(stylesheet, diagramData, activeDomains) {
  for (const domainName of activeDomains) {
    const domain = diagramData.domains[domainName];
    if (!domain) continue;
    const color = domain.color;

    for (const nodeId of (domain.nodes || [])) {
      stylesheet.push({
        selector: `#${nodeId}`,
        style: {
          "outline-color":  color,
          "outline-width":  6,
          "outline-style":  "solid",
          "outline-offset": 3,
          opacity:          1.0,
        },
      });
    }
  }
}

/**
 * Dims all elements not on any active path, then re-lights path nodes
 * (coloured border) and path edges (coloured line, increased width).
 */
function applyPathOverlays(stylesheet, diagramData, activePaths) {
  const highlightedNodes = new Set();
  const highlightedEdges = new Set();

  for (const pathName of activePaths) {
    const path = diagramData.paths[pathName];
    if (!path) continue;
    (path.nodes || []).forEach(id => highlightedNodes.add(id));
    (path.edges || []).forEach(id => highlightedEdges.add(id));
  }

  // Dim everything not on a path
  stylesheet.push({ selector: "node:not(.subgraph)", style: { opacity: 0.2 } });
  stylesheet.push({ selector: "edge",                style: { opacity: 0.1 } });
  stylesheet.push({ selector: ".subgraph",           style: { opacity: 0.7 } });

  // Restore opacity for all highlighted elements
  for (const nodeId of highlightedNodes) {
    stylesheet.push({ selector: `#${nodeId}`, style: { opacity: 1.0 } });
  }
  for (const edgeId of highlightedEdges) {
    stylesheet.push({ selector: `#${edgeId}`, style: { opacity: 1.0 } });
  }

  // Apply per-path colours (later paths overwrite border colour on shared nodes)
  for (const pathName of activePaths) {
    const path = diagramData.paths[pathName];
    if (!path) continue;
    const color = path.color;

    for (const nodeId of (path.nodes || [])) {
      stylesheet.push({
        selector: `#${nodeId}`,
        style: { "border-color": color, "border-width": 4, opacity: 1.0 },
      });
    }
    for (const edgeId of (path.edges || [])) {
      stylesheet.push({
        selector: `#${edgeId}`,
        style: {
          "line-color":         color,
          "target-arrow-color": color,
          width:                5,
          opacity:              1.0,
        },
      });
    }
  }
}

// ── Application state ─────────────────────────────────────────────────────────

let cy              = null;
let currentDiagramId = null;
let activePaths     = new Set(DEFAULT_ACTIVE_PATHS);
let activeDomains   = new Set(DEFAULT_ACTIVE_DOMAINS);

// ── Diagram loading ───────────────────────────────────────────────────────────

/**
 * Loads a diagram by ID: replaces Cytoscape elements, re-runs layout,
 * rebuilds the path/domain toggle UI, and re-applies the stylesheet.
 */
function loadDiagram(diagramId) {
  currentDiagramId = diagramId;
  const diagramData = DIAGRAMS_DATA[diagramId];

  document.getElementById("header-subtitle").textContent = diagramData.title;

  cy.elements().remove();
  cy.add(diagramData.elements);
  cy.layout({ ...diagramData.layout, fit: true, animate: false }).run();

  buildPathToggles(diagramData);
  buildDomainToggles(diagramData);
  rebuildStylesheet();
}

/**
 * Rebuilds and applies the Cytoscape stylesheet from current overlay state.
 * Called whenever a toggle changes — does NOT re-run layout.
 */
function rebuildStylesheet() {
  const diagramData = DIAGRAMS_DATA[currentDiagramId];
  cy.style(buildStylesheet(diagramData, activePaths, activeDomains));
}

// ── Toggle UI builders ────────────────────────────────────────────────────────

/**
 * Populates the Path Overlays section from the current diagram's path definitions.
 * Shows the "no paths" message if the diagram has no paths defined.
 */
function buildPathToggles(diagramData) {
  const container  = document.getElementById("path-toggles");
  const noPathsMsg = document.getElementById("no-paths-msg");
  container.innerHTML = "";

  const pathNames = Object.keys(diagramData.paths || {});
  if (pathNames.length === 0) {
    noPathsMsg.style.display = "block";
    return;
  }
  noPathsMsg.style.display = "none";

  for (const pathName of pathNames) {
    const path    = diagramData.paths[pathName];
    const isActive = activePaths.has(pathName);

    const label = document.createElement("label");
    label.className = "toggle-item";

    const input = document.createElement("input");
    input.type    = "checkbox";
    input.name    = "path";
    input.value   = pathName;
    input.checked = isActive;
    input.addEventListener("change", (e) => {
      if (e.target.checked) activePaths.add(pathName);
      else                  activePaths.delete(pathName);
      rebuildStylesheet();
    });

    const dot = document.createElement("span");
    dot.className   = "dot";
    dot.style.background = path.color;

    label.appendChild(input);
    label.appendChild(dot);
    label.appendChild(document.createTextNode(" " + path.label));
    container.appendChild(label);
  }
}

/**
 * Populates the Domain Coloring section from the current diagram's domain definitions.
 */
function buildDomainToggles(diagramData) {
  const container    = document.getElementById("domain-toggles");
  const noDomainsMsg = document.getElementById("no-domains-msg");
  container.innerHTML = "";

  const domainNames = Object.keys(diagramData.domains || {});
  if (domainNames.length === 0) {
    noDomainsMsg.style.display = "block";
    return;
  }
  noDomainsMsg.style.display = "none";

  for (const domainName of domainNames) {
    const domain   = diagramData.domains[domainName];
    const isActive  = activeDomains.has(domainName);

    const label = document.createElement("label");
    label.className = "toggle-item";

    const input = document.createElement("input");
    input.type    = "checkbox";
    input.name    = "domain";
    input.value   = domainName;
    input.checked = isActive;
    input.addEventListener("change", (e) => {
      if (e.target.checked) activeDomains.add(domainName);
      else                  activeDomains.delete(domainName);
      rebuildStylesheet();
    });

    const dot = document.createElement("span");
    dot.className   = "dot";
    dot.style.background = domain.color;

    label.appendChild(input);
    label.appendChild(dot);
    label.appendChild(document.createTextNode(" " + domain.label));
    container.appendChild(label);
  }
}

/**
 * Populates the diagram selector radio buttons from DIAGRAMS_DATA keys.
 */
function buildDiagramSelector(firstDiagramId) {
  const container = document.getElementById("diagram-selector");
  container.innerHTML = "";

  for (const [diagramId, data] of Object.entries(DIAGRAMS_DATA)) {
    const label = document.createElement("label");
    label.className = "toggle-item";

    const input = document.createElement("input");
    input.type    = "radio";
    input.name    = "diagram";
    input.value   = diagramId;
    input.checked = diagramId === firstDiagramId;
    input.addEventListener("change", () => {
      if (input.checked) loadDiagram(diagramId);
    });

    label.appendChild(input);
    label.appendChild(document.createTextNode(" " + data.title));
    container.appendChild(label);
  }
}

// ── Initialisation ────────────────────────────────────────────────────────────

/**
 * Entry point: registers the dagre layout, boots Cytoscape, wires controls,
 * and loads the first available diagram.
 */
function initApp() {
  if (typeof DIAGRAMS_DATA === "undefined" || Object.keys(DIAGRAMS_DATA).length === 0) {
    document.getElementById("cy").innerHTML =
      "<p style='color:#94a3b8;padding:2rem'>No diagrams found. Run build.py to generate diagrams-data.js.</p>";
    return;
  }

  // Register dagre layout
  cytoscape.use(cytoscapeDagre);

  // Initialise Cytoscape
  cy = cytoscape({
    container:         document.getElementById("cy"),
    elements:          [],
    style:             BASE_STYLESHEET,
    minZoom:           0.1,
    maxZoom:           4.0,
    userZoomingEnabled: true,
    userPanningEnabled: true,
  });

  const firstDiagramId = Object.keys(DIAGRAMS_DATA)[0];

  buildDiagramSelector(firstDiagramId);
  loadDiagram(firstDiagramId);

  // Reset view button
  document.getElementById("btn-reset").addEventListener("click", () => {
    cy.fit(undefined, 50);
  });
}

// Boot on DOM ready
document.addEventListener("DOMContentLoaded", initApp);
