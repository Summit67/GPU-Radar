"""On-demand Vast.ai quotes. Search only, no rentals and no catalogue writes."""

import json
import os
import time
from decimal import Decimal, InvalidOperation
from http.client import HTTPException, HTTPSConnection

from django.core.cache import cache

TTL = 45
MAX_RESPONSE = 2_000_000
ALIASES = {
    "H100": ["H100 SXM", "H100 PCIE", "H100 NVL", "H100"],
    "H200": ["H200", "H200 NVL", "H200 SXM"],
    "B200": ["B200", "B200 SXM"],
    "A100": ["A100 SXM4", "A100 PCIE", "A100"],
    "A100 40GB": ["A100 SXM4", "A100 PCIE", "A100"],
    "RTX 3060 8GB": ["RTX 3060"],
    "RTX PRO 6000 Blackwell Workstation": ["RTX PRO 6000 WS"],
}


class Unavailable(Exception):
    pass


def fetch(query):
    headers = {"Content-Type": "application/json"}
    token = os.environ.get("VAST_API_KEY", "").strip()
    if token:
        headers["Authorization"] = "Bearer " + token
    conn = HTTPSConnection("console.vast.ai", timeout=6)
    try:
        conn.request("POST", "/api/v0/bundles/", json.dumps(query), headers)
        response = conn.getresponse()
        if response.status != 200:
            if response.status == 429:
                cache.set("vast:cooldown", True, 60)
            raise Unavailable
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise Unavailable
        data = json.loads(raw, parse_float=Decimal)
        if not isinstance(data, dict) or not isinstance(data.get("offers"), list):
            raise Unavailable
        return data["offers"]
    finally:
        conn.close()


def normalize(item, count, minimum, names, small_variant):
    if (
        not isinstance(item, dict)
        or item.get("rentable") is not True
        or item.get("rented") is not False
        or item.get("is_bid")
        or item.get("verification") != "verified"
    ):
        return
    try:
        rate = Decimal(str(item["dph_total"]))
        ram = int(item["gpu_ram"])
        name = item["gpu_name"]
        oid = int(item["id"])
        machine = int(item["machine_id"])
        reliability = Decimal(str(item["reliability"]))
        if not (
            oid > 0
            and machine > 0
            and 0 < rate < 1_000_000
            and Decimal("0.98") <= reliability <= 1
            and 0 < ram <= 1_000_000
        ):
            return
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name) > 80
            or (names and name not in names)
        ):
            return
        if (
            item["num_gpus"] != count
            or ram < minimum * 1000
            or (small_variant and ram > (small_variant + 1) * 1024)
        ):
            return
        location = item.get("geolocation")
        return dict(
            id=oid,
            machine=machine,
            gpu=name,
            ram=ram,
            count=count,
            rate=rate,
            location=location[:80] if isinstance(location, str) else "",
            reliability=f"{reliability * 100:.1f}",
        )
    except (ValueError, TypeError, InvalidOperation, KeyError, OverflowError):
        return


def search(gpu, minimum, count):
    names = ALIASES.get(gpu.name, [gpu.name]) if gpu else []
    small = gpu.vram if gpu and gpu.name in ("A100 40GB", "RTX 3060 8GB") else None
    if gpu:
        minimum = max(minimum, gpu.vram)
    if not 1 <= count <= 32 or minimum > 512:
        return time.time(), []
    key = f"vast:v1:{gpu.slug if gpu else 'all'}:{minimum}:{count}"
    hit = cache.get(key)
    if hit is not None:
        return hit
    if cache.get("vast:cooldown") or not cache.add(key + ":busy", 1, 10):
        raise Unavailable
    try:
        bucket = f"vast:requests:{int(time.time()) // 60}"
        cache.add(bucket, 0, 70)
        if cache.incr(bucket) > 30:
            raise Unavailable
        query = {
            "type": "ondemand",
            "verified": {"eq": True},
            "rentable": {"eq": True},
            "rented": {"eq": False},
            "reliability": {"gte": 0.98},
            "num_gpus": {"eq": count},
            "gpu_ram": {"gte": max(1, int(minimum * 1000))},
            "limit": 40,
            "order": [["dph_total", "asc"]],
        }
        if names:
            query["gpu_name"] = {"in": names}
        if small:
            query["gpu_ram"]["lte"] = (small + 1) * 1024
        items = fetch(query)
        rows = [row for item in items if (row := normalize(item, count, minimum, names, small))]
        result = (time.time(), sorted(rows, key=lambda x: x["rate"]))
        cache.set(key, result, TTL)
        return result
    except (
        OSError,
        HTTPException,
        ValueError,
        InvalidOperation,
        UnicodeError,
        RecursionError,
        Unavailable,
    ):
        cache.set(key + ":busy", 1, 8)
        raise Unavailable from None


def select(rows, period, budget):
    results = []
    machines = set()
    for row in rows:
        total = row["rate"] * period
        if row["machine"] in machines or (budget is not None and total > budget):
            continue
        machines.add(row["machine"])
        results.append(dict(row, rate=f"{row['rate']:.5f}", total=f"{total:.2f}"))
        if len(results) == 3:
            break
    return results
