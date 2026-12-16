import unittest
from decimal import Decimal

from walletwatch.activity import classify

from .helpers import COIN2, DEPOSIT, JUPITER, MINT, PUMPSWAP, SOL, USDC, WALLET, balance, tx

ONE = 10 ** 9


class ClassifyTest(unittest.TestCase):
    def test_buy_leaves_out_fee_and_account_deposit(self):
        a = classify(tx(WALLET, (5 * ONE, 4 * ONE - 5000 - DEPOSIT), [(MINT, None, 7_000_000)], others=[PUMPSWAP]), WALLET)
        self.assertEqual((a.kind, a.lost, a.gained, a.venue), ('buy', {SOL: Decimal(1)}, {MINT: Decimal(7)}, 'PumpSwap'))

    def test_sell_that_closes_the_account_leaves_out_the_returned_deposit(self):
        a = classify(tx(WALLET, (ONE, 3 * ONE - 5000 + DEPOSIT), [(MINT, 7_000_000, None)]), WALLET)
        self.assertEqual((a.kind, a.gained[SOL], a.lost[MINT]), ('sell', Decimal(2), Decimal(7)))

    def test_claiming_a_free_token_is_received(self):
        a = classify(tx(WALLET, (ONE, ONE - 5000 - DEPOSIT), [(MINT, None, 7_000_000)]), WALLET)
        self.assertEqual((a.kind, a.gained), ('received', {MINT: Decimal(7)}))

    def test_buy_paid_from_wrapped_sol(self):
        a = classify(tx(WALLET, (ONE, ONE - 5000), [(SOL, 3 * ONE, ONE), (MINT, 0, 1_000_000)]), WALLET)
        self.assertEqual((a.kind, a.lost), ('buy', {SOL: Decimal(2)}))

    def test_wrapping_sol_moves_nothing(self):
        a = classify(tx(WALLET, (5 * ONE, 3 * ONE - 5000 - DEPOSIT), [(SOL, None, 2 * ONE)]), WALLET)
        self.assertEqual(a.kind, 'none')

    def test_stablecoin_trades(self):
        a = classify(tx(WALLET, (ONE, ONE - 5000), [(USDC, 50_000_000, 0), (MINT, 0, 1_000_000)]), WALLET)
        self.assertEqual((a.kind, a.money()), ('buy', ('USDC', Decimal(50))))
        a = classify(tx(WALLET, (3 * ONE, ONE - 5000), [(USDC, 0, 300_000_000)]), WALLET)
        self.assertEqual(a.kind, 'swap')

    def test_token_for_token_is_a_swap_named_after_the_aggregator(self):
        a = classify(tx(WALLET, (ONE, ONE - 5000), [(MINT, 5, 0), (COIN2, 0, 9)], others=[PUMPSWAP, JUPITER]), WALLET)
        self.assertEqual((a.kind, a.venue), ('swap', 'Jupiter'))

    def test_transfers(self):
        self.assertEqual(classify(tx(WALLET, (3 * ONE, ONE - 5000)), WALLET).lost, {SOL: Decimal(2)})
        self.assertEqual(classify(tx(WALLET, (ONE, 3 * ONE), payer='Other'), WALLET).gained, {SOL: Decimal(2)})
        self.assertEqual(classify(tx(WALLET, (ONE, ONE), [(MINT, 1, 5)], payer='Other'), WALLET).kind, 'received')

    def test_only_a_fee_is_nothing(self):
        self.assertEqual(classify(tx(WALLET, (ONE, ONE - 5000)), WALLET).kind, 'none')

    def test_other_peoples_balances_are_ignored(self):
        t = tx(WALLET, (ONE, ONE - 5000))
        t['meta']['postTokenBalances'].append(balance(9, MINT, 999, 'Somebody'))
        self.assertEqual(classify(t, WALLET).kind, 'none')

    def test_transfer_into_a_token_account_where_the_wallet_is_not_mentioned(self):
        t = tx('Sender', (ONE, ONE - 5000))
        t['meta']['preTokenBalances'].append(balance(1, MINT, 1_000_000, WALLET))
        t['meta']['postTokenBalances'].append(balance(1, MINT, 4_000_000, WALLET))
        self.assertEqual((classify(t, WALLET).kind, classify(t, WALLET).gained), ('received', {MINT: Decimal(3)}))


if __name__ == '__main__':
    unittest.main()
