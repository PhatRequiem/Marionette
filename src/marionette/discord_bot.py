#!/usr/bin/env python3
"""Start or validate the optional Discord bot."""
if __name__ == '__main__':
    if not __package__:
        import _checkout

    from marionette.interfaces.discord_bot import cli

    raise SystemExit(cli())
