from untraced_2d_engine.engine import _ImageLRUCache, _asset_cache_limit


def test_image_lru_cache_evicts_oldest_entry_and_refreshes_recent_use():
    cache = _ImageLRUCache(2)
    cache["background-a"] = "a"
    cache["background-b"] = "b"
    assert cache["background-a"] == "a"  # make A most recently used
    cache["sprite-c"] = "c"
    assert "background-a" in cache
    assert "background-b" not in cache
    assert cache["sprite-c"] == "c"


def test_asset_cache_limit_is_bounded(monkeypatch):
    monkeypatch.setenv("UNTRACED_2D_ASSET_CACHE_ITEMS", "999")
    assert _asset_cache_limit() == 16
    monkeypatch.setenv("UNTRACED_2D_ASSET_CACHE_ITEMS", "0")
    assert _asset_cache_limit() == 1
    monkeypatch.setenv("UNTRACED_2D_ASSET_CACHE_ITEMS", "not-a-number")
    assert _asset_cache_limit() == 6
