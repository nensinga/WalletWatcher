"""Instant wake-ups over a Solana WebSocket.

The stream only says "this wallet just did something". The watcher then reads the wallet's signature
history, so a message lost here delays an alert until the next poll and never loses it.
"""
import json
import threading
import time


def available():
    try:
        import websockets.sync.client  # noqa: F401
        return True
    except ImportError:
        return False


class Stream(threading.Thread):
    def __init__(self, url, wallets, wake, log=print, connect=None, sleep=time.sleep):
        super().__init__(daemon=True)
        self.url, self.wallets, self.wake, self.log, self.sleep = url, list(wallets), wake, log, sleep
        self.connected = self.announced = False
        self._connect = connect

    def run(self):
        delay = 1   # free endpoints drop connections every minute or so, so one quick reconnect is not news
        while True:
            try:
                self.listen()
            except Exception as error:   # any failure means: reconnect
                was_connected, self.connected = self.connected, False
                delay = 1 if was_connected else min(delay * 2, 60)
                if not was_connected:
                    self.log(f'stream unavailable ({type(error).__name__}), next try in {delay}s; polling continues')
            self.sleep(delay)

    def listen(self):
        if self._connect is None:
            from websockets.sync.client import connect
            self._connect = connect
        with self._connect(self.url, open_timeout=20) as socket:
            pending, subscribed = {}, {}
            for number, wallet in enumerate(self.wallets, 1):
                pending[number] = wallet
                socket.send(json.dumps({'jsonrpc': '2.0', 'id': number, 'method': 'logsSubscribe',
                                        'params': [{'mentions': [wallet]}, {'commitment': 'confirmed'}]}))
            while True:
                message = json.loads(socket.recv())
                if message.get('id') in pending:
                    if 'error' in message:
                        raise RuntimeError('subscription refused')
                    wallet = pending.pop(message['id'])
                    subscribed[message['result']] = wallet
                    self.wake((wallet, None))   # catch up on whatever happened while disconnected
                    if not pending:
                        self.connected = True
                        if not self.announced:
                            self.announced = True
                            self.log(f'stream connected, {len(subscribed)} wallet(s)')
                elif message.get('method') == 'logsNotification':
                    wallet = subscribed.get(message['params']['subscription'])
                    event = message['params']['result']['value']
                    if wallet and not event.get('err'):
                        self.wake((wallet, event['signature']))
