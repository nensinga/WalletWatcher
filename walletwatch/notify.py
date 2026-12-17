"""Alert text and delivery (Telegram, or the console when no bot token is set)."""
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .activity import CURRENCIES
from .tokens import short

VERBS = {'buy': '🟢 {} bought', 'sell': '🔴 {} sold', 'swap': '🔁 {} swapped', 'sent': '📤 {} sent',
         'received': '📥 {} received', 'claim': '💰 {}'}
LATE_SECONDS = 120


def number(value):
    """12345678 -> 12.35M, 0.0000012345 -> 0.000001235"""
    value = abs(value)
    for size, letter in ((10 ** 9, 'B'), (10 ** 6, 'M')):
        if value >= size:
            return f'{value / size:.2f}'.rstrip('0').rstrip('.') + letter
    if value >= 1000:
        return f'{value:,.0f}'
    text = f'{value:.4g}' if value else '0'
    if 'e' in text.lower():
        text = f'{value:.{3 - value.adjusted()}f}'
    return text.rstrip('0').rstrip('.') if '.' in text else text


def format_alert(name, activity, signature, symbol_of, block_time=None, now=None):
    e = html.escape
    items = lambda side: ' + '.join(f'{number(a)} {e(CURRENCIES.get(m) or symbol_of(m) or short(m))}'
                                    for m, a in side.items())
    title = VERBS[activity.kind].format(e(name))
    via = f' on {activity.venue}' if activity.venue else ''
    if activity.kind == 'buy':
        lines = [f'<b>{title} {items(activity.gained)}</b>', f'for {items(activity.lost)}{via}']
    elif activity.kind == 'sell':
        lines = [f'<b>{title} {items(activity.lost)}</b>', f'for {items(activity.gained)}{via}']
    elif activity.kind == 'claim':
        what, how = activity.claim
        lines = [f'<b>💰 {e(name)}: {items(activity.gained or activity.lost)} {what} {how}</b>{via}']
    elif activity.kind == 'swap':
        lines = [f'<b>{title} {items(activity.lost)}</b>', f'for {items(activity.gained)}{via}']
    else:
        lines = [f'<b>{title} {items(activity.gained or activity.lost)}</b>' + via]
    if activity.claim and activity.kind != 'claim':
        lines.append(f'💰 with {activity.claim[0]} {activity.claim[1]} in the same transaction')
    tokens = [(m, a) for side in (activity.gained, activity.lost) for m, a in side.items() if m not in CURRENCIES]
    money = activity.money()
    if money and len(tokens) == 1:
        lines[-1] += f' · {number(money[1] / tokens[0][1])} {money[0]} each'
    age = (now or time.time()) - block_time if block_time else 0
    if age > LATE_SECONDS:
        lines.append(f'⏱ happened {age / 60:.0f} min ago' if age < 7200 else f'⏱ happened {age / 3600:.0f} h ago')
    lines += [f'<code>{m}</code>' for m, _ in tokens[:3]]
    lines.append(f'https://solscan.io/tx/{signature}')
    return '\n'.join(lines)


class Telegram:
    def __init__(self, token, chat_id, timeout=20, attempts=3, sleep=time.sleep, opener=urllib.request.urlopen):
        self.token, self.chat_id, self.timeout = token, chat_id, timeout
        self.attempts, self.sleep, self.opener = attempts, sleep, opener

    def send(self, text):
        data = urllib.parse.urlencode({'chat_id': self.chat_id, 'text': text, 'parse_mode': 'HTML',
                                       'disable_web_page_preview': 'true'}).encode()
        for attempt in range(self.attempts):
            try:
                with self.opener(f'https://api.telegram.org/bot{self.token}/sendMessage', data,
                                 timeout=self.timeout) as response:
                    json.load(response)
                return
            except urllib.error.HTTPError as error:
                answer = json.loads(error.read() or b'{}')
                if error.code != 429 or attempt == self.attempts - 1:
                    raise RuntimeError(f'Telegram refused the message: {answer.get("description", error.code)}') from None
                self.sleep(min(answer.get('parameters', {}).get('retry_after', 5), 60))


class Console:
    """Prints alerts as plain text. Used until a Telegram bot is set up."""

    def send(self, text):
        print(html.unescape(re.sub(r'</?(?:b|code)>', '', text)) + '\n', flush=True)
