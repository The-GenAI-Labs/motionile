import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from motionile.core.clock import Clock

CDN_HOST = "cdn.motionile.test"


@dataclass(frozen=True, slots=True)
class Delivery:
    key: str
    data: bytes
    expires_at: datetime


class SignedMedia:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.objects: dict[str, bytes] = {}
        self.issued: dict[str, Delivery] = {}
        self.ttls: list[timedelta] = []

    def put(self, key: str, data: bytes) -> None:
        self.objects[key] = data

    def issue(self, key: str, ttl: timedelta) -> str:
        self.ttls.append(ttl)
        signature = secrets.token_hex(16)
        url = f"https://{CDN_HOST}/{key}?Expires={int((self.clock.now() + ttl).timestamp())}&Signature={signature}"
        self.issued[url] = Delivery(key, self.objects.get(key, b""), self.clock.now() + ttl)
        return url

    def fetch(self, url: str) -> bytes | None:
        delivery = self.issued.get(url)
        if delivery is None or delivery.expires_at <= self.clock.now():
            return None
        return delivery.data
