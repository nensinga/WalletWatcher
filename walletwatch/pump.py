"""Pump.fun fee claims, and who earns a coin's creator fees.

A claim is recognised by the instruction name a pump.fun program logs, so newer versions of an instruction
(CollectCreatorFeeV2 and so on) are covered without updates. The amount comes from the wallet's balances,
so a payout in wrapped SOL, another token or the coin itself counts the same as one in SOL.
"""
import base64
import re
from dataclasses import dataclass

from .tokens import b58decode, b58encode, program_address

PUMP = '6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P'
PUMP_AMM = 'pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA'
PUMP_FEES = 'pfeeUxB6jkeY1Hxd7CsFCAjcbHA9rWtchMGdZ6VojVZ'

# (program, instruction without its version suffix) -> (what, how it reached the wallet)
CLAIMS = {
    (PUMP, 'CollectCreatorFee'): ('creator fees', 'claimed'),
    (PUMP_AMM, 'CollectCoinCreatorFee'): ('creator fees', 'claimed'),
    (PUMP_FEES, 'ClaimSocialFeePda'): ('creator fees', 'claimed'),   # fees earned by a GitHub or X account
    (PUMP, 'ClaimSocialFeePda'): ('creator fees', 'claimed'),
    (PUMP, 'DistributeCreatorFees'): ('creator fees', 'paid out'),   # a coin that shares its fees
    (PUMP, 'DistributeFeeToHolders'): ('holder rewards', 'paid out'),
    (PUMP, 'ClaimCashback'): ('cashback', 'claimed'),
    (PUMP_AMM, 'ClaimCashback'): ('cashback', 'claimed'),
    (PUMP, 'ClaimTokenIncentives'): ('rewards', 'claimed'),
    (PUMP_AMM, 'ClaimTokenIncentives'): ('rewards', 'claimed'),
}
PUMP_PROGRAMS = (PUMP, PUMP_AMM, PUMP_FEES)
NEW_CLAIM = re.compile(r'(Claim|Collect|Distribute)([A-Z]\w*)')   # for instructions added after this list
INVOKE = re.compile(r'Program (\w+) invoke \[\d+\]')
FINISH = re.compile(r'Program (\w+) (?:success|failed)')
INSTRUCTION = re.compile(r'Program log: Instruction: (\w+?)(?:V\d+)?$')


def claim_of(logs):
    """(what, how) for the first pump.fun claim in a transaction's logs, or None.

    The logs nest like calls, so each "Instruction:" line is matched to the program that wrote it. Another
    program logging the same name is not mistaken for pump.fun.
    """
    running = []
    for line in logs or []:
        if found := INVOKE.match(line):
            running.append(found[1])
        elif FINISH.match(line):
            if running:
                running.pop()
        elif running and running[-1] in PUMP_PROGRAMS and (found := INSTRUCTION.match(line)):
            if (running[-1], found[1]) in CLAIMS:
                return CLAIMS[running[-1], found[1]]
            if new := NEW_CLAIM.fullmatch(found[1]):
                words = re.sub(r'(?<!^)(?=[A-Z])', ' ', new[2]).lower()
                return words, 'paid out' if new[1] == 'Distribute' else 'claimed'
    return None


@dataclass
class Earner:
    address: str
    share: float   # percent of the coin's creator fees


def fee_earners(rpc, mint):
    """Who earns a pump.fun coin's creator fees: the creator, or each wallet in its fee-sharing setup."""
    account = rpc.account(program_address([b'bonding-curve', b58decode(mint)], PUMP), 'base64')
    if not account:
        raise ValueError(f'{mint} is not a pump.fun coin')
    data = base64.b64decode(account['data'][0])
    creator = b58encode(data[49:81])   # after the 8-byte tag, five reserves and the "complete" flag
    sharing = program_address([b'sharing-config', b58decode(mint)], PUMP_FEES)
    if creator != sharing:
        return [Earner(creator, 100.0)]
    data = base64.b64decode(rpc.account(sharing, 'base64')['data'][0])
    count = int.from_bytes(data[76:80], 'little')
    rows = (data[80 + 34 * i:114 + 34 * i] for i in range(count))
    return [Earner(b58encode(row[:32]), int.from_bytes(row[32:], 'little') / 100) for row in rows]
