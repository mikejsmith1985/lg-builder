"""
Base agent service scaffolding for API-hosted SDLC agents.

This module provides the foundation for hosting agent services on Azure Functions,
Azure App Service, or equivalent cloud platforms. Each agent (Intake, Validator,
Gap, Jira) inherits from BaseAgentService to ensure consistent API contracts,
authentication, security boundaries, and health check endpoints.
"""

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Dict, Any, Optional
from enum import Enum
import logging
from dataclasses import dataclass

# Setup logging with structured output
logger = logging.getLogger(__name__)


class AgentType(str, Enum):
    """Enumeration of agent service types."""
    INTAKE = "intake"
    VALIDATOR = "validator"
    GAP = "gap"
    JIRA = "jira"
    # ── Build & production workflow agents ──
    BUILD_ASSIGNMENT = "build_assignment"
    AI_PLANNING = "ai_planning"
    PRODUCTION_VERIFY = "production_verify"
    MONITORING_SCAN = "monitoring_scan"


class HealthStatus(str, Enum):
    """Health check status indicators."""
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"


@dataclass
class HealthCheckResponse:
    """
    Standard health check response format.

    Provides operational readiness information for orchestrator and load balancers.
    """
    status: HealthStatus
    service_name: str
    version: str
    timestamp: str
    uptime_seconds: int
    dependencies: Dict[str, bool]
    details: Optional[str] = None


@dataclass
class AgentServiceConfig:
    """
    Configuration for agent service initialization.

    Supports environment-based configuration for flexible deployment across
    different cloud platforms (Azure, AWS, GCP) and local development.
    """
    service_name: str
    agent_type: AgentType
    version: str
    environment: str  # "development", "staging", "production"
    log_level: str = "INFO"
    cors_allowed_origins: list = None
    auth_enabled: bool = True
    request_timeout_seconds: int = 30
    max_request_size_bytes: int = 1_000_000  # 1MB default


class BaseAgentService(ABC):
    """
    Abstract base class for all agent services.

    Provides:
    - Standardized API request/response handling
    - Health check and readiness endpoints
    - Authentication and security boundary enforcement
    - Structured logging and error handling
    - Compatible with Azure Functions, App Service, and local deployment
    """

    def __init__(self, config: AgentServiceConfig):
        """
        Initialize agent service with configuration.

        Args:
            config: AgentServiceConfig instance with service setup
        """
        self.config = config
        self.service_name = config.service_name
        self.agent_type = config.agent_type
        self.version = config.version
        self.environment = config.environment
        self.start_timestamp = datetime.now(timezone.utc)

        # Setup logging
        self._setup_logging()

        # Track dependencies status
        self.dependencies_status: Dict[str, bool] = {}

        logger.info(
            f"Initialized {self.service_name} ({self.agent_type.value}) "
            f"version {self.version} in {self.environment} environment"
        )

    def _setup_logging(self) -> None:
        """Configure structured logging for the service."""
        logging_level = getattr(logging, self.config.log_level, logging.INFO)
        logging.basicConfig(
            level=logging_level,
            format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )

    @abstractmethod
    async def process_request(self, request_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Process a request through the agent.

        Subclasses must implement their specific agent logic.

        Args:
            request_data: Input data for the agent

        Returns:
            Dictionary containing agent output

        Raises:
            ValueError: If input validation fails
            Exception: For agent processing errors
        """
        pass

    def get_health_check(self) -> HealthCheckResponse:
        """
        Provide health check status for load balancers and orchestrator.

        Checks service readiness, dependency health, and operational metrics.

        Returns:
            HealthCheckResponse with current health status
        """
        uptime_seconds = int(
            (datetime.now(timezone.utc) - self.start_timestamp).total_seconds()
        )

        # Determine overall health based on dependencies
        all_dependencies_healthy = all(self.dependencies_status.values())
        health_status = (
            HealthStatus.HEALTHY if all_dependencies_healthy
            else HealthStatus.DEGRADED
        )

        return HealthCheckResponse(
            status=health_status,
            service_name=self.service_name,
            version=self.version,
            timestamp=datetime.now(timezone.utc).isoformat(),
            uptime_seconds=uptime_seconds,
            dependencies=self.dependencies_status,
            details=f"Service running in {self.environment}"
        )

    def get_readiness_check(self) -> Dict[str, Any]:
        """
        Provide readiness probe for Kubernetes or similar orchestrators.

        Indicates whether the service is ready to accept traffic.

        Returns:
            Dictionary with readiness status and details
        """
        all_ready = all(self.dependencies_status.values())

        return {
            "ready": all_ready,
            "service_name": self.service_name,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "dependencies": self.dependencies_status,
        }

    def validate_request(
        self,
        request_data: Dict[str, Any],
        required_fields: list[str]
    ) -> bool:
        """
        Validate that all required fields are present in request.

        Args:
            request_data: Input request dictionary
            required_fields: List of required field names

        Returns:
            True if all required fields present

        Raises:
            ValueError: If any required field is missing
        """
        missing_fields = [f for f in required_fields if f not in request_data]

        if missing_fields:
            error_message = f"Missing required fields: {', '.join(missing_fields)}"
            logger.error(f"Request validation failed: {error_message}")
            raise ValueError(error_message)

        return True

    def log_request(self, request_id: str, request_data: Dict[str, Any]) -> None:
        """
        Log incoming request with structure suitable for observability.

        Args:
            request_id: Unique identifier for the request
            request_data: Request payload
        """
        logger.info(
            f"Request {request_id} received",
            extra={
                "request_id": request_id,
                "agent_type": self.agent_type.value,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )

    def log_response(
        self,
        request_id: str,
        success: bool,
        duration_ms: float,
        error_message: Optional[str] = None
    ) -> None:
        """
        Log response metrics for tracing and observability.

        Args:
            request_id: Request identifier
            success: Whether request succeeded
            duration_ms: Processing time in milliseconds
            error_message: Error message if applicable
        """
        log_level = logging.INFO if success else logging.ERROR
        logger.log(
            log_level,
            f"Request {request_id} completed",
            extra={
                "request_id": request_id,
                "agent_type": self.agent_type.value,
                "success": success,
                "duration_ms": duration_ms,
                "error": error_message,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )

    def set_dependency_status(self, dependency_name: str, is_healthy: bool) -> None:
        """
        Update the health status of a dependency.

        Args:
            dependency_name: Name of the dependency (e.g., "database", "llm_api")
            is_healthy: Whether dependency is healthy
        """
        self.dependencies_status[dependency_name] = is_healthy
        status_str = "healthy" if is_healthy else "unhealthy"
        logger.warning(
            f"Dependency {dependency_name} is now {status_str}"
        )


class AuthenticationHandler:
    """
    Centralized authentication and security boundary enforcement.

    Supports:
    - Azure Managed Identity (for Azure Functions/App Service)
    - API key authentication
    - Bearer token validation
    - Request validation and sanitization
    """

    def __init__(self, auth_enabled: bool, environment: str):
        """
        Initialize authentication handler.

        Args:
            auth_enabled: Whether authentication is required
            environment: Deployment environment
        """
        self.auth_enabled = auth_enabled
        self.environment = environment

    def authenticate_request(self, request_headers: Dict[str, str]) -> bool:
        """
        Validate request authentication credentials.

        Args:
            request_headers: HTTP request headers

        Returns:
            True if request is authenticated

        Raises:
            ValueError: If authentication fails
        """
        if not self.auth_enabled:
            return True

        # In development, authentication can be optional
        if self.environment == "development":
            logger.warning("Authentication disabled in development environment")
            return True

        # Check for Bearer token or API key
        authorization_header = request_headers.get("Authorization", "")

        if not authorization_header:
            raise ValueError("Missing Authorization header")

        # Validate Bearer token format
        if not authorization_header.startswith("Bearer "):
            raise ValueError("Invalid Authorization header format")

        token = authorization_header[7:]  # Remove "Bearer " prefix
        return self._validate_token(token)

    def _validate_token(self, token: str) -> bool:
        """
        Validate the authentication token.

        In production, integrate with Azure AD / OAuth2 provider.

        Args:
            token: Bearer token to validate

        Returns:
            True if token is valid

        Raises:
            ValueError: If token is invalid
        """
        if not token:
            raise ValueError("Empty token")

        # TODO: Integrate with Azure AD / OAuth2 provider
        # For now, basic validation - token must be non-empty
        logger.info("Token validation passed (basic check)")
        return True


class SecurityBoundary:
    """
    Define and enforce security boundaries for agent services.

    Ensures:
    - Input sanitization
    - Request size limits
    - Rate limiting (future)
    - Sensitive data masking in logs
    """

    def __init__(self, max_request_size_bytes: int):
        """
        Initialize security boundary.

        Args:
            max_request_size_bytes: Maximum allowed request payload size
        """
        self.max_request_size_bytes = max_request_size_bytes

    def validate_request_size(self, request_data: Dict[str, Any]) -> bool:
        """
        Validate that request does not exceed size limits.

        Args:
            request_data: Request payload

        Returns:
            True if request size is acceptable

        Raises:
            ValueError: If request exceeds size limit
        """
        import json
        request_json = json.dumps(request_data)
        request_size = len(request_json.encode('utf-8'))

        if request_size > self.max_request_size_bytes:
            raise ValueError(
                f"Request size {request_size} bytes exceeds limit "
                f"of {self.max_request_size_bytes} bytes"
            )

        return True

    def sanitize_output(self, output_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Sanitize response output to prevent sensitive data leakage.

        Args:
            output_data: Response data to sanitize

        Returns:
            Sanitized response data
        """
        # Remove sensitive fields from output
        sensitive_keys = {"api_key", "token", "password", "secret"}
        sanitized = {}

        for key, value in output_data.items():
            if key.lower() in sensitive_keys:
                sanitized[key] = "***REDACTED***"
            elif isinstance(value, dict):
                sanitized[key] = self.sanitize_output(value)
            else:
                sanitized[key] = value

        return sanitized
