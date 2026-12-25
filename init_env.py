import secrets
from pathlib import Path

with open(".env", "x", encoding="utf8") as f:
    f.write(
        Path(".env.example")
        .read_text()
        .replace("SECRET_KEY=", "SECRET_KEY=" + secrets.token_hex(48))
        .replace("POSTGRES_PASSWORD=", "POSTGRES_PASSWORD=" + secrets.token_hex(28))
    )
