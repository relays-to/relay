"""aiosmtpd SMTP server."""

import datetime as dt
import logging
import signal
import sys
import time

from services.email.proxy_protocol import (
    ProxyProtocolController,
    proxy_protocol_timeout_seconds,
)
from services.email.tls import (
    MissingTlsCertificateError,
    create_tls_context,
    wait_for_certificate_and_key,
)

from .handlers import BalancerHandler, ImplicitTLSHandler, SMTPHandler

logger = logging.getLogger(__name__)


class SMTPServer:
    """Serve outgoing SMTP submissions over TLS only."""

    # Require a PROXY protocol header on the balancer port that Caddy L4 fronts.
    BALANCER_PROXY_PROTOCOL_TIMEOUT = dt.timedelta(seconds=3)

    def __init__(
        self,
        host="0.0.0.0",  # noqa: S104
        ports=(587, 465),
        implicit_tls_ports=(465,),
        tls_cert_path="",
        tls_key_path="",
        proxy_protocol_timeout: dt.timedelta | None = None,
        balancer_port: int | None = None,
    ):
        self.host = host
        self.ports = ports
        self.implicit_tls_ports = implicit_tls_ports
        self.tls_cert_path = tls_cert_path
        self.tls_key_path = tls_key_path
        self.proxy_protocol_timeout = proxy_protocol_timeout
        self.balancer_port = balancer_port
        self.controllers = []

    def start(self):
        tls_context = create_tls_context(self.tls_cert_path, self.tls_key_path)
        if (
            any(port in self.implicit_tls_ports for port in self.ports)
            and tls_context is None
        ):
            raise MissingTlsCertificateError
        for port in self.ports:
            if port in self.implicit_tls_ports:
                controller = ProxyProtocolController(
                    ImplicitTLSHandler(),
                    hostname=self.host,
                    port=port,
                    ssl_context=tls_context,
                    auth_require_tls=False,
                    proxy_protocol_timeout=proxy_protocol_timeout_seconds(
                        self.proxy_protocol_timeout
                    ),
                )
            else:
                controller = ProxyProtocolController(
                    SMTPHandler(),
                    hostname=self.host,
                    port=port,
                    tls_context=tls_context,
                    require_starttls=True,
                    auth_require_tls=True,
                    proxy_protocol_timeout=proxy_protocol_timeout_seconds(
                        self.proxy_protocol_timeout
                    ),
                )
            try:
                controller.start()
            except Exception:
                self.stop()
                raise
            self.controllers.append(controller)
            logger.info("SMTP server listening on %s:%s", self.host, port)
        if self.balancer_port:
            controller = ProxyProtocolController(
                BalancerHandler(),
                hostname=self.host,
                port=self.balancer_port,
                auth_require_tls=False,
                proxy_protocol_timeout=proxy_protocol_timeout_seconds(
                    self.BALANCER_PROXY_PROTOCOL_TIMEOUT
                ),
            )
            try:
                controller.start()
            except Exception:
                self.stop()
                raise
            self.controllers.append(controller)
            logger.info(
                "SMTP balancer server listening on %s:%s", self.host, self.balancer_port
            )

    def stop(self):
        for controller in self.controllers:
            controller.stop()
        self.controllers = []
        logger.info("SMTP server stopped")


def run_smtp_server(
    host="0.0.0.0",  # noqa: S104
    ports=(587, 465),
    implicit_tls_ports=(465,),
    tls_cert_path="",
    tls_key_path="",
    proxy_protocol_timeout: dt.timedelta | None = None,
    balancer_port: int | None = None,
):
    """Run the SMTP submission server until interrupted."""
    server = SMTPServer(
        host=host,
        ports=ports,
        implicit_tls_ports=implicit_tls_ports,
        tls_cert_path=tls_cert_path,
        tls_key_path=tls_key_path,
        proxy_protocol_timeout=proxy_protocol_timeout,
        balancer_port=balancer_port,
    )
    wait_for_certificate_and_key(tls_cert_path, tls_key_path)
    server.start()

    def handle_signal(signal_number, frame):
        server.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    while True:
        time.sleep(1)
