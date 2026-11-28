"""Steady synthetic traffic against shopfront, so metrics mean something.

About 4 reads and 2 orders per second. Errors are expected while a fault is
active; this script never stops on them.
"""

import os
import random
import time

import httpx

TARGET = os.environ.get("TARGET_URL", "http://shopfront:8000")
RPS = float(os.environ.get("RPS", "6"))

with httpx.Client(timeout=3) as c:
    while True:
        t0 = time.time()
        try:
            if random.random() < 0.3:
                c.post(f"{TARGET}/orders", json={"product_id": random.randint(1, 5), "qty": random.randint(1, 3)})
            else:
                c.get(f"{TARGET}/orders")
        except httpx.HTTPError:
            pass
        time.sleep(max(0.0, 1 / RPS - (time.time() - t0)))
