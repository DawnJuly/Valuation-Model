"""有界并发，只重叠网络等待。任务以输入顺序返回，主线程负责校验和发布。"""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Lock, local
from math import isfinite
from time import monotonic, sleep

import requests


def fetch_ordered(session, items, fetch, workers=1, delay=0):
    """适用于公开行情 GET。单线程兼容注入的会话，并发时每个线程持有独立连接池。"""
    if type(workers) is not int or not 1 <= workers <= 8 or not isfinite(delay) or delay < 0:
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
        # 限制为两批在途任务。前一批的慢请求等待期间，空闲线程可继续，结果仍按输入顺序交付。
        try:
            for item in items:
                pending.append(pool.submit(run, item))
                if len(pending) >= 2 * workers:
                    yield pending.popleft().result()
            while pending:
                yield pending.popleft().result()
        finally:
            for task in pending:
                task.cancel()
