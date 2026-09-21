"""The tick store - what gets written down, and what the record then means."""

from __future__ import annotations

import pytest

from metic import prices, store

TOKEN = "EqFG72Z35r8cAV8mKu3UK2L8NUTR1ZNyMr88E4BnwN8Q"


@pytest.fixture()
def conn():
    connection = store.connect(":memory:")
    yield connection
    connection.close()


def tick(at, price, block):
    return prices.Tick(token=TOKEN, price=price, at=at, block_id=block)


def test_a_block_already_written_is_not_written_twice(conn):
    # Measured over an hour on the busiest token: 1,090 of 1,580 consecutive
    # ticks carried the same blockId. We polled faster than the feed advanced
    # and recorded the answer again, three times per real observation.
    assert prices.save(conn, [tick(0, 10.0, 100)]) == 1
    assert prices.save(conn, [tick(3, 10.0, 100)]) == 0
    assert prices.save(conn, [tick(6, 10.0, 100)]) == 0
    assert prices.save(conn, [tick(9, 11.0, 101)]) == 1
    assert [r["price"] for r in prices.history(conn, TOKEN)] == [10.0, 11.0]


def test_a_feed_with_no_block_is_never_deduped(conn):
    # DexScreener has no block to compare; its cadence is ours.
    plain = prices.Tick(token=TOKEN, price=10.0, at=0, source="dexscreener")
    assert prices.save(conn, [plain]) == 1
    assert prices.save(conn, [plain]) == 1


def test_a_new_block_at_the_same_price_still_writes(conn):
    # Rare - when the block advanced, the price had moved in 489 of 490 cases -
    # but it is a real observation that the price held, not a duplicate.
    prices.save(conn, [tick(0, 10.0, 100)])
    assert prices.save(conn, [tick(3, 10.0, 101)]) == 1


def test_two_tokens_do_not_dedupe_each_other(conn):
    other = "So11111111111111111111111111111111111111112"
    prices.save(conn, [tick(0, 10.0, 100)])
    same_block = prices.Tick(token=other, price=200.0, at=0, block_id=100)
    assert prices.save(conn, [same_block]) == 1


def test_a_block_that_arrives_late_is_not_a_new_observation(conn):
    # Seen live: 449001408, then 449001403 two seconds later. Blocks only move
    # forward, so the lower one is a staler read of a moment already recorded.
    prices.save(conn, [tick(0, 10.0, 449001403)])
    prices.save(conn, [tick(3, 11.0, 449001408)])
    assert prices.save(conn, [tick(6, 10.0, 449001403)]) == 0
    assert [r["price"] for r in prices.history(conn, TOKEN)] == [10.0, 11.0]
