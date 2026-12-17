import argparse
import os
import sys

from .activity import classify
from .notify import Console, format_alert
from .pump import PUMP_FEES, fee_earners
from .rpc import Rpc
from .tokens import is_address, lookup_symbol, short
from .watcher import PUBLIC_RPC, Watcher


def show(address, limit):
    """Print what a wallet did recently. Needs no setup."""
    if not is_address(address):
        sys.exit('that is not a Solana address')
    rpc, symbols = Rpc((os.environ.get('SOLANA_RPC_URL') or PUBLIC_RPC).split(',')), {}

    def symbol(mint):
        if mint not in symbols:
            symbols[mint] = lookup_symbol(rpc, mint)
        return symbols[mint]

    for entry in reversed(rpc.signatures(address, limit=limit)):
        tx = None if entry.get('err') else rpc.transaction(entry['signature'])
        activity = classify(tx, address) if tx else None
        if activity and activity.kind != 'none':
            Console().send(format_alert(short(address), activity, entry['signature'], symbol, tx.get('blockTime')))
        else:
            print(f'(skipped {short(entry["signature"])}: {"failed" if entry.get("err") else "nothing moved"})\n')


def creator(mint):
    """Print who earns a pump.fun coin's creator fees."""
    if not is_address(mint):
        sys.exit('that is not a Solana address')
    rpc = Rpc((os.environ.get('SOLANA_RPC_URL') or PUBLIC_RPC).split(','))
    try:
        earners = fee_earners(rpc, mint)
    except ValueError as error:
        sys.exit(str(error))
    print('Creator fees go to:' if len(earners) == 1 else f'Creator fees are shared by {len(earners)} wallets:')
    for earner in earners:
        social = (rpc.account(earner.address) or {}).get('owner') == PUMP_FEES
        note = '  (a GitHub or X account, paid out when its owner claims)' if social else ''
        print(f'  {earner.address}  {earner.share:g}%{note}')
    print('\nWatch them all with {"name": "...", "coin": "' + mint + '"} in config.json')


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(prog='walletwatch', description='Alerts for what Solana wallets do.')
    commands = parser.add_subparsers(dest='command', required=True)
    for name, text in (('run', 'keep watching'), ('once', 'check every wallet once and stop')):
        commands.add_parser(name, help=text).add_argument('-c', '--config', default='config.json')
    recent = commands.add_parser('show', help="print a wallet's latest activity (no setup needed)")
    recent.add_argument('address')
    recent.add_argument('-n', '--limit', type=int, default=10)
    commands.add_parser('creator', help="print who earns a pump.fun coin's creator fees").add_argument('mint')
    args = parser.parse_args()
    if args.command == 'show':
        return show(args.address, args.limit)
    if args.command == 'creator':
        return creator(args.mint)
    watcher = Watcher.from_config(args.config)
    if args.command == 'once':
        return watcher.check_all()
    try:
        watcher.run_forever()
    except KeyboardInterrupt:
        print('stopped')


if __name__ == '__main__':
    main()
