#!/usr/bin/env python3
"""Warehouse 100: measure the site's response time with numbers, read-only (GET only), stdlib only.

Each sample opens a NEW connection (so DNS + TCP + TLS are paid every time, as a first visit pays them) and reports
dns / connect / tls / ttfb / total in milliseconds. The first sample of a run is labelled `first`, the rest `later`:
a function that was idle answers `first` slowly (cold start, Neon wake-up); the difference is the cold-start cost.

Fail loud: a non-2xx status, a timeout or a connection error is an error line and exit code 1; nothing is averaged
over a failure. Usage: scripts/measure_site_latency.py URL [--samples N] [--timeout S] [--json PATH]
"""
from __future__ import annotations

import argparse
import http.client
import json
import socket
import ssl
import statistics
import sys
import time
from urllib.parse import urlsplit


def sample(url: str, timeout: float) -> dict:
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError(f'unsupported URL (need http:// or https://): {url!r}')
    port = parts.port or (443 if parts.scheme == 'https' else 80)
    path = (parts.path or '/') + (f'?{parts.query}' if parts.query else '')
    t0 = time.perf_counter()
    addr = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)[0][4]
    t_dns = time.perf_counter()
    sock = socket.create_connection(addr[:2], timeout=timeout)
    t_conn = time.perf_counter()
    if parts.scheme == 'https':
        sock = ssl.create_default_context().wrap_socket(sock, server_hostname=parts.hostname)
    t_tls = time.perf_counter()
    try:
        conn = http.client.HTTPConnection(parts.hostname, port, timeout=timeout)
        conn.sock = sock
        conn.request('GET', path, headers={'Host': parts.netloc, 'Accept-Encoding': 'identity', 'Connection': 'close'})
        resp = conn.getresponse()
        resp.read(1)
        t_first = time.perf_counter()
        resp.read()
        t_end = time.perf_counter()
        status = resp.status
    finally:
        sock.close()
    ms = lambda a, b: round((b - a) * 1000, 1)  # noqa: E731
    return {'status': status, 'dns_ms': ms(t0, t_dns), 'connect_ms': ms(t_dns, t_conn), 'tls_ms': ms(t_conn, t_tls),
            'ttfb_ms': ms(t_tls, t_first), 'total_ms': ms(t0, t_end)}


def measure(url: str, samples: int, timeout: float) -> dict:
    if samples < 1:
        raise ValueError('samples must be >= 1')
    rows = []
    for i in range(samples):
        row = sample(url, timeout)
        if not 200 <= row['status'] < 300:
            raise RuntimeError(f'{url} answered HTTP {row["status"]} on sample {i + 1}; a failing page has no speed')
        row['kind'] = 'first' if i == 0 else 'later'
        rows.append(row)
    later = [r['ttfb_ms'] for r in rows[1:]]
    summary = {'url': url, 'samples': rows, 'first_ttfb_ms': rows[0]['ttfb_ms'],
               'later_ttfb_median_ms': statistics.median(later) if later else None}
    summary['cold_penalty_ms'] = (round(summary['first_ttfb_ms'] - summary['later_ttfb_median_ms'], 1)
                                  if later else None)
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('url')
    ap.add_argument('--samples', type=int, default=5)
    ap.add_argument('--timeout', type=float, default=30.0)
    ap.add_argument('--json', dest='json_path')
    args = ap.parse_args(argv)
    try:
        result = measure(args.url, args.samples, args.timeout)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f'ERROR: {type(exc).__name__}: {exc}', file=sys.stderr)
        return 1
    for r in result['samples']:
        print(f"{r['kind']:5} {r['status']} dns={r['dns_ms']} connect={r['connect_ms']} tls={r['tls_ms']} "
              f"ttfb={r['ttfb_ms']} total={r['total_ms']} (ms)")
    print(f"first_ttfb_ms={result['first_ttfb_ms']} later_ttfb_median_ms={result['later_ttfb_median_ms']} "
          f"cold_penalty_ms={result['cold_penalty_ms']}")
    if args.json_path:
        with open(args.json_path, 'w', encoding='utf-8') as fh:
            json.dump(result, fh, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
