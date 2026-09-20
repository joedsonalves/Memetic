"""The cooldown is shared, because the ban is."""

from __future__ import annotations

from metic import gmgn, store


def test_a_cooldown_noted_by_one_process_is_seen_by_another():
    store.clear_cooldown()
    store.note_cooldown(store.now() + 60, "market trending")
    assert gmgn.cooldown_remaining() >= 55
    store.clear_cooldown()


def test_a_ban_can_be_extended_but_never_shortened():
    store.clear_cooldown()
    store.note_cooldown(store.now() + 120)
    store.note_cooldown(store.now() + 10)
    assert store.shared_cooldown() > 100
    store.clear_cooldown()


def test_clearing_is_its_own_intention():
    store.clear_cooldown()
    store.note_cooldown(store.now() + 300)
    store.clear_cooldown()
    assert store.shared_cooldown() == 0
