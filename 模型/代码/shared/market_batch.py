"""有界并发，只重叠网络等待。任务以输入顺序返回，主线程负责校验和发布。"""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Lock, local
from time import monotonic, sleep

import requests


def fetch_ordered(session, items, fetch, workers=1, delay=0):
    """适用于公开行情 GET。单线程兼容注入的会话，并发时每个线程持有独立连接池。"""
    if not 1 <= workers <= 8 or delay < 0:
        raise ValueError('并发数须为 1–8，请求间隔不得为负')
    if workers == 1:
        for index, item in enumerate(items):
            if index and delay:
                sleep(delay)
            yield fetch(session, item)
        return
    state = local()
    lock = Lock()
    next_start = 0

    def run(item):
        nonlocal next_start
        with lock:
            if not hasattr(state, 'client'):
                state.client = resources.enter_context(requests.Session())
                state.client.trust_env = session.trust_env
                state.client.headers.update(session.headers)
            wait = next_start - monotonic()
            if wait > 0:
                sleep(wait)
            next_start = monotonic() + delay
        return fetch(state.client, item)

    with ExitStack() as resources, ThreadPoolExecutor(max_workers=workers) as pool:
        pending = deque()
        for item in items:
            pending.append(pool.submit(run, item))
            if len(pending) >= workers:
                yield pending.popleft().result()
        for task in pending:
            yield task.result()
