import base64
import unittest
from decimal import Decimal

from walletwatch.activity import classify
from walletwatch.notify import format_alert
from walletwatch.pump import PUMP, PUMP_AMM, PUMP_FEES, claim_of, fee_earners
from walletwatch.tokens import b58decode, program_address
from walletwatch.watcher import Wallet, wallets_for

from .helpers import MINT, SOL, WALLET, tx

ONE = 10 ** 9
COIN = '2BDQk7NvcqjVwGMNQJ7KWk9BiP2VH8uF8o9mDJFapump'
CREATOR = 'FtVq2huUhU33TNmEbmEQb4kwDEfZeU9tFvBgk7mwWnBx'
SECOND = '2go3axzkPJSbZfhNpX5uJzpFk6ZhR3br8vdHFukQrcYC'


def logs(program, *names, depth=1):
    lines = [f'Program {program} invoke [{depth}]']
    lines += [f'Program log: Instruction: {name}' for name in names]
    return lines + [f'Program {program} success']


def with_logs(t, lines):
    t['meta']['logMessages'] = lines
    return t


class ClaimOfTest(unittest.TestCase):
    def test_known_claims_and_newer_versions(self):
        self.assertEqual(claim_of(logs(PUMP, 'CollectCreatorFee')), ('creator fees', 'claimed'))
        self.assertEqual(claim_of(logs(PUMP, 'DistributeCreatorFeesV2')), ('creator fees', 'paid out'))
        self.assertEqual(claim_of(logs(PUMP_AMM, 'CollectCoinCreatorFee')), ('creator fees', 'claimed'))
        self.assertEqual(claim_of(logs(PUMP_FEES, 'ClaimSocialFeePdaV2')), ('creator fees', 'claimed'))
        self.assertEqual(claim_of(logs(PUMP_AMM, 'ClaimCashback')), ('cashback', 'claimed'))

    def test_a_claim_added_later_still_counts(self):
        self.assertEqual(claim_of(logs(PUMP, 'DistributeStakingRewards')), ('staking rewards', 'paid out'))

    def test_trades_and_other_programs_are_not_claims(self):
        self.assertIsNone(claim_of(logs(PUMP, 'Buy') + logs(PUMP_AMM, 'Sell')))
        self.assertIsNone(claim_of(logs('SomeOtherProgram111', 'CollectCreatorFee')))

    def test_name_belongs_to_the_program_that_logged_it(self):
        nested = [f'Program {PUMP} invoke [1]', 'Program log: Instruction: Buy',
                  'Program Lender111 invoke [2]', 'Program log: Instruction: ClaimCashback', 'Program Lender111 success',
                  f'Program {PUMP} success']
        self.assertIsNone(claim_of(nested))
        self.assertIsNone(claim_of(None))


class ClaimAlertTest(unittest.TestCase):
    def test_creator_claim_in_sol(self):
        t = with_logs(tx(WALLET, (ONE, ONE + 32_000_000 - 5000), others=[PUMP]), logs(PUMP, 'CollectCreatorFee'))
        a = classify(t, WALLET)
        self.assertEqual((a.kind, a.gained, a.claim), ('claim', {SOL: Decimal('0.032')}, ('creator fees', 'claimed')))
        self.assertIn('💰 Dev: 0.032 SOL creator fees claimed</b> on Pump.fun', format_alert('Dev', a, 'sig', str))

    def test_payout_in_the_coins_own_token(self):
        t = with_logs(tx(WALLET, (ONE, ONE), [(MINT, 0, 8_319_000_000)], payer='Cranker'),
                      logs(PUMP, 'DistributeCreatorFeesV2'))
        a = classify(t, WALLET)
        self.assertEqual((a.kind, a.gained), ('claim', {MINT: Decimal(8319)}))
        self.assertIn('8,319 BROK creator fees paid out', format_alert('Dev', a, 'sig', lambda m: 'BROK'))

    def test_github_fee_account_being_claimed_shows_as_a_claim(self):
        t = with_logs(tx(WALLET, (2 * ONE, ONE), payer='Recipient'), logs(PUMP_FEES, 'ClaimSocialFeePdaV2'))
        self.assertEqual(classify(t, WALLET).kind, 'claim')

    def test_sell_in_the_same_transaction_stays_a_sell_and_mentions_the_claim(self):
        t = with_logs(tx(WALLET, (ONE, 3 * ONE - 5000), [(MINT, 7_000_000, 0)]), logs(PUMP, 'CollectCreatorFee', 'Sell'))
        a = classify(t, WALLET)
        self.assertEqual(a.kind, 'sell')
        self.assertIn('💰 with creator fees claimed in the same transaction', format_alert('Dev', a, 'sig', str))

    def test_starting_a_payout_for_others_is_nothing(self):
        t = with_logs(tx(WALLET, (ONE, ONE - 5000)), logs(PUMP, 'DistributeCreatorFees'))
        a = classify(t, WALLET)
        self.assertEqual((a.kind, a.claim), ('none', None))

    def test_claims_can_be_switched_off(self):
        t = with_logs(tx(WALLET, (ONE, 2 * ONE)), logs(PUMP, 'CollectCreatorFee'))
        self.assertFalse(Wallet('Dev', WALLET, alert_on=('buy', 'sell')).wants(classify(t, WALLET)))
        self.assertTrue(Wallet('Dev', WALLET, min_trade={'SOL': 100}).wants(classify(t, WALLET)))


def curve(creator):
    data = bytes(8) + bytes(40) + b'\0' + b58decode(creator) + b'\0\0'
    return {'data': [base64.b64encode(data).decode(), 'base64'], 'owner': PUMP}


def sharing(holders):
    data = bytes(8) + bytes([255, 1, 1]) + b58decode(COIN) + bytes(32) + b'\1' + len(holders).to_bytes(4, 'little')
    data += b''.join(b58decode(a) + bps.to_bytes(2, 'little') for a, bps in holders)
    return {'data': [base64.b64encode(data).decode(), 'base64'], 'owner': PUMP_FEES}


class FakeRpc:
    def __init__(self, accounts):
        self.accounts = accounts

    def account(self, address, encoding='jsonParsed'):
        return self.accounts.get(address)


CURVE = program_address([b'bonding-curve', b58decode(COIN)], PUMP)
SHARING = program_address([b'sharing-config', b58decode(COIN)], PUMP_FEES)


class FeeEarnersTest(unittest.TestCase):
    def test_plain_creator(self):
        earners = fee_earners(FakeRpc({CURVE: curve(CREATOR)}), COIN)
        self.assertEqual([(e.address, e.share) for e in earners], [(CREATOR, 100.0)])

    def test_shared_fees(self):
        rpc = FakeRpc({CURVE: curve(SHARING), SHARING: sharing([(CREATOR, 7000), (SECOND, 3000)])})
        self.assertEqual([(e.address, e.share) for e in fee_earners(rpc, COIN)], [(CREATOR, 70.0), (SECOND, 30.0)])

    def test_not_a_pump_coin(self):
        with self.assertRaises(ValueError):
            fee_earners(FakeRpc({}), COIN)

    def test_config_entry_for_a_coin(self):
        rpc = FakeRpc({CURVE: curve(SHARING), SHARING: sharing([(CREATOR, 7000), (SECOND, 3000)])})
        wallets = wallets_for({'name': 'BROK', 'coin': COIN, 'alert_on': ['claim', 'sell']}, rpc)
        self.assertEqual([(w.name, w.address, w.alert_on) for w in wallets],
                         [('BROK (70%)', CREATOR, ['claim', 'sell']), ('BROK (30%)', SECOND, ['claim', 'sell'])])
        self.assertEqual([w.name for w in wallets_for({'name': 'BROK', 'coin': COIN}, FakeRpc({CURVE: curve(CREATOR)}))],
                         ['BROK'])


if __name__ == '__main__':
    unittest.main()
