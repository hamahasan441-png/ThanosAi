"""Redis Streams transport.

Redis carries wake-up messages only. The outbox and the workflow tables in
the database are authoritative: losing Redis data loses no state, because
reconciliation republishes queued steps and nudges active executions from
the database.

One stream, one consumer group. Unacknowledged entries are reclaimed with
XAUTOCLAIM after ``min_idle_ms``; an entry delivered more than
``MAX_DELIVERIES`` times is moved to the dead-letter table and acknowledged.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

STREAM = "thanos:wf:tasks"
GROUP = "thanos-workers"
MAX_DELIVERIES = 5
MAXLEN = 100_000


class QueueUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Message:
    id: str
    kind: str
    ref: str
    deliveries: int = 1


def _errors() -> tuple[type[BaseException], ...]:
    import redis

    return (redis.exceptions.ConnectionError, redis.exceptions.TimeoutError, OSError)


class RedisStreamQueue:
    def __init__(self, client: Any, stream: str = STREAM, group: str = GROUP) -> None:
        self.client = client
        self.stream = stream
        self.group = group

    @classmethod
    def from_url(cls, url: str, **kw: Any) -> RedisStreamQueue:
        import redis

        client = redis.Redis.from_url(
            url,
            decode_responses=True,
            socket_timeout=10,
            socket_connect_timeout=3,
            health_check_interval=30,
        )
        return cls(client, **kw)

    def _call(self, fn: Any, *args: Any, **kw: Any) -> Any:
        try:
            return fn(*args, **kw)
        except _errors() as exc:
            raise QueueUnavailable(f"redis: {type(exc).__name__}") from exc

    def ensure_group(self) -> None:
        import redis

        try:
            self._call(self.client.xgroup_create, self.stream, self.group, id="0", mkstream=True)
        except redis.exceptions.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    def ping(self) -> bool:
        return bool(self._call(self.client.ping))

    def publish(self, kind: str, ref: str, outbox_id: int) -> str:
        return str(
            self._call(
                self.client.xadd,
                self.stream,
                {"kind": kind, "ref": ref, "outbox": str(outbox_id)},
                maxlen=MAXLEN,
                approximate=True,
            )
        )

    def read(self, consumer: str, count: int, block_ms: int) -> list[Message]:
        if count <= 0:
            return []
        resp = self._call(
            self.client.xreadgroup,
            self.group,
            consumer,
            {self.stream: ">"},
            count=count,
            block=block_ms or None,
        )
        out: list[Message] = []
        for _stream, entries in resp or []:
            for mid, fields in entries:
                out.append(Message(mid, fields.get("kind", ""), fields.get("ref", "")))
        return out

    def ack(self, message_id: str) -> None:
        self._call(self.client.xack, self.stream, self.group, message_id)

    def reclaim(self, consumer: str, min_idle_ms: int, count: int = 50) -> list[Message]:
        """Take over entries another consumer read but never acknowledged."""
        resp = self._call(
            self.client.xautoclaim,
            self.stream,
            self.group,
            consumer,
            min_idle_ms,
            start_id="0-0",
            count=count,
        )
        entries = resp[1] if resp else []
        out: list[Message] = []
        for mid, fields in entries:
            if fields is None:
                continue
            info = self._call(self.client.xpending_range, self.stream, self.group, mid, mid, 1)
            times = int(info[0]["times_delivered"]) if info else 1
            out.append(Message(mid, fields.get("kind", ""), fields.get("ref", ""), times))
        return out

    def info(self) -> dict[str, Any]:
        import redis

        length = self._call(self.client.xlen, self.stream)
        try:
            pending = self._call(self.client.xpending, self.stream, self.group)
            waiting = int(pending.get("pending", 0)) if isinstance(pending, dict) else 0
        except redis.exceptions.ResponseError:
            waiting = 0  # the group does not exist yet
        return {
            "stream": self.stream,
            "group": self.group,
            "length": int(length),
            "pending": waiting,
        }


def relay(engine: Any, queue: RedisStreamQueue, limit: int = 200) -> int:
    """Publish unpublished outbox rows and mark them. A row published twice
    (two relays racing) is a duplicate message, which every handler
    tolerates; a row not published stays for the next relay."""
    published: list[int] = []
    try:
        for oid, kind, ref in engine.outbox_batch(limit):
            queue.publish(kind, ref, oid)
            published.append(oid)
    finally:
        engine.mark_published(published, "redis")
    return len(published)
