#!/usr/bin/env python3
"""Build an operator-only diagnostic snapshot."""
if __name__ == '__main__':
    if not __package__:
        import _checkout

    from marionette.logs.snapshot import main

    raise SystemExit(main())
