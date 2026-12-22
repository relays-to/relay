from unittest.mock import MagicMock, patch

import pytest

from services.email.msa.server import SMTPServer


class TestSMTPServerInit:
    def test_init__defaults(self):
        server = SMTPServer()
        assert server.host == "0.0.0.0"
        assert server.ports == (587, 465)
        assert server.implicit_tls_ports == (465,)
        assert server.controllers == []

    def test_init__custom(self):
        server = SMTPServer(host="127.0.0.1", ports=(587,))
        assert server.host == "127.0.0.1"
        assert server.ports == (587,)


class TestSMTPServerLifecycle:
    @patch("services.email.msa.server.create_tls_context")
    @patch("services.email.msa.server.ProxyProtocolController")
    def test_start__creates_controller(
        self, mock_controller_class, mock_create_tls_context
    ):
        mock_controller = MagicMock()
        mock_controller_class.return_value = mock_controller
        mock_create_tls_context.return_value = MagicMock()
        server = SMTPServer()
        server.start()
        assert server.controllers == [mock_controller, mock_controller]
        assert mock_controller.start.call_count == 2

    @patch("services.email.msa.server.create_tls_context")
    @patch("services.email.msa.server.ProxyProtocolController")
    def test_stop__calls_controller_stop(
        self, mock_controller_class, mock_create_tls_context
    ):
        mock_controller = MagicMock()
        mock_controller_class.return_value = mock_controller
        mock_create_tls_context.return_value = MagicMock()
        server = SMTPServer()
        server.start()
        server.stop()
        assert mock_controller.stop.call_count == 2

    def test_stop__without_start(self):
        server = SMTPServer()
        server.stop()
        assert server.controllers == []

    def test_start__raises_when_implicit_tls_without_cert(self):
        server = SMTPServer()
        with pytest.raises(ValueError, match="Implicit TLS ports require"):
            server.start()

    @patch("services.email.msa.server.create_tls_context")
    @patch("services.email.msa.server.ProxyProtocolController")
    def test_start__starts_plain_port_without_certificate(
        self, mock_controller_class, mock_create_tls_context
    ):

        mock_create_tls_context.return_value = None
        server = SMTPServer(ports=(587,), implicit_tls_ports=())
        server.start()
        assert len(server.controllers) == 1
