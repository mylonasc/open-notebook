"""Minimal TCP relay so Docker workloads can reach a host service.

Open Notebook runs its API + worker inside Docker. On this machine Strata's
OpenAI-compatible server binds only the tunnel interface (e.g. 10.8.0.6:8080),
which containers cannot route to. This relay runs in the host network
namespace, binds the Docker bridge gateway (default 172.17.0.1) and pipes
bytes both ways to the host-only service. Strata keeps requiring its bearer
key end-to-end; the relay never terminates TLS or injects credentials.

Usage (inside the python:3.12-slim container on the host network):

    docker run -d --name open-notebook-strata-relay \
        --network host --restart unless-stopped \
        -v <repo>/scripts:/opt/scripts:ro \
        python:3.12-slim python /opt/scripts/strata_tcp_relay.py \
        --listen 172.17.0.1:18080 --target 10.8.0.6:8080

From any container the service is then reachable at http://172.17.0.1:18080.
"""

import argparse
import socket
import threading


def pipe(src: socket.socket, dst: socket.socket) -> None:
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def handle(client: socket.socket, target: tuple[str, int]) -> None:
    try:
        upstream = socket.create_connection(target, timeout=10)
    except OSError:
        client.close()
        return
    # create_connection leaves its connect timeout on the socket. A large
    # prompt can take much longer to produce a first byte, so forward in
    # blocking mode and let the HTTP client enforce its request deadline.
    upstream.settimeout(None)
    threads = [
        threading.Thread(target=pipe, args=(client, upstream), daemon=True),
        threading.Thread(target=pipe, args=(upstream, client), daemon=True),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=3600)
    client.close()
    upstream.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--listen", required=True, help="bind address, e.g. 172.17.0.1:18080"
    )
    ap.add_argument(
        "--target", required=True, help="upstream address, e.g. 10.8.0.6:8080"
    )
    args = ap.parse_args()

    def parse(addr: str) -> tuple[str, int]:
        host, _, port = addr.rpartition(":")
        return (host or "0.0.0.0", int(port))

    listen_host, listen_port = parse(args.listen)
    target = parse(args.target)

    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((listen_host, listen_port))
    srv.listen(64)
    print(f"relay {listen_host}:{listen_port} -> {target[0]}:{target[1]}", flush=True)
    while True:
        client, _ = srv.accept()
        threading.Thread(target=handle, args=(client, target), daemon=True).start()


if __name__ == "__main__":
    main()
