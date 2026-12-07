"""One reusable driver connection pool per URI in the application process."""
from contextlib import contextmanager
import os
from threading import RLock

_lock = RLock()
_clients = {}


@contextmanager
def client_for(uri):
    from pymongo import MongoClient
    # The factory identity also keeps test doubles isolated from real pools.
    key = (os.getpid(), uri, id(MongoClient))
    with _lock:
        if key not in _clients:
            if len(_clients) >= 8:
                raise ValueError("Too many database connection configurations; restart the local application")
            _clients[key] = MongoClient(uri, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000,
                socketTimeoutMS=30000, tz_aware=True, retryWrites=False)
        client = _clients[key]
    yield client


def close_clients():
    with _lock:
        clients = list(_clients.values())
        _clients.clear()
    for client in clients:
        client.close()
