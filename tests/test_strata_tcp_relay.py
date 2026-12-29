import socket
import unittest
from threading import Thread
from time import sleep
from unittest.mock import patch

from scripts import strata_tcp_relay


class StrataTcpRelayTest(unittest.TestCase):
    def test_connect_timeout_does_not_cut_off_a_slow_response(self):
        client, relay_client = socket.socketpair()
        relay_upstream, model = socket.socketpair()
        with client, relay_client, relay_upstream, model:
            client.settimeout(2)
            model.settimeout(2)
            # Simulate create_connection returning a socket whose connect
            # timeout is still applied, without waiting ten seconds per test.
            relay_upstream.settimeout(0.05)
            with patch.object(
                strata_tcp_relay.socket,
                "create_connection",
                return_value=relay_upstream,
            ) as connect:
                relay = Thread(
                    target=strata_tcp_relay.handle,
                    args=(relay_client, ("127.0.0.1", 8080)),
                    daemon=True,
                )
                relay.start()
                try:
                    client.sendall(b"prompt")
                    self.assertEqual(model.recv(6), b"prompt")
                    self.assertEqual(relay_upstream.gettimeout(), None)
                    sleep(0.1)
                    model.sendall(b"response")
                    self.assertEqual(client.recv(8), b"response")
                    connect.assert_called_once_with(("127.0.0.1", 8080), timeout=10)
                finally:
                    client.shutdown(socket.SHUT_WR)
                    model.shutdown(socket.SHUT_WR)
                    relay.join(timeout=2)
                self.assertFalse(relay.is_alive())
