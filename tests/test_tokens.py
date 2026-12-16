import base64
import unittest

from walletwatch.tokens import (METADATA_PROGRAM, b58decode, b58encode, is_address, lookup_symbol, metaplex_symbol,
                                program_address, safe_symbol)

from .helpers import MINT

USDC = 'EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v'


def metadata(name, symbol):
    text = lambda s: len(s).to_bytes(4, 'little') + s
    return b'\x04' + bytes(64) + text(name) + text(symbol) + bytes(50)


class TokensTest(unittest.TestCase):
    def test_base58_round_trip(self):
        for data in (b'\0\0\x01', bytes(32), bytes(range(32))):
            self.assertEqual(b58decode(b58encode(data)), data)

    def test_addresses(self):
        self.assertTrue(is_address(USDC))
        for bad in ('', 'hello', USDC[:-3], USDC + 'abc', '0x' + 'a' * 40, None):
            self.assertFalse(is_address(bad), bad)

    def test_metadata_address_matches_mainnet(self):
        seeds = [b'metadata', b58decode(METADATA_PROGRAM), b58decode(USDC)]
        self.assertEqual(program_address(seeds, METADATA_PROGRAM), '5x38Kp4hvdomTCnCrAny4UtMUt5rQBdB6px2K1Ui45Wq')

    def test_metaplex_symbol(self):
        self.assertEqual(metaplex_symbol(metadata(b'Bonk'.ljust(32, b'\0'), b'Bonk'.ljust(10, b'\0'))).rstrip('\0'), 'Bonk')
        self.assertEqual(metaplex_symbol(metadata(b'Bonk', b'Bonk')[:70]), '')

    def test_hostile_symbols_are_dropped(self):
        for bad in ('claim.xyz', 't.me/x', '@admin', 'a‮b', 'a\nb', '<b>', 'x' * 17, '  '):
            self.assertEqual(safe_symbol(bad), '', bad)
        for good in ('BONK', '$WIF', 'cat dog', '猫'):
            self.assertEqual(safe_symbol(good + '\0\0'), good)

    def test_lookup_prefers_the_coins_own_name(self):
        class Rpc:
            def account(self, address, encoding='jsonParsed'):
                if encoding == 'base64':
                    return {'data': [base64.b64encode(metadata(b'Old', b'OLD')).decode(), 'base64']}
                return {'data': {'parsed': {'info': {'extensions': self.extensions}}}}
        rpc = Rpc()
        rpc.extensions = [{'extension': 'tokenMetadata', 'state': {'symbol': 'NEW'}}]
        self.assertEqual(lookup_symbol(rpc, MINT), 'NEW')
        rpc.extensions = []
        self.assertEqual(lookup_symbol(rpc, MINT), 'OLD')


if __name__ == '__main__':
    unittest.main()
