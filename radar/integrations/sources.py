import json
from pathlib import Path

SOURCES = json.loads(
    (Path(__file__).resolve().parents[1] / "data" / "monitor_sources.json").read_text(encoding="utf8")
)
LABELS = {"price": "Цены", "api": "API / CLI", "news": "Акции и новости"}

LABELS.update(change="Переход", newprice="Цены Lightning AI", other="Другие услуги")
