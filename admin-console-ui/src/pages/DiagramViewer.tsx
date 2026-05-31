// DiagramViewer page — embeds the static SDLC Diagram Viewer served by the backend.
// The viewer iframe expands to fill the full content area by cancelling the Layout's padding
// with negative margins, then capping height to the viewport minus the sticky header.

/** Height of the sticky top header in the Layout shell, used to size the iframe correctly. */
const HEADER_HEIGHT_PX = 53;

export default function DiagramViewer() {
  return (
    <div
      className="-m-4 sm:-m-6 overflow-hidden"
      style={{ height: `calc(100vh - ${HEADER_HEIGHT_PX}px)` }}
    >
      <iframe
        src="/diagrams-viewer/"
        title="SDLC Diagram Viewer"
        className="w-full h-full border-0 block"
      />
    </div>
  );
}
