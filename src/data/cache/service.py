from __future__ import annotations

import hashlib
import json
from typing import Any

from redis import Redis
from redis.exceptions import RedisError

from ...core.config import REDIS_URL


DEFAULT_CACHE_TTL_SECONDS = 60 * 60 * 12


def _build_cache_key(namespace: str, payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=True, default=str)
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return f"requirement-studio:{namespace}:{digest}"


def get_redis_client() -> Redis | None:
    try:
        client = Redis.from_url(REDIS_URL, decode_responses=True)
        client.ping()
        return client
    except RedisError:
        return None
    except Exception:
        return None


def cache_get(namespace: str, payload: Any) -> Any | None:
    client = get_redis_client()
    if client is None:
        return None

    try:
        raw = client.get(_build_cache_key(namespace, payload))
        return json.loads(raw) if raw else None
    except RedisError:
        return None
    except Exception:
        return None


def cache_set(
    namespace: str,
    payload: Any,
    value: Any,
    *,
    ttl_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
) -> None:
    client = get_redis_client()
    if client is None:
        return

    try:
        client.setex(
            _build_cache_key(namespace, payload),
            ttl_seconds,
            json.dumps(value, sort_keys=True, ensure_ascii=True, default=str),
        )
    except RedisError:
        return
    except Exception:
        return

