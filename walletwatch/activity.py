"""Work out what a transaction did for one wallet, from its balances before and after.

Comparing balances works for every exchange and aggregator, including new ones, because it does not
depend on decoding each program's own instructions.
"""
from dataclasses import dataclass, field
from decimal import Decimal

from .pump import PUMP_FEES, claim_of

SOL = 'So11111111111111111111111111111111111111112'
CURRENCIES = {SOL: 'SOL',
              'EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v': 'USDC',
              'Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB': 'USDT'}
LAMPORTS = Decimal(10 ** 9)
VENUES = {   # checked in this order, so an aggregator is named before the pools it used
    'JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4': 'Jupiter',
    '6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P': 'Pump.fun',
    'pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA': 'PumpSwap',
    '675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8': 'Raydium',
    'CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C': 'Raydium',
    'CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK': 'Raydium',
    'whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc': 'Orca',
    'LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo': 'Meteora',
    PUMP_FEES: 'Pump.fun',
}
KINDS = ('buy', 'sell', 'swap', 'sent', 'received', 'claim')


@dataclass
class Activity:
    kind: str                                   # one of KINDS, or 'none' when only a fee was paid
    gained: dict = field(default_factory=dict)  # mint -> amount
    lost: dict = field(default_factory=dict)
    venue: str = ''
    claim: tuple = None                         # (what, how), e.g. ('creator fees', 'claimed')

    def money(self):
        """(currency name, amount) paid or received in a buy or sell."""
        side = self.lost if self.kind == 'buy' else self.gained if self.kind == 'sell' else {}
        return next(((CURRENCIES[m], a) for m, a in side.items() if m in CURRENCIES), None)


def classify(tx, wallet):
    meta = tx['meta']
    keys = [k['pubkey'] if isinstance(k, dict) else k for k in tx['transaction']['message']['accountKeys']]
    changes = token_changes(meta, wallet)
    sol = sol_change(meta, keys, wallet)
    if sol:
        changes[SOL] = changes.get(SOL, 0) + sol
    gained = {m: a for m, a in changes.items() if a > 0}
    lost = {m: -a for m, a in changes.items() if a < 0}
    venue = next((name for program, name in VENUES.items() if program in keys), '')
    kind, claim = kind_of(gained, lost), claim_of(meta.get('logMessages'))
    if claim and kind in ('received', 'sent'):   # "sent" when the watched address is a GitHub or X fee account
        kind = 'claim'
    return Activity(kind, gained, lost, venue, claim if kind != 'none' else None)


def kind_of(gained, lost):
    if gained and lost:
        tokens_in = any(m not in CURRENCIES for m in gained)
        tokens_out = any(m not in CURRENCIES for m in lost)
        if tokens_in and not tokens_out:
            return 'buy'
        if tokens_out and not tokens_in:
            return 'sell'
        return 'swap'
    return 'received' if gained else 'sent' if lost else 'none'


def token_changes(meta, wallet):
    changes = {}
    for side, sign in (('preTokenBalances', -1), ('postTokenBalances', 1)):
        for balance in meta.get(side) or []:
            if balance.get('owner') == wallet:
                amount = balance['uiTokenAmount']
                value = Decimal(amount['amount']).scaleb(-amount['decimals'])
                changes[balance['mint']] = changes.get(balance['mint'], 0) + sign * value
    return {m: a for m, a in changes.items() if a}


def sol_change(meta, keys, wallet):
    """SOL the wallet gained or spent, without the network fee and token-account deposits.

    Opening a token account locks about 0.002 SOL and closing it returns that deposit. Counting it would
    turn a free airdrop into a "buy" and add a little to every trade.
    """
    if wallet not in keys:
        return Decimal(0)
    before, after = meta['preBalances'], meta['postBalances']
    me = keys.index(wallet)
    change = after[me] - before[me]
    if me == 0:   # the first account pays the network fee
        change += meta['fee']
        wrapped = {}
        mine = set()
        for side in ('preTokenBalances', 'postTokenBalances'):
            for balance in meta.get(side) or []:
                if balance.get('owner') == wallet:
                    mine.add(balance['accountIndex'])
                    if balance['mint'] == SOL:
                        wrapped[side, balance['accountIndex']] = int(balance['uiTokenAmount']['amount'])
        for index in mine:
            if before[index] == 0 and after[index] > 0:
                change += after[index] - wrapped.get(('postTokenBalances', index), 0)
            elif after[index] == 0 and before[index] > 0:
                change -= before[index] - wrapped.get(('preTokenBalances', index), 0)
    return Decimal(change) / LAMPORTS
