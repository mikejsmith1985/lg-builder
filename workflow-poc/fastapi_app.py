"""
FastAPI application wrapper for agent services.

Provides standardized HTTP endpoints for all agent services compatible with
Azure Functions, Azure App Service, and standard ASGI deployments. Integrates
with BaseAgentService for consistent behavior across all agents.
"""

from fastapi import FastAPI, HTTPException, Header, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from typing import Optional, Dict, Any
import time
import logging

from agent_service import (
    BaseAgentService,
    AgentServiceConfig,
    AuthenticationHandler,
    SecurityBoundary,
    HealthStatus,
)

logger = logging.getLogger(__name__)


class AgentServiceApplication:
    """
    Wraps an agent service instance with a FastAPI application.

    Provides standard HTTP endpoints:
    - POST /process — Process request through agent
    - GET /health — Health check endpoint
    - GET /ready — Readiness probe
    - GET /info — Service information
    """

    def __init__(self, agent_service: BaseAgentService):
        """
        Initialize the FastAPI application wrapper.

        Args:
            agent_service: Instance of BaseAgentService subclass
        """
        self.agent_service = agent_service
        self.config = agent_service.config
        self.auth_handler = AuthenticationHandler(
            auth_enabled=self.config.auth_enabled,
            environment=self.config.environment
        )
        self.security_boundary = SecurityBoundary(
            max_request_size_bytes=self.config.max_request_size_bytes
        )

        # Create FastAPI app with lifespan context
        self.app = FastAPI(
            title=f"{self.config.service_name} Agent Service",
            version=self.config.version,
            description=f"API endpoint for {self.config.service_name} agent",
            lifespan=self._lifespan(),
        )

        # Configure CORS if origins specified
        if self.config.cors_allowed_origins:
            self.app.add_middleware(
                CORSMiddleware,
                allow_origins=self.config.cors_allowed_origins,
                allow_credentials=True,
                allow_methods=["GET", "POST", "OPTIONS"],
                allow_headers=["*"],
            )

        # Add middleware for request logging
        self.app.middleware("http")(self._request_logging_middleware)

        # Register routes
        self._register_routes()

    @asynccontextmanager
    async def _lifespan(self):
        """
        Manage application lifespan (startup/shutdown).

        Logs startup and shutdown events for observability.
        """
        logger.info(f"Starting {self.config.service_name} service")
        yield
        logger.info(f"Shutting down {self.config.service_name} service")

    async def _request_logging_middleware(self, request: Request, call_next):
        """
        Log all incoming requests and responses for observability.

        Args:
            request: HTTP request
            call_next: Next middleware/handler

        Returns:
            HTTP response
        """
        request_id = request.headers.get("X-Request-ID", "unknown")
        start_time = time.time()

        try:
            response = await call_next(request)
            duration_ms = (time.time() - start_time) * 1000

            logger.info(
                f"Request {request_id} completed",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                }
            )

            return response

        except Exception as error:
            duration_ms = (time.time() - start_time) * 1000
            logger.error(
                f"Request {request_id} failed",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "error": str(error),
                    "duration_ms": duration_ms,
                }
            )
            raise

    def _register_routes(self):
        """Register API endpoints."""

        @self.app.post("/process")
        async def process_request(
            request_body: Dict[str, Any],
            authorization: Optional[str] = Header(None),
            x_request_id: Optional[str] = Header("unknown"),
        ):
            """
            Process a request through the agent service.

            Args:
                request_body: Request payload
                authorization: Authorization header for authentication
                x_request_id: Request ID for tracing

            Returns:
                Agent processing response

            Raises:
                HTTPException: If authentication fails or processing errors occur
            """
            try:
                # Authenticate request
                headers = {"Authorization": authorization} if authorization else {}
                self.auth_handler.authenticate_request(headers)

                # Validate request size
                self.security_boundary.validate_request_size(request_body)

                # Log request
                self.agent_service.log_request(x_request_id, request_body)

                # Process through agent
                start_time = time.time()
                response = await self.agent_service.process_request(request_body)
                duration_ms = (time.time() - start_time) * 1000

                # Sanitize output
                sanitized_response = self.security_boundary.sanitize_output(response)

                # Log success
                self.agent_service.log_response(
                    x_request_id,
                    success=True,
                    duration_ms=duration_ms,
                )

                return {
                    "success": True,
                    "request_id": x_request_id,
                    "data": sanitized_response,
                    "duration_ms": duration_ms,
                }

            except ValueError as validation_error:
                logger.error(f"Validation error: {validation_error}")
                self.agent_service.log_response(
                    x_request_id,
                    success=False,
                    duration_ms=(time.time() - start_time) * 1000,
                    error_message=str(validation_error),
                )
                raise HTTPException(
                    status_code=400,
                    detail=str(validation_error),
                )

            except Exception as error:
                logger.error(f"Processing error: {error}")
                self.agent_service.log_response(
                    x_request_id,
                    success=False,
                    duration_ms=(time.time() - start_time) * 1000,
                    error_message=str(error),
                )
                raise HTTPException(
                    status_code=500,
                    detail="Internal server error",
                )

        @self.app.get("/health")
        async def health_check():
            """
            Health check endpoint for load balancers and monitoring.

            Returns:
                Health status and dependencies
            """
            health_response = self.agent_service.get_health_check()

            status_code = (
                200 if health_response.status == HealthStatus.HEALTHY else 503
            )

            return JSONResponse(
                status_code=status_code,
                content={
                    "status": health_response.status.value,
                    "service_name": health_response.service_name,
                    "version": health_response.version,
                    "timestamp": health_response.timestamp,
                    "uptime_seconds": health_response.uptime_seconds,
                    "dependencies": health_response.dependencies,
                    "details": health_response.details,
                }
            )

        @self.app.get("/ready")
        async def readiness_check():
            """
            Kubernetes-style readiness probe.

            Returns:
                Readiness status for traffic routing
            """
            readiness_response = self.agent_service.get_readiness_check()

            status_code = 200 if readiness_response["ready"] else 503

            return JSONResponse(
                status_code=status_code,
                content=readiness_response
            )

        @self.app.get("/info")
        async def service_info():
            """
            Provide service information and metadata.

            Returns:
                Service name, version, and configuration details
            """
            return {
                "service_name": self.config.service_name,
                "version": self.config.version,
                "agent_type": self.config.agent_type.value,
                "environment": self.config.environment,
                "auth_enabled": self.config.auth_enabled,
                "max_request_size_bytes": self.config.max_request_size_bytes,
            }

    def get_app(self) -> FastAPI:
        """
        Get the FastAPI application instance.

        Returns:
            FastAPI app ready for deployment
        """
        return self.app
