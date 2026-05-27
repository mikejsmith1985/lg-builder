# Admin Console UI

A modern, responsive web interface for managing AI workflow administration, resource monitoring, and event approval.

## Overview

The Admin Console UI is a React 19 + Vite application that provides comprehensive management capabilities for:

- **Workflows** — Define and edit workflow configurations with validation rules
- **Resource Watchers** — Configure monitoring thresholds for system resources (CPU, memory, disk, network)
- **Notification Routes** — Set up and manage notification integrations (Discord, Slack, email)
- **Stop Event Queue** — Review and approve/reject system stop events through an interactive dashboard

The UI communicates with the backend FastAPI server (`../workflow-poc/admin_console_api.py`) via REST API and includes mock-data fallback for standalone development.

## Tech Stack

- **React 19** — Modern component framework
- **Vite 5** — Fast build tool and dev server
- **TypeScript** — Type-safe development
- **TailwindCSS 3** — Utility-first CSS styling
- **Axios** — HTTP client for API communication
- **Vitest** — Fast unit testing framework
- **Playwright** — End-to-end testing framework
- **React Router 6** — Client-side routing

## Installation

```bash
npm install
```

This installs all dependencies including development tools.

## Running the Application

### Development Mode

Start the development server:

```bash
npm run dev
```

The application will be available at **http://localhost:5173**.

The dev server automatically proxies `/api` requests to the backend FastAPI server running on `http://localhost:8000`. To start the backend API:

```bash
cd ../workflow-poc
python -m admin_console_api
```

### Production Build

Build the application for production:

```bash
npm run build
```

Output is generated in the `dist/` directory.

Preview the production build locally:

```bash
npm run preview
```

## Testing

### Unit Tests

Run unit tests using Vitest:

```bash
npm run test
```

Watch mode (re-runs on file changes):

```bash
npm run test:watch
```

Unit tests cover all React components, pages, API client, and utilities. Current coverage: **36 unit tests**.

### End-to-End Tests

Run Playwright E2E tests:

```bash
npm run test:e2e
```

E2E tests verify complete user workflows including:

- Navigation between pages
- Form submission and validation
- API integration
- UI state management
- Error handling and edge cases

Current coverage: **12 E2E tests**.

## Project Structure

```
src/
├── pages/
│   ├── Dashboard.tsx         # Workflow and status overview
│   ├── WorkflowEditor.tsx    # Create/edit workflow definitions
│   ├── WatcherManager.tsx    # Configure resource watchers
│   ├── NotificationRoutes.tsx # Manage notification integrations
│   └── StopEventQueue.tsx    # Approve/reject stop events
├── components/
│   └── Layout.tsx            # Shared header, sidebar, routing
├── api/
│   └── client.ts             # Axios client + mock data fallback
├── types.ts                  # TypeScript type definitions
├── App.tsx                   # Root component
└── main.tsx                  # Application entry point
```

## Pages

### Dashboard

Displays real-time status and metrics:

- Active workflows count
- System resource usage (watchers)
- Recent events and notifications
- Quick navigation to other features

### Workflow Editor

Manage workflow definitions:

- View all defined workflows
- Create new workflows with validation rules
- Edit existing workflows
- Delete workflows
- Rule configuration (conditions, actions, thresholds)

### Watcher Manager

Configure resource monitoring:

- CPU usage thresholds
- Memory utilization limits
- Disk space thresholds
- Network bandwidth limits
- Alert severity levels

### Notification Routes

Integrate external notification systems:

- Discord webhook configuration
- Slack webhook configuration
- Email routing setup
- Route filtering (which events trigger which routes)
- Test notification delivery

### Stop Event Queue

Manage approval workflow for system stop events:

- View pending stop events
- Review event details and impact analysis
- Approve stop events (proceed with system action)
- Reject stop events (cancel system action)
- Add notes/comments to events
- View approval history

## API Integration

The application communicates with the FastAPI backend at `/api/`. The Axios client automatically falls back to mock data when the backend is unavailable, allowing development and testing to proceed offline.

### API Endpoints

The backend provides 14 endpoints:

- **Workflows** — `GET/POST/PATCH/DELETE /workflows`
- **Watchers** — `GET/POST/PATCH/DELETE /watchers`
- **Notification Routes** — `GET/POST/PATCH/DELETE /notification-routes`
- **Stop Events** — `GET /stop-events`, `POST /stop-events/{id}/approve`, `POST /stop-events/{id}/reject`
- **Status** — `GET /status`

See `../workflow-poc/admin_console_api.py` for complete API documentation.

## Configuration

Environment variables (optional):

- `VITE_API_BASE_URL` — Override backend API base URL (default: `/api`)
- `VITE_ENVIRONMENT` — Set environment name for logging (default: `development`)

## Styling

The application uses TailwindCSS for styling. Customize themes by editing:

- `tailwind.config.js` — TailwindCSS configuration
- `src/index.css` — Global styles and CSS variables

## Troubleshooting

### Backend Connection Issues

If the UI cannot reach the backend:

1. Verify the FastAPI server is running on `http://localhost:8000`
2. Check browser console for CORS errors
3. Verify the Vite dev server proxy is configured correctly in `vite.config.ts`
4. Use mock data mode (automatic fallback) for UI development

### Build Issues

If you encounter build errors:

```bash
# Clear cache and reinstall
rm -rf node_modules dist
npm install
npm run build
```

### Test Failures

For test failures, check:

1. Backend server status (for integration tests)
2. Mock data configuration in `src/api/client.ts`
3. Playwright browser availability: `npx playwright install`

## Contributing

When adding new features:

1. Create a new page component in `src/pages/`
2. Add corresponding tests in `src/pages/<Component>.test.tsx`
3. Update `src/components/Layout.tsx` for new routes
4. Add API client methods in `src/api/client.ts` if needed
5. Run tests: `npm run test`
6. Test locally: `npm run dev`

## License

This project is part of the DBAI workflow automation platform.

## Support

For issues or questions:

1. Check existing GitHub issues
2. Review backend API documentation: `../workflow-poc/README.md`
3. Review test files for usage examples: `src/pages/*.test.tsx`
