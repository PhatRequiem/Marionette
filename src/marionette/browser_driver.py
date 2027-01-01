#!/usr/bin/env python3
"""Run the isolated browser driver."""
if __name__ == '__main__':
    if not __package__:
        import _checkout

    from marionette.browser.driver import main

    raise SystemExit(main())
