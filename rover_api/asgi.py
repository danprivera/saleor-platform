"""ASGI entry point for the Rover Saleor API image.

Wraps Saleor's own final ``saleor.asgi:application`` (health check, gzip, CORS
and telemetry included) with the HSTS middleware. Nothing inside Saleor changes.
"""

from saleor.asgi import application as saleor_application

from .hsts import hsts_middleware

application = hsts_middleware(saleor_application)
