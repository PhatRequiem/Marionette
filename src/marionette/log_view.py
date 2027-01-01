#!/usr/bin/env python3
"""Format a diagnostic, reasoning or Discord stream."""
if __name__ == '__main__':
    if not __package__:
        import _checkout

    from marionette.logs.view import main

    raise SystemExit(main())
