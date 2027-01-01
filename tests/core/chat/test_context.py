"""Boundaries shared by context reporting and between-turn preparation."""
import unittest
from unittest.mock import Mock, patch

import tests.checkout
from marionette.chat import context


class ContextBudgetTests(unittest.TestCase):
    def test_allowances_round_down_and_cap_independently(self):
        for capacity, reply, incoming in ((8191, 4095, 1023), (32768, 16384, 2048),
                                          (131072, 32768, 2048)):
            with self.subTest(capacity=capacity):
                self.assertEqual(context.reply_allowance(capacity), reply)
                self.assertEqual(context.next_input_allowance(capacity), incoming)

    @patch('marionette.logs.diagnostics.log')
    def test_one_spare_token_decides_when_preparation_trims(self, log):
        history = [{'role': 'user', 'content': 'Hi'}, {'role': 'assistant', 'content': 'Hello'}]
        for tokens, remaining, retained in ((30719, 2048, history), (30720, 2047, []), (32769, 0, [])):
            with self.subTest(tokens=tokens):
                api = Mock()
                api.count.side_effect = [tokens, 20]
                self.assertEqual(context.remaining_input(65536, 32768, tokens), remaining)
                pending = context.Preparation(api, history, 65536, 32768)
                self.assertEqual(pending.result(), retained)
                self.assertEqual(api.count.call_args_list[0].args[0], history + [{'role': 'user', 'content': ''}])
                self.assertEqual(len(history), 2)
