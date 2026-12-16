"""Token symbols, read straight from the chain (no price or token-list service needed)."""
import base64
import hashlib
import re

METADATA_PROGRAM = 'metaqbxxUerdq28cj1RbAWkYQm3ybzjb6a8bt518x1s'
ALPHABET = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
P = 2 ** 255 - 19
D = -121665 * pow(121666, P - 2, P) % P


def b58decode(text):
    number = 0
    for char in text:
        number = number * 58 + ALPHABET.index(char)   # ValueError for characters outside base58
    return b'\0' * (len(text) - len(text.lstrip('1'))) + number.to_bytes((number.bit_length() + 7) // 8, 'big')


def b58encode(data):
    number, text = int.from_bytes(data, 'big'), ''
    while number:
        number, digit = divmod(number, 58)
        text = ALPHABET[digit] + text
    return '1' * (len(data) - len(data.lstrip(b'\0'))) + text


def is_address(text):
    try:
        return len(b58decode(text)) == 32
    except (ValueError, TypeError, AttributeError):
        return False


def on_curve(data):
    """True when 32 bytes are a valid ed25519 public key (a program address must not be one)."""
    y = int.from_bytes(data, 'little') & (2 ** 255 - 1)
    if y >= P:
        return False
    xx = (y * y - 1) * pow(D * y * y + 1, P - 2, P) % P
    return xx == 0 or pow(xx, (P - 1) // 2, P) == 1


def program_address(seeds, program):
    for bump in range(255, -1, -1):
        digest = hashlib.sha256(b''.join(seeds) + bytes([bump]) + b58decode(program) + b'ProgramDerivedAddress').digest()
        if not on_curve(digest):
            return b58encode(digest)
    raise ValueError('no program address for these seeds')


def short(address):
    return f'{address[:4]}…{address[-4:]}'


def safe_symbol(symbol):
    """Anyone can name a token anything, so drop symbols that could hide text or become a link in an alert."""
    symbol = symbol.replace('\0', '').strip()
    if not symbol or len(symbol) > 16 or not symbol.isprintable() or re.search(r'[./\\:@<>]|\s{2}', symbol):
        return ''
    return symbol


def metaplex_symbol(data):
    """Symbol from a Metaplex metadata account: key, update authority, mint, then name and symbol strings."""
    offset = 65
    for last in (False, True):
        size = int.from_bytes(data[offset:offset + 4], 'little')
        text = data[offset + 4:offset + 4 + size]
        if len(text) != size:
            return ''
        offset += 4 + size
    return text.decode('utf-8', 'replace')


def lookup_symbol(rpc, mint):
    account = rpc.account(mint)
    data = (account or {}).get('data')
    info = data.get('parsed', {}).get('info', {}) if isinstance(data, dict) else {}
    for extension in info.get('extensions') or []:   # newer Token-2022 coins carry their own name
        if extension.get('extension') == 'tokenMetadata':
            return safe_symbol(extension['state'].get('symbol', ''))
    address = program_address([b'metadata', b58decode(METADATA_PROGRAM), b58decode(mint)], METADATA_PROGRAM)
    account = rpc.account(address, 'base64')
    return safe_symbol(metaplex_symbol(base64.b64decode(account['data'][0]))) if account else ''
