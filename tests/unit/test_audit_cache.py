"""Audit ledger chain and cache helpers."""

from __future__ import annotations

from pathlib import Path

from onboarding_agent.audit import AuditLedger
from onboarding_agent.cache import MemoryCache, build_cache, cache_key


def test_ledger_chain_detects_tampering(tmp_path: Path) -> None:
    path = tmp_path / "a.jsonl"
    ledger = AuditLedger(path, mirror_to_log=False)
    ledger.record("s", "user", "one")
    ledger.record("s", "agent", "two", n=2)
    assert ledger.verify()
    assert AuditLedger(path, mirror_to_log=False).record("s", "user", "three").sequence == 3
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[1] = lines[1].replace('"two"', '"TWO"')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert not AuditLedger(path, mirror_to_log=False).verify()


def test_cache_key_is_order_independent() -> None:
    assert cache_key("p", {"a": 1, "b": 2}) == cache_key("p", {"b": 2, "a": 1})
    assert cache_key("p", {"a": 1}) != cache_key("q", {"a": 1})


def test_memory_cache_and_fallback() -> None:
    cache = MemoryCache(2, 60)
    cache.set("k", "v")
    assert cache.get("k") == "v" and cache.get("x") is None
    assert isinstance(
        build_cache("redis", max_entries=1, ttl_seconds=1, redis_url=None), MemoryCache
    )
