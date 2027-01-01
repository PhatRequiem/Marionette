#!/usr/bin/env python3
"""Route a diagnostic stream into separate logs."""
if __name__ == '__main__':
    if not __package__:
        import _checkout

    from marionette.logs.router import main

    raise SystemExit(main())
