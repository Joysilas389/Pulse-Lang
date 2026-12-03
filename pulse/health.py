"""Docker health probe: python -m pulse.health [port]. Exit 0 when /health answers.

Tries HTTPS first, then HTTP, so it works however TLS was turned on (flags or environment)."""
import os
import ssl
import sys
import urllib.request


def main() -> int:
    port = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("PULSE_PORT", "8080")
    for scheme, ctx in (("https", ssl._create_unverified_context()), ("http", None)):
        try:
            with urllib.request.urlopen(f"{scheme}://127.0.0.1:{port}/health", timeout=3, context=ctx) as r:
                if r.status == 200:
                    return 0
        except Exception:
            continue
    return 1


if __name__ == "__main__":
    sys.exit(main())
