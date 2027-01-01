#!/usr/bin/env python3
"""Query structured diagnostic records."""
if __name__ == '__main__':
    if not __package__:
        import _checkout

    from marionette.logs.query import main

    raise SystemExit(main())
