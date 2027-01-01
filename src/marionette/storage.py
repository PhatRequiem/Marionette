#!/usr/bin/env python3
"""Run storage and recorder commands."""
if __name__ == '__main__':
    if not __package__:
        import _checkout

    from marionette.persistence.storage import cli

    raise SystemExit(cli())
