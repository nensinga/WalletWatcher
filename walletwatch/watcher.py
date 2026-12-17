"""Reads each wallet's new transactions in order and sends one alert for each that matters."""
import html
import json
import os
import queue
import time
import urllib.parse
from dataclasses import dataclass
from decimal import Decimal

from . import stream
from .activity import KINDS, classify
from .notify import Console, Telegram, format_alert
from .pump import fee_earners
from .rpc import Rpc, RpcError
from .store import Store
from .tokens import is_address, lookup_symbol

PUBLIC_RPC = 'https://api.mainnet-beta.solana.com'
TOKEN_PROGRAMS = ('TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA', 'TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb')
UNREADABLE_AFTER = 120   # seconds a transaction may stay unreadable before it is reported and passed
PAGE = 1000
RECHECK_SECONDS = 0.7   # the stream often announces a transaction before the history lists it
EXPECT_SECONDS = 30


@dataclass
class Wallet:
    name: str
    address: str
    alert_on: tuple = KINDS
    min_trade: dict = None   # e.g. {"SOL": 1, "USDC": 100}: smaller buys and sells are ignored

    def __post_init__(self):
        if not is_address(self.address):
            raise ValueError(f'{self.name}: not a Solana address')
        unknown = set(self.alert_on) - set(KINDS)
        if unknown:
            raise ValueError(f'{self.name}: unknown alert_on value {", ".join(sorted(unknown))}')

    def wants(self, activity):
        if activity.kind not in self.alert_on:
            return False
        money = activity.money()
        return not money or money[1] >= Decimal(str((self.min_trade or {}).get(money[0], 0)))


class Watcher:
    def __init__(self, wallets, rpc, store, notifier, ws_url=None, poll_seconds=5, safety_poll_seconds=10,
                 incoming_seconds=60, max_catchup=200, log=print, clock=time.time):
        self.wallets = {w.address: w for w in wallets}
        self.rpc, self.store, self.notifier, self.ws_url = rpc, store, notifier, ws_url
        self.poll_seconds, self.safety_poll_seconds = poll_seconds, safety_poll_seconds
        self.incoming_seconds, self.max_catchup = incoming_seconds, max_catchup
        self.log, self.clock = log, clock
        self.unreadable = {}   # signature -> when it first could not be read
        self.no_symbol = set()

    @classmethod
    def from_config(cls, path):
        with open(path, encoding='utf-8') as file:
            config = json.load(file)
        urls = os.environ.get('SOLANA_RPC_URL') or config.get('rpc_urls') or [PUBLIC_RPC]
        urls = urls.split(',') if isinstance(urls, str) else urls
        token = os.environ.get('TELEGRAM_BOT_TOKEN')
        notifier = Telegram(token, config['telegram_chat_id']) if token else Console()
        ws_url = os.environ.get('SOLANA_WS_URL') or config.get('ws_url') or urls[0].replace('http', 'ws', 1)
        options = {k: config[k] for k in ('poll_seconds', 'safety_poll_seconds', 'incoming_seconds', 'max_catchup')
                   if k in config}
        rpc = Rpc(urls)
        wallets = [w for entry in config['wallets'] for w in wallets_for(entry, rpc)]
        return cls(wallets, rpc, Store(config.get('database', 'wallet-watch.sqlite3')), notifier, ws_url, **options)

    def symbol(self, mint):
        known = self.store.symbol(mint)
        if known or mint in self.no_symbol:
            return known or ''
        try:
            found = lookup_symbol(self.rpc, mint)
        except Exception as error:   # a missing name must never hold back an alert
            self.log(f'no symbol for {mint}: {type(error).__name__}')
            return ''
        if found:
            self.store.set_symbol(mint, found)
        else:
            self.no_symbol.add(mint)
        return found

    def check(self, address):
        """Handle every transaction since the last check, oldest first. Returns how many were new."""
        cursor = self.store.cursor(address)
        if not cursor:   # first run: start from now, without alerting on old history
            newest = self.rpc.signatures(address, limit=1)
            self.store.set_cursor(address, *((newest[0]['signature'], newest[0]['slot']) if newest else ('', 0)))
            self.log(f'{self.wallets[address].name}: watching from now on')
            return 0
        new = self.since(address, address, *cursor)
        for entry in reversed(new):
            if not self.handle(address, entry):
                break   # not readable yet: keep the order and try again on the next check
            self.store.set_cursor(address, entry['signature'], entry['slot'])
        return len(new)

    def since(self, address, source, signature, slot):
        """Unhandled transactions of `source` (the wallet or one of its token accounts), newest first."""
        new, before = [], None
        while True:
            page = self.rpc.signatures(source, until=signature or None, before=before, limit=PAGE)
            new += [s for s in page if s['slot'] >= slot and s['signature'] != signature
                    and not self.store.is_handled(address, s['signature'])]
            if len(new) > self.max_catchup:
                self.notifier.send(f'⚠️ {html.escape(self.wallets[address].name)}: more than {self.max_catchup} new '
                                   f'transactions. Showing the latest {self.max_catchup}; older ones were not read.')
                return new[:self.max_catchup]
            # The slot check also ends the search if the cursor itself is missing from this node's history.
            if len(page) < PAGE or page[-1]['slot'] < slot:
                return new
            before = page[-1]['signature']

    def handle(self, address, entry):
        """Classify one transaction and alert. False means: could not read it yet."""
        wallet, signature = self.wallets[address], entry['signature']
        if entry.get('err'):
            self.store.mark_handled(address, signature, 'failed')
            return True
        try:
            tx = self.rpc.transaction(signature)
        except RpcError as error:
            self.log(f'{signature}: {error}')
            tx = None
        if tx is None:
            first = self.unreadable.setdefault(signature, self.clock())
            if self.clock() - first < UNREADABLE_AFTER:
                return False
            self.notifier.send(f'⚠️ {html.escape(wallet.name)}: one transaction could not be read.\n'
                               f'https://solscan.io/tx/{signature}')
            self.store.mark_handled(address, signature, 'unreadable')
            del self.unreadable[signature]
            return True
        self.unreadable.pop(signature, None)
        activity = classify(tx, address)
        if wallet.wants(activity):
            self.notifier.send(format_alert(wallet.name, activity, signature, self.symbol, tx.get('blockTime'),
                                            self.clock()))
        self.store.mark_handled(address, signature, activity.kind)   # only after the alert was delivered
        return True

    def check_incoming(self, address):
        """Find token transfers into accounts the wallet already has.

        Such a transfer names only the token account, so it never shows up in the wallet's own history.
        Comparing balances points to the accounts worth looking at.
        """
        slots, balances = [], {}
        for program in TOKEN_PROGRAMS:
            slot, accounts = self.rpc.token_accounts(address, program)
            slots.append(slot)
            balances.update(accounts)
        before = self.store.holdings(address)
        if before:
            last_slot, old = before
            raised = [a for a, amount in balances.items() if int(amount) > int(old.get(a, 0))]
            for account in raised:
                for entry in reversed(self.since(address, account, None, last_slot + 1)):
                    if not self.handle(address, entry):
                        return   # balances stay as they were, so the next check looks again
        self.store.set_holdings(address, min(slots), balances)

    def safely(self, action, address):
        try:
            return action(address)
        except Exception as error:   # one wallet or outage must not stop the others
            self.log(f'{self.wallets[address].name}: {type(error).__name__}: {error}')
            return None

    def check_all(self):
        for address in self.wallets:
            self.safely(self.check, address)
            if self.incoming_seconds:
                self.safely(self.check_incoming, address)

    def run_forever(self):
        wakes = queue.Queue()
        live = None
        if self.ws_url and stream.available():
            live = stream.Stream(self.ws_url, self.wallets, wakes.put, self.log)
            live.start()
        else:
            self.log(f'polling every {self.poll_seconds}s (install websockets for instant alerts)')
        host = urllib.parse.urlsplit(self.rpc.urls[0]).hostname   # never log the full URL: it can hold an API key
        self.log(f'watching {len(self.wallets)} wallet(s) through {host}')
        next_poll = next_incoming = 0
        expected = {}   # signature announced by the stream -> (wallet, when to stop looking for it)
        while True:
            now = time.monotonic()
            if now >= next_incoming:
                self.check_all()
                self.store.forget_old()
                next_incoming = time.monotonic() + (self.incoming_seconds or 3600)
            elif now >= next_poll:
                for address in self.wallets:
                    self.safely(self.check, address)
            if now >= next_poll:
                next_poll = time.monotonic() + (self.safety_poll_seconds if live and live.connected else self.poll_seconds)
            timeout = RECHECK_SECONDS if expected else max(0.1, min(next_poll, next_incoming) - time.monotonic())
            due = {wallet for wallet, _ in expected.values()}
            for wallet, signature in drain(wakes, timeout):
                due.add(wallet)
                if signature:
                    expected[signature] = (wallet, time.monotonic() + EXPECT_SECONDS)
            for address in due:
                self.safely(self.check, address)
            expected = {s: (w, until) for s, (w, until) in expected.items()
                        if time.monotonic() < until and not self.store.is_handled(w, s)}


def wallets_for(entry, rpc):
    """A config entry is one wallet, or a pump.fun coin: then every wallet that earns its creator fees."""
    entry = dict(entry)
    coin = entry.pop('coin', None)
    if not coin:
        return [Wallet(**entry)]
    if not is_address(coin):
        raise ValueError(f'{entry.get("name")}: not a coin address')
    earners = fee_earners(rpc, coin)
    name = entry.pop('name')
    return [Wallet(name if len(earners) == 1 else f'{name} ({e.share:g}%)', e.address, **entry) for e in earners]


def drain(wakes, timeout):
    """Everything in the queue, waiting up to `timeout` for the first item."""
    found = []
    try:
        found.append(wakes.get(timeout=timeout))
        while True:
            found.append(wakes.get_nowait())
    except queue.Empty:
        return found
