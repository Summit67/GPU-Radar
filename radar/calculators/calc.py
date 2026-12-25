from decimal import Decimal as D
from decimal import InvalidOperation
from math import ceil

from radar.models import CURRENCIES, AIModel


def num(data, key, default=None, lo=0, hi=10**9, integer=False):
    raw = data.get(key)
    if raw in ("", None):
        raw = default
    try:
        n = D(str(raw).replace(",", "."))
        if (
            not n.is_finite()
            or not lo <= n <= hi
            or n.as_tuple().exponent < -10
            or n.as_tuple().exponent > 10
            or (integer and n != int(n))
        ):
            raise ValueError
        return int(n) if integer else n
    except (ValueError, InvalidOperation, OverflowError):
        raise ValueError(key) from None


def pick(d, k, values):
    x = d.get(k, values[0])
    if x not in values:
        raise ValueError(k)
    return x


def rental(d):
    rate = num(d, "rate")
    count = num(d, "count", 1, 1, 1024, True)
    days = num(d, "days", 30, 1, 3650, True)
    hours = num(d, "hours", 4, 0, 24)
    unit = pick(d, "unit", ["gpu-hour", "instance-hour"])
    currency = pick(d, "currency", [v for v, _ in CURRENCIES])
    base = rate * (count if unit == "gpu-hour" else 1)
    storage = num(d, "storage", 0) * num(d, "size", 0) * num(d, "period", 0)
    network = num(d, "traffic", 0) * num(d, "network", 0)
    fixed = num(d, "fixed", 0)
    factor = (1 - num(d, "discount", 0, 0, 100) / 100) * (1 + num(d, "tax", 0, 0, 100) / 100)

    def cost(t, h):
        amount = (base * t * h + (storage + network) * t / days + fixed) * factor
        return format(amount, ".2f")

    return dict(
        currency=currency,
        gpu=format(base * days * hours, ".2f"),
        storage=format(storage, ".2f"),
        network=format(network, ".2f"),
        fixed=format(fixed, ".2f"),
        day=cost(1, hours),
        week=cost(7, hours),
        month=cost(30, 24),
        total=cost(days, hours),
        unknown=[
            k
            for k in "storage size period traffic network fixed tax discount".split()
            if d.get(k) in ("", None)
        ],
    )


ENGINES = {"vLLM": 2, "llama.cpp": 1, "Ollama": 1.5, "Transformers": 2}


def vram(d):
    model = None
    if d.get("model"):
        model = AIModel.objects.filter(status="published", slug=d["model"], task="llm").first()
        if not model or not model.params:
            raise ValueError("model")
    params = float(model.params if model else num(d, "params", None, 0.001, 100000))
    bits = int(pick(d, "bits", ["4", "8", "16", 4, 8, 16]))
    unit = pick(d, "memory", ["GB", "GiB"])
    div = 1 if unit == "GB" else 2**30 / 1e9
    engine = pick(d, "engine", list(ENGINES))
    tokens = num(d, "context", 4096, 1, 4000000, True) * num(d, "users", 1, 1, 10000, True)
    count = num(d, "count", 1, 1, 1024, True)
    off = float(num(d, "offload", 0, 0, 100)) / 100
    margin = float(num(d, "margin", 15, 0, 200)) / 100
    shard = pick(d, "shard", ["no", "yes"]) == "yes"
    parts = count if shard else 1
    weights = params * bits / 8
    overhead = weights * {4: 0.12, 8: 0.05, 16: 0.01}[bits]
    known = bool(model and model.layers and model.heads and model.dimension)
    kvbytes = int(pick(d, "kv", ["2", "1", 2, 1]))
    low, high = [2 * model.layers * model.heads * model.dimension] * 2 if known else [32768, 524288]
    a, b = [x * tokens * kvbytes / 1e9 for x in (low, high)]
    work = ENGINES[engine] * parts

    def need(k, w):
        return ((weights + overhead) * (1 - off) + k + work * w) * (1 + margin)

    def f(x):
        return round(x / div, 3)

    return dict(
        weights=f(weights),
        overhead=f(overhead),
        cache=[f(a), f(b)],
        work=[f(work), f(2 * work)],
        reserve=f(need(b, 2) * margin / (1 + margin)),
        range=[f(need(a, 1)), f(need(b, 2))],
        memory=unit,
        known=known,
        minimum=ceil(need(a, 1) / parts),
        recommended=ceil(need(b, 2) / parts),
        parts=parts,
    )


RULES = {"llm": 1, "image": 1, "video": 1, "tune": 2, "train": 16, "render": 1}


def advisor(d):
    task = pick(d, "task", list(RULES))
    if task == "llm":
        result = vram(d)
    elif task in ("train", "tune"):
        params = float(num(d, "params", None, 0.001, 100000))
        low = params * RULES[task]
        result = dict(minimum=ceil(low), recommended=ceil(low * 1.5 + 2))
    else:
        measured = float(num(d, "peak", None, 0.01, 100000))
        batch = num(d, "batch", 1, 1, 1024, True)
        scale = (
            float(num(d, "width", 1024, 1, 65536, True) * num(d, "height", 1024, 1, 65536, True))
            / 1024**2
            if task != "render"
            else 1
        )
        seconds = float(num(d, "seconds", 5, 0.01, 3600)) if task == "video" else 5
        low = measured * max(1, batch * scale * seconds / 5)
        result = dict(minimum=ceil(low), recommended=ceil(low * 1.25))
    result["headroom"] = ceil(result["recommended"] * 1.3)
    return result
