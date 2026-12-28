#!/usr/bin/env python3
"""Fail if a site's TLS certificate is invalid or close to expiry."""

import argparse
import socket
import ssl
import sys
import time


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    parser.add_argument("--min-days", type=int, default=21)
    args = parser.parse_args()

    # The default context verifies the chain and hostname, as a browser would.
    context = ssl.create_default_context()
    try:
        with (
            socket.create_connection((args.host, 443), timeout=15) as sock,
            context.wrap_socket(sock, server_hostname=args.host) as tls,
        ):
            not_after = tls.getpeercert()["notAfter"]
    except OSError as error:  # includes ssl.SSLError and certificate failures
        print(f"FAIL {args.host}: {error}")
        return 1

    days = (ssl.cert_time_to_seconds(not_after) - time.time()) / 86400
    ok = days >= args.min_days
    print(
        f"{'OK' if ok else 'FAIL'} {args.host}: {days:.1f} days left "
        f"(expires {not_after}, minimum {args.min_days})"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
