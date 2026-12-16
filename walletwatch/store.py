"""SQLite state: where each wallet was read up to, what was already handled, and known token symbols."""
import json
import sqlite3
import time


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            create table if not exists cursors(wallet text primary key, signature text, slot integer);
            create table if not exists handled(wallet text, signature text, at real, result text,
                                               primary key(wallet, signature));
            create table if not exists symbols(mint text primary key, symbol text);
            create table if not exists holdings(wallet text primary key, slot integer, balances text);""")

    def cursor(self, wallet):
        return self.db.execute('select signature, slot from cursors where wallet=?', (wallet,)).fetchone()

    def set_cursor(self, wallet, signature, slot):
        with self.db:
            self.db.execute('insert or replace into cursors values(?,?,?)', (wallet, signature, slot))

    def is_handled(self, wallet, signature):
        return bool(self.db.execute('select 1 from handled where wallet=? and signature=?',
                                    (wallet, signature)).fetchone())

    def mark_handled(self, wallet, signature, result):
        with self.db:
            self.db.execute('insert or replace into handled values(?,?,?,?)', (wallet, signature, time.time(), result))

    def holdings(self, wallet):
        row = self.db.execute('select slot, balances from holdings where wallet=?', (wallet,)).fetchone()
        return (row[0], json.loads(row[1])) if row else None

    def set_holdings(self, wallet, slot, balances):
        with self.db:
            self.db.execute('insert or replace into holdings values(?,?,?)', (wallet, slot, json.dumps(balances)))

    def symbol(self, mint):
        row = self.db.execute('select symbol from symbols where mint=?', (mint,)).fetchone()
        return row[0] if row else None

    def set_symbol(self, mint, symbol):
        with self.db:
            self.db.execute('insert or replace into symbols values(?,?)', (mint, symbol))

    def forget_old(self, days=30):
        with self.db:
            self.db.execute('delete from handled where at<?', (time.time() - days * 86400,))
