"""Startup capacity and address checks use synthetic diagnostic lines."""
import unittest

import tests.checkout
from marionette import session


class StartupTests(unittest.TestCase):
    def test_latest_capacity_and_loopback_address(self):
        facts = {}
        lines = [
            '0.01 I llama_context: n_ctx_seq                 = 4096',
            '0.02 I llama_context: n_ctx_seq                 = 8192',
            '0.03 I srv  server_on_li: listening on http://127.0.0.1:54321',
        ]
        for line in lines:
            session.observe(line, facts)
        self.assertEqual(facts['context_tokens'], '8192')
        self.assertEqual(facts['local_server'], 'http://127.0.0.1:54321')


if __name__ == '__main__':
    unittest.main()
