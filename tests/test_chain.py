"""Reading a wallet off the chain, with the RPC stubbed.

Every case here is a transaction shape that would have been read as a trade
and was not one - or a trade whose fraction, read carelessly, would have sold
the wrong amount.
"""

from __future__ import annotations

import pytest

from metic import chain

WALLET = "5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1"
OTHER = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
MINT = "EqFG72Z35r8cAV8mKu3UK2L8NUTR1ZNyMr88E4BnwN8Q"
MINT2 = "7GCihgDB8fe6KNjn2MYtkzZcRjQy3t9GHdC8uHYmW2hr"


def balance(owner: str, mint: str, amount: float, index: int = 1) -> dict:
    return {"accountIndex": index, "owner": owner, "mint": mint,
            "uiTokenAmount": {"uiAmount": amount}}


def tx(*, sol_before: float = 10.0, sol_after: float = 9.0,
       pre: list | None = None, post: list | None = None,
       keys: list | None = None, err: object = None,
       signature: str = "sig-1", at: int = 1_700_000_000) -> dict:
    """A transaction in the shape `getTransaction` returns it."""
    return {
        "blockTime": at,
        "transaction": {
            "signatures": [signature],
            "message": {"accountKeys": keys if keys is not None
                        else [WALLET, OTHER]},
        },
        "meta": {
            "err": err,
            "preBalances": [int(sol_before * chain.LAMPORTS), 0],
            "postBalances": [int(sol_after * chain.LAMPORTS), 0],
            "preTokenBalances": pre or [],
            "postTokenBalances": post or [],
        },
    }


# --- what is a trade -----------------------------------------------------

def test_a_buy_is_read_with_its_sol_cost():
    trade = chain.parse_trade(
        tx(sol_before=10.0, sol_after=9.0, post=[balance(WALLET, MINT, 1_000)]),
        WALLET)
    assert trade is not None
    assert trade.side == "buy"
    assert trade.mint == MINT
    assert trade.amount == pytest.approx(1_000)
    assert trade.sol_size == pytest.approx(1.0)
    # It held none before, so there is no fraction to speak of. None is not
    # zero: a wallet that added to nothing did not add 0% of anything.
    assert trade.fraction is None


def test_a_sell_fraction_is_exact_not_reconstructed():
    """The number every mimetic decision stands on."""
    trade = chain.parse_trade(
        tx(sol_before=9.0, sol_after=9.4,
           pre=[balance(WALLET, MINT, 1_000)],
           post=[balance(WALLET, MINT, 750)]),
        WALLET)
    assert trade is not None
    assert trade.side == "sell"
    assert trade.fraction == pytest.approx(0.25)
    assert trade.balance_before == pytest.approx(1_000)
    assert trade.balance_after == pytest.approx(750)


def test_selling_everything_reads_as_the_whole_holding():
    trade = chain.parse_trade(
        tx(sol_before=9.0, sol_after=11.0,
           pre=[balance(WALLET, MINT, 1_000)],
           post=[balance(WALLET, MINT, 0)]),
        WALLET)
    assert trade is not None
    assert trade.fraction == pytest.approx(1.0)


def test_a_scale_in_may_exceed_one_because_it_is_a_different_measure():
    """Tripling a holding is +200%, and capping it at 1.0 would read three
    different scale-ins as the same one. Only a SELL fraction is bounded."""
    trade = chain.parse_trade(
        tx(sol_before=10.0, sol_after=8.0,
           pre=[balance(WALLET, MINT, 500)],
           post=[balance(WALLET, MINT, 1_500)]),
        WALLET)
    assert trade is not None
    assert trade.side == "buy"
    assert trade.fraction == pytest.approx(2.0)


# --- what is not a trade -------------------------------------------------

def test_a_failed_transaction_changed_nothing():
    assert chain.parse_trade(
        tx(post=[balance(WALLET, MINT, 1_000)], err={"InstructionError": []}),
        WALLET) is None


def test_an_airdrop_is_not_a_buy():
    """Tokens arrived and no SOL moved. MemeSol's first live sweep read four
    of these as buys and would have copied somebody else's airdrop with a
    real ticket."""
    assert chain.parse_trade(
        tx(sol_before=10.0, sol_after=10.0,
           post=[balance(WALLET, MINT, 1_000)]),
        WALLET) is None


def test_a_transaction_moving_two_tokens_is_skipped():
    """Guessing which leg was the position is how a copy sells the wrong
    thing."""
    assert chain.parse_trade(
        tx(sol_before=10.0, sol_after=9.0,
           pre=[balance(WALLET, MINT, 1_000)],
           post=[balance(WALLET, MINT, 0),
                 balance(WALLET, MINT2, 500, index=2)]),
        WALLET) is None


def test_wsol_is_the_currency_not_the_position():
    """A swap's WSOL leg is how it was paid for. Counted as a token it would
    make every trade look like two, and every trade would be skipped."""
    trade = chain.parse_trade(
        tx(sol_before=10.0, sol_after=9.0,
           pre=[balance(WALLET, chain.WSOL, 1.0)],
           post=[balance(WALLET, chain.WSOL, 0.0),
                 balance(WALLET, MINT, 1_000, index=2)]),
        WALLET)
    assert trade is not None
    assert trade.mint == MINT


def test_another_wallets_balance_change_is_not_mine():
    """The transaction is full of other people's accounts - the counterparty,
    the pool, the fee account. Only rows owned by this wallet are its
    position."""
    assert chain.parse_trade(
        tx(sol_before=10.0, sol_after=9.0,
           post=[balance(OTHER, MINT, 1_000)]),
        WALLET) is None


def test_a_wallet_that_is_not_in_the_transaction_is_not_in_it():
    assert chain.parse_trade(
        tx(post=[balance(WALLET, MINT, 1_000)], keys=[OTHER]), WALLET) is None


def test_dust_below_the_threshold_is_not_a_movement():
    assert chain.parse_trade(
        tx(sol_before=10.0, sol_after=9.0,
           pre=[balance(WALLET, MINT, 1_000)],
           post=[balance(WALLET, MINT, 1_000 + chain.DUST / 10)]),
        WALLET) is None


def test_a_trade_under_the_sol_floor_is_not_worth_copying():
    assert chain.parse_trade(
        tx(sol_before=10.0, sol_after=10.0 - chain.MIN_TRADE_SOL / 2,
           post=[balance(WALLET, MINT, 1_000)]),
        WALLET) is None


def test_a_short_balance_array_does_not_raise():
    """A transaction whose account index sits past the end of preBalances has
    been seen. An IndexError inside a cycle is a dead runner."""
    broken = tx(post=[balance(WALLET, MINT, 1_000)])
    broken["meta"]["preBalances"] = []
    broken["meta"]["postBalances"] = []
    assert chain.parse_trade(broken, WALLET) is None


# --- the cursor ----------------------------------------------------------

def test_the_cursor_moves_even_when_nothing_parsed(monkeypatch):
    """A wallet whose last transactions were all transfers would otherwise be
    re-read on every cycle, forever, at one call each."""
    monkeypatch.setattr(chain, "signatures",
                        lambda *a, **k: [{"signature": "newest"},
                                         {"signature": "older"}])
    monkeypatch.setattr(chain, "transactions", lambda sigs: ([], 0))
    trades, newest, unread = chain.trades_since(WALLET, since="ancient")
    assert trades == []
    assert newest == "newest"
    assert unread == 0


def test_a_quiet_wallet_keeps_its_cursor(monkeypatch):
    monkeypatch.setattr(chain, "signatures", lambda *a, **k: [])
    trades, newest, unread = chain.trades_since(WALLET, since="known")
    assert trades == []
    assert newest == "known"
    assert unread == 0


def test_trades_come_back_oldest_first(monkeypatch):
    monkeypatch.setattr(chain, "signatures",
                        lambda *a, **k: [{"signature": "b"}, {"signature": "a"}])
    monkeypatch.setattr(chain, "transactions", lambda sigs: ([
        tx(sol_before=10, sol_after=9, post=[balance(WALLET, MINT, 10)],
           signature="b", at=200),
        tx(sol_before=10, sol_after=9, post=[balance(WALLET, MINT, 10)],
           signature="a", at=100),
    ], 0))
    trades, _, _ = chain.trades_since(WALLET)
    assert [t.at for t in trades] == [100, 200]


def test_a_failed_signature_is_never_fetched(monkeypatch):
    """The signature list already says which ones failed. Paying for the
    transaction to find that out again is a call spent on nothing."""
    asked: list[list[str]] = []
    monkeypatch.setattr(chain, "signatures", lambda *a, **k: [
        {"signature": "good"}, {"signature": "bad", "err": {"x": 1}}])
    monkeypatch.setattr(chain, "transactions",
                        lambda sigs: (asked.append(sigs) or [], 0))
    chain.trades_since(WALLET)
    assert asked == [["good"]]


# --- batching ------------------------------------------------------------

def test_transactions_are_fetched_in_batches(monkeypatch):
    """One POST per BATCH_LIMIT, not one per signature. A wallet that traded
    ten times since the last look must not cost ten round trips."""
    posts: list[int] = []

    def fake_post(url, body, timeout=30):
        posts.append(len(body))
        return [{"result": {}} for _ in body]

    monkeypatch.setattr(chain, "_post", fake_post)
    chain.transactions([f"sig{i}" for i in range(chain.WALLET_BATCH + 3)])
    assert posts == [chain.WALLET_BATCH, 3]


def test_a_per_item_429_is_unread_not_an_empty_transaction(monkeypatch):
    """The bug this return type exists for. The public node answers a
    throttled batch with HTTP 200 and the refusal INSIDE it:

        {"error": {"code": 429, "message": "Too many requests..."}, "id": 5}

    Read as an empty transaction, that made a throttled read
    indistinguishable from a transaction that was not a trade - and so a busy
    wallet indistinguishable from a quiet one."""
    monkeypatch.setattr(chain, "_post", lambda url, body, timeout=30: [
        {"result": {"blockTime": 1}},
        {"error": {"code": 429, "message": "Too many requests"}, "id": 1},
        {"error": {"code": 429, "message": "Too many requests"}, "id": 2},
    ])
    read, unread = chain.transactions(["a", "b", "c"])
    assert len(read) == 1
    assert unread == 2


def test_a_throttled_batch_stops_rather_than_asking_again(monkeypatch):
    """Every call sent during a cooldown extends it. gmgn.py learned that
    about GMGN's limiter; this is the same lesson on a different vendor."""
    posts = {"n": 0}

    def fake_post(url, body, timeout=30):
        posts["n"] += 1
        return [{"error": {"code": 429}} for _ in body]

    monkeypatch.setattr(chain, "_post", fake_post)
    read, unread = chain.transactions([f"sig{i}" for i in range(chain.WALLET_BATCH * 3)])
    assert read == []
    assert unread == chain.WALLET_BATCH * 3
    assert posts["n"] == 1


def test_a_transport_failure_is_unread_too(monkeypatch):
    calls = {"n": 0}

    def fake_post(url, body, timeout=30):
        calls["n"] += 1
        if calls["n"] == 1:
            return [{"result": {"blockTime": 1}} for _ in body]
        raise chain.MeticError("rpc: HTTP 429")

    monkeypatch.setattr(chain, "_post", fake_post)
    read, unread = chain.transactions([f"sig{i}" for i in range(chain.WALLET_BATCH + 2)])
    assert len(read) == chain.WALLET_BATCH
    assert unread == 2


def test_a_signature_the_node_has_dropped_is_read_not_unread(monkeypatch):
    """`result: null` on a transaction too old for the node's history is a
    real answer, and an empty one. Counting it as unread would stall a wallet
    behind history nobody can fetch."""
    monkeypatch.setattr(chain, "_post", lambda url, body, timeout=30: [
        {"result": None, "id": 0}, {"result": {"blockTime": 1}, "id": 1}])
    read, unread = chain.transactions(["a", "b"])
    assert len(read) == 1
    assert unread == 0


def test_nothing_to_fetch_costs_no_call(monkeypatch):
    monkeypatch.setattr(chain, "_post",
                        lambda *a, **k: pytest.fail("called the network"))
    assert chain.transactions([]) == ([], 0)


# --- addresses -----------------------------------------------------------

def test_a_valid_address_passes():
    assert chain.valid_address(WALLET)


@pytest.mark.parametrize("bad", ["", "   ", "BONK", WALLET[:20], WALLET + "xx",
                                 "0x" + "a" * 40, WALLET.replace("5", "0", 1)])
def test_a_pasted_ticker_is_not_an_address(bad):
    assert not chain.valid_address(bad)


# --- currencies are not positions ----------------------------------------

USDC = chain.USDC


def test_usdc_is_a_currency_not_a_position():
    """Swept back into SOL, a leftover USDC balance was read as selling a
    token the wallet had never been seen buying - which is the signature of a
    distributor, and got a genuine scalper refused. WSOL was excluded from
    the start for the same reason; the stablecoins were not."""
    assert chain.parse_trade(
        tx(sol_before=10.0, sol_after=10.05,
           pre=[balance(WALLET, USDC, 9.0)],
           post=[balance(WALLET, USDC, 0.0)]),
        WALLET) is None


def test_usdt_is_a_currency_too():
    assert chain.parse_trade(
        tx(sol_before=10.0, sol_after=10.05,
           pre=[balance(WALLET, chain.USDT, 9.0)],
           post=[balance(WALLET, chain.USDT, 0.0)]),
        WALLET) is None


def test_buying_a_token_with_usdc_still_reads_as_one_trade():
    """The currency leg is how it was paid for. Counted as a position it
    would make this look like a two-token swap and be skipped entirely."""
    trade = chain.parse_trade(
        tx(sol_before=10.0, sol_after=9.99,
           pre=[balance(WALLET, USDC, 200.0)],
           post=[balance(WALLET, USDC, 0.0),
                 balance(WALLET, MINT, 1_000, index=2)]),
        WALLET)
    assert trade is not None
    assert trade.mint == MINT
    assert trade.side == "buy"


def test_a_throttled_read_says_so_rather_than_looking_quiet(monkeypatch):
    """The whole reason the third value exists. A quiet wallet and a wallet
    the node refused to describe produce the same empty list."""
    monkeypatch.setattr(chain, "signatures",
                        lambda *a, **k: [{"signature": f"s{i}"} for i in range(9)])
    monkeypatch.setattr(chain, "transactions", lambda sigs: ([], len(sigs)))
    trades, newest, unread = chain.trades_since(WALLET)
    assert trades == []
    assert unread == 9


def test_the_wallet_reader_asks_for_version_1_transactions(monkeypatch):
    """Asked for version 0, every v1 transaction comes back as an error item:
    a wallet that signs v1 looked throttled forever, and its trades were lost
    when the cursor moved past them."""
    asked = []

    def fake_post(url, body, timeout=30):
        asked.extend(call["params"][1]["maxSupportedTransactionVersion"] for call in body)
        return [{"result": {"blockTime": 1}, "id": i} for i, _ in enumerate(body)]

    monkeypatch.setattr(chain, "_post", fake_post)
    chain.transactions(["a", "b", "c"])
    assert asked and min(asked) >= 1
