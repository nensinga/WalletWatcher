import json
import unittest
from unittest import mock

from walletwatch.rpc import RpcError
from walletwatch.store import Store
from walletwatch.stream import Stream
from walletwatch.watcher import UNREADABLE_AFTER, Wallet, Watcher

from .helpers import MINT, balance, tx

ADDRESS = 'DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263'   # any valid address will do
ONE = 10 ** 9


class Chain:
    """A pretend Solana node."""

    def __init__(self):
        self.history, self.txs, self.held, self.slot, self.down = {ADDRESS: []}, {}, {}, 100, False

    def add(self, signature, transaction=None, account=ADDRESS, err=None, slot=None):
        self.slot = slot or self.slot + 1
        self.history.setdefault(account, []).insert(0, {'signature': signature, 'slot': self.slot, 'err': err})
        self.txs[signature] = transaction or tx(ADDRESS, (9 * ONE, 8 * ONE - 5000))

    def signatures(self, address, until=None, before=None, limit=1000):
        if self.down:
            raise ConnectionError('down')
        entries = self.history.get(address, [])
        names = [e['signature'] for e in entries]
        start = names.index(before) + 1 if before else 0
        end = names.index(until) if until in names else len(entries)
        return entries[start:end][:limit]

    def transaction(self, signature):
        answer = self.txs[signature]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def token_accounts(self, owner, program):
        return self.slot, dict(self.held) if program.startswith('Tokenkeg') else {}

    def account(self, *_):
        return None


class Inbox:
    def __init__(self):
        self.texts, self.broken = [], False

    def send(self, text):
        if self.broken:
            raise OSError('Telegram is down')
        self.texts.append(text)

    def ids(self):
        return [t.rsplit('/', 1)[1] for t in self.texts if 'solscan' in t]


class WatcherTest(unittest.TestCase):
    def setUp(self):
        self.chain, self.inbox, self.now = Chain(), Inbox(), 1_800_000_000
        self.chain.add('old')
        self.make()
        self.watcher.check(ADDRESS)

    def make(self, store=None, **wallet):
        self.store = store or Store(':memory:')
        self.watcher = Watcher([Wallet('whale', ADDRESS, **wallet)], self.chain, self.store, self.inbox,
                               max_catchup=5, log=lambda *_: None, clock=lambda: self.now)

    def test_first_run_does_not_alert_on_history(self):
        self.assertEqual(self.inbox.texts, [])

    def test_alerts_once_and_in_order(self):
        for name in 'abc':
            self.chain.add(name)
        self.assertEqual(self.watcher.check(ADDRESS), 3)
        self.assertEqual(self.watcher.check(ADDRESS), 0)
        self.assertEqual(self.inbox.ids(), ['a', 'b', 'c'])

    def test_catches_up_after_an_outage_and_restart(self):
        self.chain.add('a')
        self.chain.down = True
        self.watcher.check_all()
        self.chain.add('b')
        self.chain.down = False
        self.make(self.store)
        self.watcher.check_all()
        self.assertEqual(self.inbox.ids(), ['a', 'b'])

    def test_undelivered_alert_is_sent_later(self):
        self.chain.add('a')
        self.inbox.broken = True
        self.watcher.check_all()
        self.chain.add('b')
        self.inbox.broken = False
        self.watcher.check_all()
        self.assertEqual(self.inbox.ids(), ['a', 'b'])

    def test_two_transactions_in_one_slot(self):
        self.chain.add('a', slot=200)
        self.watcher.check(ADDRESS)
        self.chain.add('b', slot=200)
        self.watcher.check(ADDRESS)
        self.assertEqual(self.inbox.ids(), ['a', 'b'])

    def test_node_that_does_not_know_the_cursor(self):
        self.chain.add('a')
        self.watcher.check(ADDRESS)
        self.store.set_cursor(ADDRESS, 'unknown', self.chain.slot)
        self.chain.add('b')
        self.watcher.check(ADDRESS)
        self.assertEqual(self.inbox.ids(), ['a', 'b'])

    def test_too_many_to_catch_up_is_said_out_loud(self):
        for number in range(8):
            self.chain.add(f's{number}')
        self.watcher.check(ADDRESS)
        self.assertIn('older ones were not read', self.inbox.texts[0])
        self.assertEqual(self.inbox.ids(), ['s3', 's4', 's5', 's6', 's7'])

    def test_failed_transactions_are_skipped(self):
        self.chain.add('bad', err={'x': 1})
        self.chain.add('good')
        self.watcher.check(ADDRESS)
        self.assertEqual(self.inbox.ids(), ['good'])

    def test_unreadable_transaction_waits_then_is_reported(self):
        self.chain.add('a')
        self.chain.add('b')
        for problem in (None, RpcError('nope')):
            self.chain.txs['a'] = problem
            self.watcher.check(ADDRESS)
            self.assertEqual(self.inbox.texts, [])
        self.now += UNREADABLE_AFTER
        self.watcher.check(ADDRESS)
        self.assertIn('could not be read', self.inbox.texts[0])
        self.assertEqual(self.inbox.ids(), ['a', 'b'])

    def test_filters(self):
        buy = lambda sol: tx(ADDRESS, (9 * ONE, 9 * ONE - sol - 5000), [(MINT, 0, 1_000_000)])
        self.make(self.store, alert_on=('buy',), min_trade={'SOL': 1})
        self.chain.add('small', buy(ONE // 2))
        self.chain.add('transfer')
        self.chain.add('big', buy(ONE))
        self.watcher.check(ADDRESS)
        self.assertEqual(self.inbox.ids(), ['big'])

    def test_token_transfer_missing_from_the_wallets_own_history(self):
        self.chain.held = {'acct': '1'}
        self.watcher.check_incoming(ADDRESS)
        incoming = tx('Sender', (ONE, ONE - 5000))
        incoming['meta']['postTokenBalances'].append(balance(1, MINT, 5_000_000, ADDRESS))
        self.chain.add('in', incoming, account='acct')
        self.chain.held = {'acct': '5000001'}
        self.watcher.check_all()
        self.watcher.check_all()
        self.assertEqual(self.inbox.ids(), ['in'])
        self.assertIn('received 5 DezX', self.inbox.texts[0])

    def test_bad_settings_are_refused(self):
        with self.assertRaises(ValueError):
            Wallet('x', 'not-an-address')
        with self.assertRaises(ValueError):
            Wallet('x', ADDRESS, alert_on=('buys',))


class StreamTest(unittest.TestCase):
    def test_wakes_on_connect_and_on_activity(self):
        class Socket:
            def __init__(self):
                self.sent = []
                news = lambda number, signature, err=None: {
                    'method': 'logsNotification',
                    'params': {'subscription': number, 'result': {'value': {'signature': signature, 'err': err}}}}
                self.incoming = [{'id': 1, 'result': 77}, news(77, 'a'), news(77, 'failed', {'x': 1}), news(99, 'b')]

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def send(self, text):
                self.sent.append(json.loads(text))

            def recv(self):
                if not self.incoming:
                    raise ConnectionError
                return json.dumps(self.incoming.pop(0))
        woken, socket = [], Socket()
        stream = Stream('ws://x', [ADDRESS], woken.append, log=lambda *_: None, connect=lambda *_, **__: socket)
        with self.assertRaises(ConnectionError):
            stream.listen()
        self.assertEqual(woken, [(ADDRESS, None), (ADDRESS, 'a')])
        self.assertEqual(socket.sent[0]['params'][0], {'mentions': [ADDRESS]})


class RunTest(unittest.TestCase):
    def test_keeps_looking_for_an_announced_transaction(self):
        """The stream announces 'a' while the history does not list it yet."""
        chain, inbox = Chain(), Inbox()
        chain.add('old')
        watcher = Watcher([Wallet('whale', ADDRESS)], chain, Store(':memory:'), inbox, ws_url='ws://x',
                          incoming_seconds=0, safety_poll_seconds=999, log=lambda *_: None)
        watcher.rpc.urls = ['https://node.example/?api-key=SECRET']

        class FakeStream:
            connected = True

            def __init__(self, url, wallets, wake, log):
                self.wake = wake

            def start(self):
                self.wake((ADDRESS, 'a'))

        class Done(BaseException):
            pass

        checks = []
        real = watcher.check

        def check(address):
            checks.append(1)
            if len(checks) == 3:
                chain.add('a')
            if len(checks) == 6:
                raise Done
            return real(address)
        watcher.check = check
        # Once 'a' is found nothing is expected any more, so the sixth check comes from a new wake-up.
        inbox_send = inbox.send
        inbox.send = lambda text: (inbox_send(text), watcher_wake((ADDRESS, 'never')))
        started = []

        def make(*args):
            started.append(FakeStream(*args))
            return started[0]
        watcher_wake = lambda item: started[0].wake(item)
        with mock.patch('walletwatch.stream.Stream', make), mock.patch('walletwatch.stream.available', lambda: True), \
                mock.patch('walletwatch.watcher.RECHECK_SECONDS', 0.01):
            with self.assertRaises(Done):
                watcher.run_forever()
        self.assertEqual(inbox.ids(), ['a'])


if __name__ == '__main__':
    unittest.main()
