"""Small Solana JSON-RPC client with retries and fallback endpoints."""
import json
import time
import urllib.error
import urllib.request

RATE_LIMITED = 429


class RpcError(Exception):
    """The endpoint answered, but with an error. Retrying the same request would not help."""


class Rpc:
    def __init__(self, urls, attempts=4, timeout=20, sleep=time.sleep, opener=urllib.request.urlopen):
        if not urls:
            raise ValueError('at least one RPC URL is needed')
        self.urls, self.attempts, self.timeout = list(urls), attempts, timeout
        self.sleep, self.opener = sleep, opener

    def call(self, method, params):
        """Try each endpoint in turn, waiting longer after every failed attempt."""
        body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}).encode()
        problem = None
        for attempt in range(self.attempts):
            url = self.urls[attempt % len(self.urls)]
            wait = min(2 ** attempt, 15)
            try:
                request = urllib.request.Request(url, body, {'Content-Type': 'application/json',
                                                             'User-Agent': 'solana-wallet-watch'})
                with self.opener(request, timeout=self.timeout) as response:
                    answer = json.load(response)
            except urllib.error.HTTPError as error:
                problem = f'HTTP {error.code}'
                if error.code == RATE_LIMITED:
                    wait = max(wait, retry_after(error.headers))
            except (OSError, ValueError) as error:   # no connection, timeout, or a reply that is not JSON
                problem = type(error).__name__
            else:
                if 'error' not in answer:
                    return answer.get('result')
                problem = str(answer['error'].get('message', answer['error']))[:200]
                if answer['error'].get('code') not in (RATE_LIMITED, -32005, -32603, -32004, -32014, -32016):
                    raise RpcError(f'{method}: {problem}')
            if attempt < self.attempts - 1:
                self.sleep(wait)
        raise ConnectionError(f'{method} failed after {self.attempts} attempts: {problem}')

    def signatures(self, address, until=None, before=None, limit=1000):
        options = {'limit': limit, 'commitment': 'confirmed'}
        options.update({k: v for k, v in (('until', until), ('before', before)) if v})
        return self.call('getSignaturesForAddress', [address, options]) or []

    def transaction(self, signature):
        # Version 1 transactions are live on mainnet: asking for version 0 makes the node refuse them.
        return self.call('getTransaction', [signature, {'encoding': 'jsonParsed', 'commitment': 'confirmed',
                                                        'maxSupportedTransactionVersion': 1}])

    def account(self, address, encoding='jsonParsed'):
        result = self.call('getAccountInfo', [address, {'encoding': encoding, 'commitment': 'confirmed'}])
        return (result or {}).get('value')

    def token_accounts(self, owner, program):
        """(slot, {token account address: raw amount}) for one wallet and token program."""
        result = self.call('getTokenAccountsByOwner', [owner, {'programId': program},
                                                       {'encoding': 'jsonParsed', 'commitment': 'confirmed'}])
        return result['context']['slot'], {a['pubkey']: a['account']['data']['parsed']['info']['tokenAmount']['amount']
                                           for a in result['value']}


def retry_after(headers):
    try:
        return min(float((headers or {}).get('Retry-After') or 0), 60)
    except ValueError:
        return 0
