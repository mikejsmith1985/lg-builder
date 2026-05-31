/**
 * SDLC Diagram Viewer — interactive Cytoscape.js application.
 *
 * On load, reads a GitHub PAT from localStorage and fetches diagram .md files
 * from the private GitHub repository via the Contents API. Each file is parsed
 * in-browser (Mermaid flowchart + YAML frontmatter) to produce Cytoscape elements
 * with toggleable path overlays and domain coloring.
 *
 * Auth: Option A — fine-grained PAT stored in localStorage (contents:read scope).
 */

// ── GitHub config ─────────────────────────────────────────────────────────────

const GITHUB_OWNER          = 'smithbros';
const GITHUB_REPO           = 'ai-transformation-vision';
const GITHUB_DIAGRAMS_PATH  = 'diagrams';
const STORAGE_KEY_GITHUB_PAT = 'sdlc_viewer_github_pat';

// ── Colour tokens (must stay in sync with viewer: frontmatter defaults) ───────

const PATH_COLORS = {
  happy:    '#22c55e',
  hitl:     '#f59e0b',
  rejected: '#ef4444',
};

const DOMAIN_COLORS = {
  business:    '#3b82f6',
  dev:         '#f87171',
  convergence: '#c084fc',
};

// ── Mermaid → Cytoscape class mapping ────────────────────────────────────────

const MERMAID_CLASS_MAP = {
  ai: 'ai', human: 'human', intake: 'intake',
  terminal: 'terminal', store: 'store',
  channel: 'channel', decision: 'decision', ready: 'ready',
};

const SHAPE_CLASS_FALLBACK = {
  diamond: 'decision', hexagon: 'human', barrel: 'store', stadium: 'terminal',
};

// Ordered by specificity — longer/stricter patterns first to avoid prefix clashes
const NODE_SHAPE_PATTERNS = [
  [/^\[\((.+)\)\]$/, 'barrel'],    // [(text)]  — cylinder / DB
  [/^\(\[(.+)\]\)$/, 'stadium'],   // ([text])  — pill / terminal
  [/^\{\{(.+)\}\}$/, 'hexagon'],   // {{text}}  — hexagon
  [/^\{(.+)\}$/,     'diamond'],   // {text}    — diamond
  [/^\[(.+)\]$/,     'rectangle'], // [text]    — box
  [/^\((.+)\)$/,     'ellipse'],   // (text)    — oval
];

// Default overlay state shown on first load
const DEFAULT_ACTIVE_PATHS   = new Set(['happy']);
const DEFAULT_ACTIVE_DOMAINS = new Set();

// ── PAT storage ───────────────────────────────────────────────────────────────

/** Retrieve the stored GitHub PAT, or null if none has been saved. */
function loadStoredPat() {
  return localStorage.getItem(STORAGE_KEY_GITHUB_PAT) || null;
}

/** Persist a GitHub PAT to localStorage. */
function savePat(patValue) {
  localStorage.setItem(STORAGE_KEY_GITHUB_PAT, patValue);
}

/** Remove the stored PAT — called when GitHub returns 401/403. */
function clearStoredPat() {
  localStorage.removeItem(STORAGE_KEY_GITHUB_PAT);
}

// ── Auth modal ────────────────────────────────────────────────────────────────

/**
 * Display the auth modal. If errorMessage is provided it is shown in red
 * above the action buttons. The Cancel button is only shown when a PAT is
 * already stored (i.e. the user opened the modal manually, not on first load).
 */
function showAuthModal(errorMessage = null) {
  const modalEl    = document.getElementById('auth-modal');
  const errorEl    = document.getElementById('modal-error');
  const cancelBtn  = document.getElementById('btn-cancel-modal');

  cancelBtn.style.display = loadStoredPat() ? 'inline-block' : 'none';

  if (errorMessage) {
    errorEl.textContent    = errorMessage;
    errorEl.style.display  = 'block';
  } else {
    errorEl.style.display  = 'none';
  }

  modalEl.style.display = 'flex';
}

function hideAuthModal() {
  document.getElementById('auth-modal').style.display = 'none';
}

// ── Loading / error overlay ───────────────────────────────────────────────────

/** Show a message in the canvas overlay (blocks the diagram area). */
function showCanvasOverlay(message, isError = false) {
  const overlayEl = document.getElementById('loading-overlay');
  const messageEl = document.getElementById('loading-message');

  messageEl.textContent = message;
  messageEl.className   = isError ? 'loading-message is-error' : 'loading-message';
  overlayEl.style.display = 'flex';
}

function hideCanvasOverlay() {
  document.getElementById('loading-overlay').style.display = 'none';
}

function setPullButtonLoading(isLoading) {
  const btn     = document.getElementById('btn-pull');
  btn.disabled  = isLoading;
  btn.textContent = isLoading ? '⟳ Pulling…' : '⟳ Pull';
}

// ── GitHub API ────────────────────────────────────────────────────────────────

/** Fetch a GitHub Contents API URL with the given PAT. Throws on non-2xx. */
async function callGitHubApi(patValue, apiUrl) {
  const response = await fetch(apiUrl, {
    headers: {
      Authorization: `token ${patValue}`,
      Accept: 'application/vnd.github.v3+json',
    },
  });
  if (!response.ok) {
    throw new Error(`GitHub API ${response.status}: ${response.statusText}`);
  }
  return response.json();
}

/** List all .md files in the diagrams/ directory of the repo. */
async function listDiagramFiles(patValue) {
  const listUrl = `https://api.github.com/repos/${GITHUB_OWNER}/${GITHUB_REPO}/contents/${GITHUB_DIAGRAMS_PATH}`;
  const allFiles = await callGitHubApi(patValue, listUrl);
  return allFiles.filter(f => f.type === 'file' && f.name.endsWith('.md'));
}

/**
 * Fetch a single file's raw text via the Contents API.
 * The API returns base64-encoded content — we decode it in the browser.
 */
async function fetchFileMarkdown(patValue, fileApiUrl) {
  const fileData = await callGitHubApi(patValue, fileApiUrl);
  // Content has embedded newlines every 60 chars; strip them before decoding
  return atob(fileData.content.replace(/\n/g, ''));
}

// ── Mermaid parser ────────────────────────────────────────────────────────────

function cleanMermaidLabel(rawLabel) {
  return rawLabel
    .replace(/<br\/>/g, '\n')
    .replace(/<br>/g, '\n')
    .replace(/^["']|["']$/g, '');
}

/**
 * Try to parse "NodeID[label]" style tokens.
 * Returns { nodeId, label, shape } or null.
 */
function detectMermaidNode(tokenText) {
  const identifierMatch = tokenText.trim().match(/^(\w+)(.+)$/);
  if (!identifierMatch) return null;

  const nodeId  = identifierMatch[1];
  const rest    = identifierMatch[2].trim();

  for (const [shapePattern, shapeName] of NODE_SHAPE_PATTERNS) {
    const shapeMatch = rest.match(shapePattern);
    if (shapeMatch) {
      return { nodeId, label: cleanMermaidLabel(shapeMatch[1]), shape: shapeName };
    }
  }
  return null;
}

/**
 * Normalise the embedded-label edge form -.label.-> to -.->|label| so the
 * tokenizer only needs to handle one format.
 */
function normalizeEmbeddedLabelEdge(edgeLine) {
  return edgeLine.replace(/-\.([^.]+)\.-> ?/g, '-.->|$1| ');
}

/**
 * Tokenize a Mermaid edge line such as "A -->|x| B --> C" into alternating
 * node/arrow tokens. Chained edges produce multiple pairs.
 */
function tokenizeEdgeLine(edgeLine) {
  const tokens    = [];
  let   remaining = normalizeEmbeddedLabelEdge(edgeLine).trim();

  const NODE_PATTERN = /^(\w+)\s*/;
  // Each entry: [pattern, isDotted, isBidirectional]
  const ARROW_PATTERNS = [
    [/^(-\.->)\s*\|([^|]+)\|\s*/, true,  false],
    [/^(-\.->)\s*/,               true,  false],
    [/^(<-->)\s*\|([^|]+)\|\s*/,  false, true ],
    [/^(<-->)\s*/,                false, true ],
    [/^(-->)\s*\|([^|]+)\|\s*/,   false, false],
    [/^(-->)\s*/,                 false, false],
  ];

  let shouldExpectNode = true;
  while (remaining) {
    if (shouldExpectNode) {
      const nodeMatch = remaining.match(NODE_PATTERN);
      if (!nodeMatch) break;
      tokens.push({ type: 'node', id: nodeMatch[1] });
      remaining = remaining.slice(nodeMatch[0].length);
      shouldExpectNode = false;
    } else {
      let wasMatched = false;
      for (const [arrowPattern, isDotted, isBidirectional] of ARROW_PATTERNS) {
        const arrowMatch = remaining.match(arrowPattern);
        if (!arrowMatch) continue;

        const arrowLabel = arrowMatch[2] ? cleanMermaidLabel(arrowMatch[2]) : '';
        tokens.push({ type: 'arrow', label: arrowLabel, isDotted, isBidirectional });
        remaining        = remaining.slice(arrowMatch[0].length);
        shouldExpectNode = true;
        wasMatched       = true;
        break;
      }
      if (!wasMatched) break;
    }
  }
  return tokens;
}

/** Parse a Mermaid flowchart block into structured data. */
function parseMermaidBlock(mermaidText) {
  let   flowDirection      = 'LR';
  const subgraphMap        = {};
  const nodeMap            = {};
  const edgeList           = [];
  const classDefMap        = {};
  const classAssignmentMap = {};
  const subgraphStack      = [];

  const getCurrentParent = () =>
    subgraphStack.length > 0 ? subgraphStack[subgraphStack.length - 1] : null;

  for (const rawLine of mermaidText.trim().split('\n')) {
    const line = rawLine.trim();
    if (!line || line.startsWith('%%')) continue;

    const flowchartMatch = line.match(/^flowchart\s+(LR|TB|TD|RL|BT)/);
    if (flowchartMatch) { flowDirection = flowchartMatch[1]; continue; }

    const subgraphMatch = line.match(/^subgraph\s+(\w+)(?:\s*\["?([^"]*)"?\])?/);
    if (subgraphMatch) {
      const subgraphId    = subgraphMatch[1];
      const subgraphLabel = subgraphMatch[2] || subgraphId;
      subgraphMap[subgraphId] = cleanMermaidLabel(subgraphLabel);
      subgraphStack.push(subgraphId);
      continue;
    }

    if (line === 'end') { if (subgraphStack.length) subgraphStack.pop(); continue; }
    if (line.match(/^direction\s+/)) continue;

    const classDefMatch = line.match(/^classDef\s+(\w+)\s+(.+)/);
    if (classDefMatch) { classDefMap[classDefMatch[1]] = classDefMatch[2].trim(); continue; }

    const classAssignMatch = line.match(/^class\s+([\w,\s]+?)\s+(\w+)\s*;?\s*$/);
    if (classAssignMatch) {
      const assignedClassName = classAssignMatch[2];
      for (const nodeId of classAssignMatch[1].split(',').map(s => s.trim())) {
        if (!classAssignmentMap[nodeId]) classAssignmentMap[nodeId] = [];
        classAssignmentMap[nodeId].push(assignedClassName);
      }
      continue;
    }

    // ".->" catches both -.-> and embedded -.label.-> (after normalisation)
    if (line.includes('-->') || line.includes('.->') || line.includes('<-->')) {
      const tokens = tokenizeEdgeLine(line);
      for (let i = 0; i < tokens.length - 2; i += 2) {
        const sourceToken = tokens[i];
        const arrowToken  = tokens[i + 1];
        const targetToken = tokens[i + 2];

        if (sourceToken.type !== 'node' || arrowToken.type !== 'arrow' || targetToken.type !== 'node') {
          continue;
        }

        edgeList.push({
          source:    sourceToken.id,
          target:    targetToken.id,
          label:     arrowToken.label,
          isDotted:  arrowToken.isDotted,
        });

        if (arrowToken.isBidirectional) {
          edgeList.push({
            source:   targetToken.id,
            target:   sourceToken.id,
            label:    arrowToken.label,
            isDotted: false,
          });
        }
      }
      continue;
    }

    const nodeResult = detectMermaidNode(line);
    if (nodeResult) {
      nodeMap[nodeResult.nodeId] = {
        label:  nodeResult.label,
        shape:  nodeResult.shape,
        parent: getCurrentParent(),
      };
    }
  }

  return { flowDirection, subgraphMap, nodeMap, edgeList, classDefMap, classAssignmentMap };
}

/** Convert parsed Mermaid data to a Cytoscape.js elements array. */
function buildCytoscapeElements(parsedMermaid) {
  const elements = [];

  for (const [subgraphId, subgraphLabel] of Object.entries(parsedMermaid.subgraphMap)) {
    elements.push({ data: { id: subgraphId, label: subgraphLabel }, classes: 'subgraph' });
  }

  for (const [nodeId, nodeInfo] of Object.entries(parsedMermaid.nodeMap)) {
    const assignedClasses = parsedMermaid.classAssignmentMap[nodeId] || [];
    let   visualClass     = '';

    for (const cls of assignedClasses) {
      const mappedClass = MERMAID_CLASS_MAP[cls];
      if (mappedClass) { visualClass = mappedClass; break; }
    }
    if (!visualClass) visualClass = SHAPE_CLASS_FALLBACK[nodeInfo.shape] || '';

    const element = { data: { id: nodeId, label: nodeInfo.label }, classes: visualClass };
    if (nodeInfo.parent) element.data.parent = nodeInfo.parent;
    elements.push(element);
  }

  // Deterministic edge IDs: eSourceTarget, eSourceTarget_2, etc.
  const edgeCounterMap = {};
  for (const edge of parsedMermaid.edgeList) {
    const counterKey = `${edge.source}__${edge.target}`;
    edgeCounterMap[counterKey] = (edgeCounterMap[counterKey] || 0) + 1;
    const edgeCount = edgeCounterMap[counterKey];
    const edgeId    = edgeCount === 1
      ? `e${edge.source}${edge.target}`
      : `e${edge.source}${edge.target}_${edgeCount}`;

    elements.push({
      data:    { id: edgeId, source: edge.source, target: edge.target, label: edge.label },
      classes: edge.isDotted ? 'feedback' : '',
    });
  }

  return elements;
}

/**
 * Convert frontmatter edge refs [[source, target], ...] to actual element IDs
 * by looking up the matching edges in the built element list.
 */
function resolveEdgeRefsToIds(edgeRefList, cytoscapeElements) {
  const edgeLookup = {};
  for (const element of cytoscapeElements) {
    const data = element.data;
    if (!data.source) continue;
    const lookupKey = `${data.source}__${data.target}`;
    if (!edgeLookup[lookupKey]) edgeLookup[lookupKey] = [];
    edgeLookup[lookupKey].push(data.id);
  }

  const resolvedIds = [];
  for (const edgeRef of (edgeRefList || [])) {
    if (!Array.isArray(edgeRef) || edgeRef.length !== 2) continue;
    const lookupKey  = `${edgeRef[0]}__${edgeRef[1]}`;
    const matchingIds = edgeLookup[lookupKey];
    if (matchingIds) resolvedIds.push(...matchingIds);
  }
  return resolvedIds;
}

// ── Frontmatter + diagram assembly ────────────────────────────────────────────

/** Parse YAML frontmatter and return the viewer: sub-key, or {} if absent. */
function extractFrontmatterViewerConfig(markdownText) {
  const frontmatterMatch = markdownText.match(/^---\s*\n([\s\S]*?)\n---\s*\n/);
  if (!frontmatterMatch) return {};
  try {
    const parsedYaml = jsyaml.load(frontmatterMatch[1]);
    return (parsedYaml || {}).viewer || {};
  } catch (_parseError) {
    return {};
  }
}

function extractMermaidBlockText(markdownText) {
  const mermaidMatch = markdownText.match(/```mermaid\s*\n([\s\S]*?)```/);
  return mermaidMatch ? mermaidMatch[1] : null;
}

/**
 * Build a full diagram data object from raw markdown.
 * Returns null if no Mermaid block is found.
 */
function buildDiagramDataFromMarkdown(diagramId, markdownText) {
  const titleMatch  = markdownText.match(/^#\s+(.+)$/m);
  const diagramTitle = titleMatch ? titleMatch[1].trim() : diagramId;

  const viewerConfig = extractFrontmatterViewerConfig(markdownText);
  const mermaidText  = extractMermaidBlockText(markdownText);
  if (!mermaidText) return null;

  const parsedMermaid     = parseMermaidBlock(mermaidText);
  const cytoscapeElements = buildCytoscapeElements(parsedMermaid);

  const rankDirection = ['LR', 'RL'].includes(parsedMermaid.flowDirection) ? 'LR' : 'TB';
  const layoutConfig  = {
    name: 'dagre', rankDir: rankDirection,
    nodeSep: 60, rankSep: 130, padding: 50,
  };

  const pathOverlays = {};
  for (const [pathName, pathConfig] of Object.entries(viewerConfig.paths || {})) {
    pathOverlays[pathName] = {
      label: pathConfig.label || pathName,
      color: pathConfig.color || PATH_COLORS[pathName] || '#ffffff',
      nodes: (pathConfig.nodes || []).map(String),
      edges: resolveEdgeRefsToIds(pathConfig.edges || [], cytoscapeElements),
    };
  }

  const domainOverlays = {};
  for (const [domainName, domainConfig] of Object.entries(viewerConfig.domains || {})) {
    domainOverlays[domainName] = {
      label: domainConfig.label || domainName,
      color: DOMAIN_COLORS[domainName] || '#ffffff',
      nodes: (domainConfig.nodes || []).map(String),
    };
  }

  return {
    title:    diagramTitle,
    elements: cytoscapeElements,
    paths:    pathOverlays,
    domains:  domainOverlays,
    layout:   layoutConfig,
  };
}

// ── Cytoscape stylesheet ──────────────────────────────────────────────────────

const BASE_STYLESHEET = [
  {
    selector: 'node',
    style: {
      label:            'data(label)',
      'text-wrap':      'wrap',
      'text-max-width': '140px',
      'font-size':      '11px',
      'font-family':    "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
      'background-color': '#1e293b',
      'border-color':   '#475569',
      'border-width':   2,
      color:            '#e2e8f0',
      'text-valign':    'center',
      'text-halign':    'center',
      padding:          '10px',
      shape:            'round-rectangle',
      width:            'label',
      height:           'label',
      'min-width':      '90px',
      'min-height':     '40px',
    },
  },
  {
    selector: '.subgraph',
    style: {
      'background-color':   '#0f172a',
      'background-opacity': 0.6,
      'border-color':       '#334155',
      'border-width':       1,
      'border-style':       'dashed',
      'font-size':          '13px',
      'font-weight':        'bold',
      'text-valign':        'top',
      'text-halign':        'center',
      'text-margin-y':      '4px',
      color:                '#64748b',
      padding:              '28px',
      shape:                'round-rectangle',
    },
  },
  { selector: '.ai',       style: { 'background-color': '#172554', 'border-color': '#3b82f6', color: '#93c5fd' } },
  { selector: '.human',    style: { 'background-color': '#431407', 'border-color': '#ea580c', color: '#fdba74', shape: 'hexagon', 'min-width': '100px', 'min-height': '50px' } },
  { selector: '.store',    style: { 'background-color': '#14532d', 'border-color': '#22c55e', color: '#86efac', shape: 'barrel'  } },
  { selector: '.terminal', style: { 'background-color': '#450a0a', 'border-color': '#ef4444', color: '#fca5a5', shape: 'round-rectangle' } },
  { selector: '.intake',   style: { 'background-color': '#2e1065', 'border-color': '#9333ea', color: '#d8b4fe' } },
  { selector: '.neutral',  style: { 'background-color': '#1e293b', 'border-color': '#64748b', color: '#cbd5e1' } },
  { selector: '.ready',    style: { 'background-color': '#14532d', 'border-color': '#22c55e', color: '#86efac', shape: 'round-rectangle' } },
  { selector: '.channel',  style: { 'background-color': '#7c2d12', 'border-color': '#f97316', color: '#fdba74' } },
  { selector: '.decision', style: { 'background-color': '#1c1917', 'border-color': '#ca8a04', color: '#fef08a', shape: 'diamond', 'min-width': '110px', 'min-height': '70px' } },
  {
    selector: 'edge',
    style: {
      label:                'data(label)',
      'font-size':          '9px',
      'font-family':        "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
      'curve-style':        'bezier',
      'target-arrow-shape': 'triangle',
      'line-color':         '#334155',
      'target-arrow-color': '#334155',
      color:                '#64748b',
      'text-background-color':   '#0f172a',
      'text-background-opacity': 1,
      'text-background-padding': '3px',
      width:                2,
      'arrow-scale':        1.2,
    },
  },
  {
    selector: '.feedback',
    style: {
      'line-style':         'dashed',
      'line-dash-pattern':  [6, 3],
      'line-color':         '#475569',
      'target-arrow-color': '#475569',
    },
  },
];

/**
 * Assembles the full Cytoscape stylesheet for the current overlay state.
 * Domain outlines are applied first; path overlays on top so path border
 * colours take precedence on shared nodes.
 */
function buildStylesheet(diagramData, activePaths, activeDomains) {
  const stylesheet = [...BASE_STYLESHEET];
  if (activeDomains.size > 0) applyDomainOutlines(stylesheet, diagramData, activeDomains);
  if (activePaths.size   > 0) applyPathOverlays(stylesheet, diagramData, activePaths);
  return stylesheet;
}

/**
 * Adds an outline ring outside the node border for each active domain so it
 * never visually conflicts with the path border colour on shared nodes.
 */
function applyDomainOutlines(stylesheet, diagramData, activeDomains) {
  for (const domainName of activeDomains) {
    const domain = diagramData.domains[domainName];
    if (!domain) continue;

    for (const nodeId of (domain.nodes || [])) {
      stylesheet.push({
        selector: `#${nodeId}`,
        style: {
          'outline-color':  domain.color,
          'outline-width':  6,
          'outline-style':  'solid',
          'outline-offset': 3,
          opacity:          1.0,
        },
      });
    }
  }
}

/**
 * Dims all elements not on any active path, then re-lights path nodes
 * (coloured border) and path edges (coloured line + increased width).
 */
function applyPathOverlays(stylesheet, diagramData, activePaths) {
  const highlightedNodeIds = new Set();
  const highlightedEdgeIds = new Set();

  for (const pathName of activePaths) {
    const path = diagramData.paths[pathName];
    if (!path) continue;
    (path.nodes || []).forEach(id => highlightedNodeIds.add(id));
    (path.edges || []).forEach(id => highlightedEdgeIds.add(id));
  }

  stylesheet.push({ selector: 'node:not(.subgraph)', style: { opacity: 0.2 } });
  stylesheet.push({ selector: 'edge',                style: { opacity: 0.1 } });
  stylesheet.push({ selector: '.subgraph',           style: { opacity: 0.7 } });

  for (const nodeId of highlightedNodeIds) {
    stylesheet.push({ selector: `#${nodeId}`, style: { opacity: 1.0 } });
  }
  for (const edgeId of highlightedEdgeIds) {
    stylesheet.push({ selector: `#${edgeId}`, style: { opacity: 1.0 } });
  }

  for (const pathName of activePaths) {
    const path = diagramData.paths[pathName];
    if (!path) continue;

    for (const nodeId of (path.nodes || [])) {
      stylesheet.push({
        selector: `#${nodeId}`,
        style: { 'border-color': path.color, 'border-width': 4, opacity: 1.0 },
      });
    }
    for (const edgeId of (path.edges || [])) {
      stylesheet.push({
        selector: `#${edgeId}`,
        style: {
          'line-color':         path.color,
          'target-arrow-color': path.color,
          width:                5,
          opacity:              1.0,
        },
      });
    }
  }
}

// ── App state ─────────────────────────────────────────────────────────────────

let cyInstance        = null;
let currentDiagramId  = null;
let activePaths       = new Set(DEFAULT_ACTIVE_PATHS);
let activeDomains     = new Set(DEFAULT_ACTIVE_DOMAINS);
let loadedDiagramsData = {};

// ── Diagram rendering ─────────────────────────────────────────────────────────

/**
 * Load a diagram by ID: swaps Cytoscape elements, re-runs layout,
 * rebuilds the toggle UI panels, and re-applies the stylesheet.
 */
function loadDiagram(diagramId) {
  currentDiagramId = diagramId;
  const diagramData = loadedDiagramsData[diagramId];

  document.getElementById('header-subtitle').textContent = diagramData.title;

  cyInstance.elements().remove();
  cyInstance.add(diagramData.elements);
  cyInstance.layout({ ...diagramData.layout, fit: true, animate: false }).run();

  buildPathToggles(diagramData);
  buildDomainToggles(diagramData);
  rebuildStylesheet();
}

function rebuildStylesheet() {
  const diagramData = loadedDiagramsData[currentDiagramId];
  cyInstance.style(buildStylesheet(diagramData, activePaths, activeDomains));
}

// ── Toggle UI builders ────────────────────────────────────────────────────────

function buildPathToggles(diagramData) {
  const containerEl = document.getElementById('path-toggles');
  const noPathsMsg  = document.getElementById('no-paths-msg');
  containerEl.innerHTML = '';

  const pathNames = Object.keys(diagramData.paths || {});
  if (pathNames.length === 0) {
    noPathsMsg.style.display = 'block';
    return;
  }
  noPathsMsg.style.display = 'none';

  for (const pathName of pathNames) {
    const path     = diagramData.paths[pathName];
    const isActive = activePaths.has(pathName);

    const labelEl = document.createElement('label');
    labelEl.className = 'toggle-item';

    const inputEl = document.createElement('input');
    inputEl.type    = 'checkbox';
    inputEl.name    = 'path';
    inputEl.value   = pathName;
    inputEl.checked = isActive;
    inputEl.addEventListener('change', (changeEvent) => {
      if (changeEvent.target.checked) activePaths.add(pathName);
      else                            activePaths.delete(pathName);
      rebuildStylesheet();
    });

    const dotEl = document.createElement('span');
    dotEl.className        = 'dot';
    dotEl.style.background = path.color;

    labelEl.appendChild(inputEl);
    labelEl.appendChild(dotEl);
    labelEl.appendChild(document.createTextNode(' ' + path.label));
    containerEl.appendChild(labelEl);
  }
}

function buildDomainToggles(diagramData) {
  const containerEl  = document.getElementById('domain-toggles');
  const noDomainsMsg = document.getElementById('no-domains-msg');
  containerEl.innerHTML = '';

  const domainNames = Object.keys(diagramData.domains || {});
  if (domainNames.length === 0) {
    noDomainsMsg.style.display = 'block';
    return;
  }
  noDomainsMsg.style.display = 'none';

  for (const domainName of domainNames) {
    const domain   = diagramData.domains[domainName];
    const isActive = activeDomains.has(domainName);

    const labelEl = document.createElement('label');
    labelEl.className = 'toggle-item';

    const inputEl = document.createElement('input');
    inputEl.type    = 'checkbox';
    inputEl.name    = 'domain';
    inputEl.value   = domainName;
    inputEl.checked = isActive;
    inputEl.addEventListener('change', (changeEvent) => {
      if (changeEvent.target.checked) activeDomains.add(domainName);
      else                            activeDomains.delete(domainName);
      rebuildStylesheet();
    });

    const dotEl = document.createElement('span');
    dotEl.className        = 'dot';
    dotEl.style.background = domain.color;

    labelEl.appendChild(inputEl);
    labelEl.appendChild(dotEl);
    labelEl.appendChild(document.createTextNode(' ' + domain.label));
    containerEl.appendChild(labelEl);
  }
}

function buildDiagramSelector(firstDiagramId) {
  const containerEl = document.getElementById('diagram-selector');
  containerEl.innerHTML = '';

  for (const [diagramId, data] of Object.entries(loadedDiagramsData)) {
    const labelEl = document.createElement('label');
    labelEl.className = 'toggle-item';

    const inputEl = document.createElement('input');
    inputEl.type    = 'radio';
    inputEl.name    = 'diagram';
    inputEl.value   = diagramId;
    inputEl.checked = diagramId === firstDiagramId;
    inputEl.addEventListener('change', () => {
      if (inputEl.checked) loadDiagram(diagramId);
    });

    labelEl.appendChild(inputEl);
    labelEl.appendChild(document.createTextNode(' ' + data.title));
    containerEl.appendChild(labelEl);
  }
}

/**
 * First-time setup: initialise Cytoscape (runs once) and render all diagrams.
 * Subsequent pulls call this again; Cytoscape is reused.
 */
function renderViewerWithData(diagramsData) {
  loadedDiagramsData = diagramsData;

  if (!cyInstance) {
    cytoscape.use(cytoscapeDagre);
    cyInstance = cytoscape({
      container:          document.getElementById('cy'),
      elements:           [],
      style:              BASE_STYLESHEET,
      minZoom:            0.1,
      maxZoom:            4.0,
      userZoomingEnabled: true,
      userPanningEnabled: true,
    });
    document.getElementById('btn-reset').addEventListener('click', () => {
      cyInstance.fit(undefined, 50);
    });
  }

  // Reset overlay state when switching data sets
  activePaths   = new Set(DEFAULT_ACTIVE_PATHS);
  activeDomains = new Set(DEFAULT_ACTIVE_DOMAINS);

  const firstDiagramId = Object.keys(diagramsData)[0];
  buildDiagramSelector(firstDiagramId);
  loadDiagram(firstDiagramId);
}

// ── Pull flow ─────────────────────────────────────────────────────────────────

/**
 * Fetch all diagram files from GitHub, parse them, and render the viewer.
 * Handles auth errors (401/403) by clearing the PAT and re-showing the modal.
 */
async function pullAndRenderDiagrams(patValue) {
  setPullButtonLoading(true);
  showCanvasOverlay('Fetching diagrams from GitHub…');

  try {
    const diagramFiles = await listDiagramFiles(patValue);
    if (diagramFiles.length === 0) {
      throw new Error(`No .md files found in ${GITHUB_OWNER}/${GITHUB_REPO}/${GITHUB_DIAGRAMS_PATH}`);
    }

    const diagramsData = {};
    for (const fileInfo of diagramFiles.sort((a, b) => a.name.localeCompare(b.name))) {
      const markdownText = await fetchFileMarkdown(patValue, fileInfo.url);
      const diagramId    = fileInfo.name.replace(/\.md$/, '');
      const diagramData  = buildDiagramDataFromMarkdown(diagramId, markdownText);
      if (diagramData) diagramsData[diagramId] = diagramData;
    }

    if (Object.keys(diagramsData).length === 0) {
      throw new Error('No diagrams could be parsed — check that the files contain Mermaid blocks.');
    }

    hideCanvasOverlay();
    renderViewerWithData(diagramsData);
  } catch (fetchError) {
    const isAuthError = fetchError.message.includes('401') || fetchError.message.includes('403');

    showCanvasOverlay(
      isAuthError
        ? 'Authentication failed. Check your GitHub token.'
        : `Error: ${fetchError.message}`,
      true,
    );

    if (isAuthError) {
      clearStoredPat();
      showAuthModal('Token rejected by GitHub (401/403). Please enter a valid PAT.');
    }
  } finally {
    setPullButtonLoading(false);
  }
}

// ── Event wiring ──────────────────────────────────────────────────────────────

function wireHeaderButtons() {
  document.getElementById('btn-pull').addEventListener('click', () => {
    const storedPat = loadStoredPat();
    if (!storedPat) { showAuthModal(); return; }
    pullAndRenderDiagrams(storedPat);
  });

  document.getElementById('btn-token').addEventListener('click', () => {
    showAuthModal();
  });
}

function wireAuthModal() {
  const saveBtn    = document.getElementById('btn-save-pat');
  const cancelBtn  = document.getElementById('btn-cancel-modal');
  const patInput   = document.getElementById('pat-input');
  const errorEl    = document.getElementById('modal-error');
  const toggleBtn  = document.getElementById('btn-toggle-pat-visibility');

  saveBtn.addEventListener('click', async () => {
    const patValue = patInput.value.trim();
    if (!patValue) {
      errorEl.textContent   = 'Please enter a token before saving.';
      errorEl.style.display = 'block';
      return;
    }
    savePat(patValue);
    hideAuthModal();
    patInput.value = '';
    await pullAndRenderDiagrams(patValue);
  });

  cancelBtn.addEventListener('click', () => hideAuthModal());

  toggleBtn.addEventListener('click', () => {
    patInput.type = patInput.type === 'password' ? 'text' : 'password';
  });

  // Allow Enter key to submit the token input
  patInput.addEventListener('keydown', (keyboardEvent) => {
    if (keyboardEvent.key === 'Enter') saveBtn.click();
  });
}

// ── Entry point ───────────────────────────────────────────────────────────────

/**
 * Boot sequence: wire all controls, then render via one of two paths:
 *
 *   Fast path — diagrams-data.js was pre-generated by build.py / the GitHub
 *   Action and loaded as a <script> tag. No network request, no auth needed.
 *
 *   Fallback path — diagrams-data.js is absent (e.g. first deploy before the
 *   Action ran, or a local dev environment). Show the PAT modal and fetch live
 *   from the GitHub API.
 */
function initApp() {
  wireHeaderButtons();
  wireAuthModal();

  // Fast path: pre-generated data is already in memory — render immediately.
  if (typeof DIAGRAMS_DATA !== 'undefined' && Object.keys(DIAGRAMS_DATA).length > 0) {
    hideCanvasOverlay();
    renderViewerWithData(DIAGRAMS_DATA);
    return;
  }

  // Fallback: live fetch via GitHub API (requires a PAT in localStorage).
  showCanvasOverlay('Initialising…');
  const storedPat = loadStoredPat();
  if (!storedPat) {
    hideCanvasOverlay();
    showAuthModal();
    return;
  }

  pullAndRenderDiagrams(storedPat);
}

document.addEventListener('DOMContentLoaded', initApp);
