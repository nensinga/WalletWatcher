"""Builds transactions in the shape Solana nodes return them."""
WALLET = 'So1ana1111111111111111111111111111111111112'[:43]
POOL, MINT, COIN2 = 'Poo1', 'DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263', 'CoinTwo'
SOL = 'So11111111111111111111111111111111111111112'
USDC = 'EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v'
PUMPSWAP = 'pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA'
JUPITER = 'JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4'
DEPOSIT = 2_039_280


def balance(index, mint, amount, owner, decimals=6):
    return {'accountIndex': index, 'mint': mint, 'owner': owner,
            'uiTokenAmount': {'amount': str(amount), 'decimals': decimals}}


def tx(wallet, sol=(0, 0), tokens=(), fee=5000, others=(), payer=None, time=1_800_000_000):
    """sol: the wallet's lamports before/after. tokens: (mint, before, after) for accounts it owns;
    None means the account did not exist on that side."""
    keys = ([payer] if payer else []) + [wallet]
    before, after = ([10 ** 9] if payer else []) + [sol[0]], ([10 ** 9] if payer else []) + [sol[1]]
    pre, post = [], []
    for number, (mint, old, new) in enumerate(tokens):
        index = len(keys)
        keys.append(f'account{number}')
        for amount, lamports, rows in ((old, before, pre), (new, after, post)):
            wrapped = (amount or 0) if mint == SOL else 0
            lamports.append(0 if amount is None else DEPOSIT + wrapped)
            if amount is not None:
                rows.append(balance(index, mint, amount, wallet, 9 if mint == SOL else 6))
    return {'blockTime': time, 'slot': 1,
            'meta': {'err': None, 'fee': fee, 'preBalances': before, 'postBalances': after,
                     'preTokenBalances': pre, 'postTokenBalances': post},
            'transaction': {'message': {'accountKeys': [{'pubkey': k} for k in [*keys, *others]]}}}
