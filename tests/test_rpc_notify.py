import io
import json
import unittest
import urllib.error
from decimal import Decimal

from walletwatch.activity import Activity
from walletwatch.notify import Telegram, format_alert, number
from walletwatch.rpc import Rpc, RpcError

from .helpers import MINT, SOL


def opener(*answers):
    """Plays back answers: a dict is a JSON reply, an exception is raised."""
    answers = list(answers)

    def open_(request, data=None, timeout=None):
        open_.urls.append(request if isinstance(request, str) else request.full_url)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(answer if isinstance(answer, bytes) else json.dumps(answer).encode())
    open_.urls = []
    return open_


def http(code, headers=None, body=b'{}'):
    return urllib.error.HTTPError('http://x', code, 'x', headers or {}, io.BytesIO(body))


class RpcTest(unittest.TestCase):
    def call(self, *answers, urls=('http://a', 'http://b')):
        self.waits, self.open = [], opener(*answers)
        return Rpc(urls, sleep=self.waits.append, opener=self.open).call('getSlot', [])

    def test_moves_to_the_next_endpoint_after_a_failure(self):
        self.assertEqual(self.call(TimeoutError(), b'<html>', {'result': 5}), 5)
        self.assertEqual(self.open.urls, ['http://a', 'http://b', 'http://a'])

    def test_waits_as_long_as_the_server_asks(self):
        self.assertEqual(self.call(http(429, {'Retry-After': '9'}), {'result': 5}), 5)
        self.assertEqual(self.waits, [9])

    def test_permanent_errors_are_not_retried(self):
        with self.assertRaises(RpcError):
            self.call({'error': {'code': -32602, 'message': 'bad params'}})

    def test_gives_up_after_all_attempts(self):
        with self.assertRaises(ConnectionError):
            self.call(*[TimeoutError()] * 4)


class NotifyTest(unittest.TestCase):
    def text(self, activity, **options):
        return format_alert('A & B', activity, 'SIG', lambda m: 'BONK', **options)

    def test_buy(self):
        text = self.text(Activity('buy', {MINT: Decimal(2_500_000)}, {SOL: Decimal('0.5')}, 'PumpSwap'))
        self.assertIn('🟢 A &amp; B bought 2.5M BONK', text)
        self.assertIn('for 0.5 SOL on PumpSwap · 0.0000002 SOL each', text)
        self.assertIn(MINT, text)
        self.assertNotIn('ago', text)

    def test_late_alerts_say_so(self):
        activity = Activity('sent', {}, {SOL: Decimal(3)})
        self.assertIn('📤 A &amp; B sent 3 SOL', self.text(activity))
        self.assertIn('happened 30 min ago', self.text(activity, block_time=1000, now=2800))
        self.assertIn('happened 3 h ago', self.text(activity, block_time=1000, now=1000 + 3 * 3600))

    def test_unknown_token_shows_its_address(self):
        text = format_alert('A', Activity('received', {MINT: Decimal(1)}), 'SIG', lambda m: '')
        self.assertIn('received 1 DezX…B263', text)

    def test_numbers(self):
        for value, text in (('1234567890', '1.23B'), ('1000000', '1M'), ('12345.6', '12,346'), ('1.5', '1.5'),
                            ('100', '100'), ('0.00000123456', '0.000001235'), ('999.99', '1000'), ('0', '0')):
            self.assertEqual(number(Decimal(value)), text)

    def test_telegram_waits_when_rate_limited_and_hides_the_token(self):
        waits = []
        limited = http(429, body=b'{"parameters": {"retry_after": 7}}')
        Telegram('SECRET', '1', sleep=waits.append, opener=opener(limited, {'ok': True})).send('hi')
        self.assertEqual(waits, [7])
        with self.assertRaises(RuntimeError) as caught:
            Telegram('SECRET', '1', opener=opener(http(400, body=b'{"description": "chat not found"}'))).send('hi')
        self.assertNotIn('SECRET', str(caught.exception))
        self.assertIn('chat not found', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
