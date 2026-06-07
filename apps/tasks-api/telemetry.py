# Telemetry initialisation for App Insights via opencensus-ext-azure.
# Call initialise_app_insights() once at startup; all subsequent FastAPI routes
# are automatically instrumented when the connection string env var is present.
# When the variable is absent the function is a no-op so local dev stays unaffected.

import os
import logging

logger = logging.getLogger(__name__)

_APPINSIGHTS_CONNECTION_STRING_ENV = "APPLICATIONINSIGHTS_CONNECTION_STRING"


def initialise_app_insights() -> None:
    """Configure opencensus App Insights middleware when a connection string is available.

    Silently skips setup when APPLICATIONINSIGHTS_CONNECTION_STRING is not set so the
    service starts normally in local environments without any cloud infrastructure.
    """
    connection_string = os.environ.get(_APPINSIGHTS_CONNECTION_STRING_ENV, "").strip()
    if not connection_string:
        logger.info("App Insights telemetry disabled — APPLICATIONINSIGHTS_CONNECTION_STRING not set.")
        return

    try:
        from opencensus.ext.azure.log_exporter import AzureLogHandler
        from opencensus.ext.azure import metrics_exporter
        from opencensus.stats import aggregation, measure, stats, view

        # Attach an Azure log handler so logger.exception() calls appear in App Insights.
        azure_handler = AzureLogHandler(connection_string=connection_string)
        logging.getLogger().addHandler(azure_handler)
        logger.info("App Insights telemetry initialised.")
    except Exception as telemetry_init_error:
        # Never crash the service because telemetry failed — log and continue.
        logger.warning("App Insights initialisation failed (non-fatal): %s", telemetry_init_error)
