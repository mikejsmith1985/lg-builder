"""
DEPLOYMENT AND SECURITY DOCUMENTATION FOR AGENT SERVICES

This document outlines the approved hosting solution, security boundaries,
authentication strategy, and deployment patterns for SDLC agent services.
"""

# ============================================================================
# 1. APPROVED API HOSTING SOLUTION
# ============================================================================

HOSTING_SOLUTION = """
APPROVED PLATFORMS:
- Primary: Azure Functions (serverless, scale-to-zero, cost-efficient)
- Alternative: Azure App Service (more control, persistent services)
- Equivalent: AWS Lambda, Google Cloud Functions (cross-cloud portable)

SELECTION CRITERIA:
✓ Enterprise-grade infrastructure
✓ Zero-trust security model
✓ Managed identities (no credential rotation)
✓ Built-in monitoring and logging
✓ Auto-scaling based on demand
✓ VNet/VPC integration for internal networks

AZURE FUNCTIONS SPECIFICS:
- Runtime: Python 3.11+
- Trigger: HTTP trigger with authentication
- Storage: Managed by Azure (credentials via managed identity)
- Cold start: <2s typical
- Scalability: Auto-scales from 0 to thousands of concurrent instances
- Cost: Pay-per-execution (no idle costs)

DEPLOYMENT PATTERN:
Each agent service deploys as an independent Azure Function:
  - IntakeAgentService → intake-agent-func
  - ValidatorAgentService → validator-agent-func
  - GapAgentService → gap-agent-func
  - JiraAgentService → jira-agent-func

Orchestrator (LangGraph) can be deployed separately:
  - LangGraph Orchestrator → orchestrator-func (or Azure App Service for persistence)
"""

# ============================================================================
# 2. SECURITY BOUNDARIES
# ============================================================================

SECURITY_BOUNDARIES = """
BOUNDARY 1: NETWORK ISOLATION
- Agents deployed in private VNet/VPC
- Traffic through Azure API Management (API Gateway)
- Only orchestrator has direct agent access
- External requests blocked at network layer

BOUNDARY 2: AUTHENTICATION & AUTHORIZATION
- ServiceNow webhook → API Management (validate origin)
- API Management → Orchestrator (Bearer token via Managed Identity)
- Orchestrator → Agents (Managed Identity authentication)
- Agents → External APIs (Service principal or Managed Identity)

AUTHENTICATION FLOW:
  1. Incoming ServiceNow webhook
     └→ API Management validates request signature
     └→ Extracts ticket data
     
  2. Routes to Orchestrator
     └→ Authenticated via Azure AD (Managed Identity)
     └→ Bearer token in Authorization header
     
  3. Orchestrator routes to Agents
     └→ Each agent validated via Managed Identity
     └→ Request includes correlation ID for tracing
     
  4. Agents call external services (Jira, ServiceNow APIs)
     └→ Authenticated via service principal
     └→ Credentials managed in Azure Key Vault

BOUNDARY 3: DATA PROTECTION
- TLS 1.3 for all transport (enforced at infrastructure)
- Sensitive data (passwords, tokens) never logged
- Request/response sanitization in SecurityBoundary class
- PII masking in logging output
- Encryption at rest for any stored data

BOUNDARY 4: INPUT VALIDATION
- Request size limits enforced (1MB default)
- Payload structure validation
- Field type checking via Pydantic
- SQL injection prevention (parameterized queries)
- XSS prevention (output encoding)

BOUNDARY 5: RATE LIMITING
- API Management enforces rate limits per client
- Per-agent request queuing (future)
- Exponential backoff for retries
- Circuit breaker pattern for external services
"""

# ============================================================================
# 3. AUTHENTICATION HANDLER SPECIFICATION
# ============================================================================

AUTH_HANDLER_SPEC = """
class AuthenticationHandler:
    Purpose: Centralized auth and security enforcement
    
    Methods:
    
    1. authenticate_request(request_headers: Dict[str, str]) -> bool
       - Validates Bearer token in Authorization header
       - Supports Azure AD token validation (production)
       - Optional in development environment
       - Raises ValueError if token missing or invalid
       - Environment-aware: different rules for dev/prod
       
    2. _validate_token(token: str) -> bool
       - Delegates to Azure AD / OAuth2 provider (production)
       - Future integration point for identity validation
       - Returns True if token valid, raises ValueError otherwise
       
    Configuration:
    - auth_enabled: bool (disable for local development)
    - environment: str (development, staging, production)
    
    Token Format:
    Authorization: Bearer eyJhbGc... (standard JWT format)
    
    Validation Strategy:
    1. Extract token from "Bearer <token>" header
    2. Decode token signature (verify Azure AD issuer)
    3. Check token expiration (must be future-dated)
    4. Validate scopes (must include "agent-service" scope)
    5. Return True if all checks pass
"""

# ============================================================================
# 4. SECURITY BOUNDARY CLASS SPECIFICATION
# ============================================================================

SECURITY_BOUNDARY_SPEC = """
class SecurityBoundary:
    Purpose: Input/output sanitization and validation
    
    Methods:
    
    1. validate_request_size(request_data: Dict) -> bool
       - Checks JSON payload size
       - Default limit: 1MB (1_000_000 bytes)
       - Raises ValueError if exceeded
       - Prevents DoS attacks via large payloads
       
    2. sanitize_output(output_data: Dict) -> Dict
       - Removes sensitive fields from response
       - Sensitive keys: api_key, token, password, secret
       - Replaces with "***REDACTED***"
       - Recursive sanitization for nested objects
       - Prevents accidental credential leakage in logs
       
    Configuration:
    - max_request_size_bytes: int (default 1_000_000)
    
    Sanitization Rules:
    - Any key matching: api_key, token, password, secret (case-insensitive)
    - Nested objects sanitized recursively
    - Sanitization happens before logging
    - Original data preserved internally
"""

# ============================================================================
# 5. HEALTH CHECK ENDPOINTS
# ============================================================================

HEALTH_ENDPOINTS = """
ENDPOINT 1: GET /health
Purpose: Load balancer health checks and monitoring
Status Code:
  - 200: Service healthy
  - 503: Service degraded or unhealthy
Response:
{
    "status": "healthy",  // healthy, degraded, unhealthy
    "service_name": "Validator Agent",
    "version": "0.1.0",
    "timestamp": "2026-05-26T07:00:00Z",
    "uptime_seconds": 3600,
    "dependencies": {
        "llm_api": true,
        "database": true,
        "cache": false
    },
    "details": "Service running in production"
}

ENDPOINT 2: GET /ready
Purpose: Kubernetes-style readiness probe
Status Code:
  - 200: Ready to accept traffic
  - 503: Not ready (initialization or dependency issue)
Response:
{
    "ready": true,
    "service_name": "Validator Agent",
    "timestamp": "2026-05-26T07:00:00Z",
    "dependencies": {
        "llm_api": true,
        "database": true
    }
}

ENDPOINT 3: POST /process
Purpose: Agent request processing
Headers:
  - Authorization: Bearer <token> (required in production)
  - X-Request-ID: <uuid> (recommended for tracing)
  - Content-Type: application/json
Status Code:
  - 200: Successful processing
  - 400: Validation error (bad request)
  - 401: Authentication failed
  - 500: Processing error
Response:
{
    "success": true,
    "request_id": "550e8400-e29b-41d4-a716-446655440000",
    "data": { /* agent output */ },
    "duration_ms": 245.5
}

ENDPOINT 4: GET /info
Purpose: Service metadata and configuration
Response:
{
    "service_name": "Validator Agent",
    "version": "0.1.0",
    "agent_type": "validator",
    "environment": "production",
    "auth_enabled": true,
    "max_request_size_bytes": 1000000
}
"""

# ============================================================================
# 6. DEPLOYMENT GUIDE
# ============================================================================

DEPLOYMENT_GUIDE = """
STEP 1: Prepare Azure Resources
  - Create Azure Function App (Python 3.11)
  - Create System-Assigned Managed Identity
  - Create Azure Key Vault (for external API secrets)
  - Grant Function access to Key Vault via Managed Identity
  - Configure VNet integration (private endpoint)

STEP 2: Configure Environment Variables
  In Azure Function Configuration:
  
  AGENT_TYPE=validator              # intake, validator, gap, jira
  ENVIRONMENT=production            # development, staging, production
  AUTH_ENABLED=true                 # enable production auth
  LOG_LEVEL=INFO                    # DEBUG, INFO, WARNING, ERROR
  CORS_ALLOWED_ORIGINS=             # comma-separated or empty
  
  External Service Configs (from Key Vault):
  LLM_API_KEY=@Microsoft.KeyVault(SecretUri=...)
  JIRA_API_TOKEN=@Microsoft.KeyVault(SecretUri=...)
  SERVICENOW_API_KEY=@Microsoft.KeyVault(SecretUri=...)

STEP 3: Deploy Agent Service
  - Build: python -m pip install -r requirements.txt
  - Package: func azure functionapp publish <function-app-name>
  - Verify: curl https://<function-app-name>.azurewebsites.net/info

STEP 4: Configure API Management (APIM)
  - Create API in APIM for each agent service
  - Set backend URL to agent function
  - Add validation policy (request size, headers)
  - Enable authentication (Azure AD)
  - Configure rate limiting (100 req/min per client)

STEP 5: Monitor and Alert
  - Enable Application Insights in Function App
  - Create alerts for:
    * High error rates (>5%)
    * Slow response times (>5s)
    * Authentication failures
    * Cold starts

STEP 6: Test Deployment
  curl -X POST https://<apim-gateway>/validator/process \\
    -H "Authorization: Bearer <token>" \\
    -H "Content-Type: application/json" \\
    -d '{"raw_title":"Test","raw_description":"Test description"}'
"""

# ============================================================================
# 7. CONFIGURATION REFERENCE
# ============================================================================

CONFIGURATION_REFERENCE = """
AgentServiceConfig Fields:

- service_name: str
  Display name for the service (e.g., "Validator Agent")
  
- agent_type: AgentType (enum)
  One of: INTAKE, VALIDATOR, GAP, JIRA
  Determines agent implementation class
  
- version: str
  Semantic version (e.g., "0.1.0")
  Incremented for each release
  
- environment: str
  One of: development, staging, production
  Controls auth enforcement and logging detail
  
- log_level: str
  One of: DEBUG, INFO, WARNING, ERROR
  Default: INFO
  
- cors_allowed_origins: list[str]
  CORS allowed origins (empty list = none)
  Default: None (CORS disabled)
  Example: ["https://orchestrator.example.com"]
  
- auth_enabled: bool
  Enable Bearer token authentication
  Default: True (always use in production)
  
- request_timeout_seconds: int
  Maximum request processing time
  Default: 30 seconds
  
- max_request_size_bytes: int
  Maximum request payload size
  Default: 1_000_000 (1 MB)
  Example: For large ticket descriptions, increase to 5_000_000
"""

# ============================================================================
# 8. OBSERVABILITY AND LOGGING
# ============================================================================

OBSERVABILITY = """
LOGGING STRATEGY:
- Structured logging (JSON format)
- Correlation IDs for request tracing
- Sensitive data masking (passwords, tokens)
- Log levels: DEBUG (dev), INFO (staging), WARNING (prod)

LOG FIELDS:
- timestamp: ISO 8601 UTC
- request_id: UUID or provided X-Request-ID
- service_name: Agent service name
- agent_type: intake, validator, gap, jira
- event: create, process, error, health
- duration_ms: Processing time in milliseconds
- status: success, error, validation_failed
- error_message: (if applicable)

EXAMPLE LOG ENTRY:
{
  "timestamp": "2026-05-26T07:00:00Z",
  "request_id": "550e8400-e29b-41d4-a716-446655440000",
  "service_name": "Validator Agent",
  "agent_type": "validator",
  "event": "process_complete",
  "duration_ms": 245.5,
  "status": "success",
  "is_ready": true
}

INTEGRATION WITH APPLICATION INSIGHTS:
- All logs automatically sent to Application Insights
- Metrics tracked: response time, error rate, throughput
- Alerts configured for anomalies
- Custom dimensions added for better filtering
- Distributed tracing across orchestrator and agents
"""

# ============================================================================
# Export for documentation
# ============================================================================

__all__ = [
    "HOSTING_SOLUTION",
    "SECURITY_BOUNDARIES",
    "AUTH_HANDLER_SPEC",
    "SECURITY_BOUNDARY_SPEC",
    "HEALTH_ENDPOINTS",
    "DEPLOYMENT_GUIDE",
    "CONFIGURATION_REFERENCE",
    "OBSERVABILITY",
]
