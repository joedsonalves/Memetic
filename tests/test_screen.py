"""The screener, and the rule that it records what it refuses."""

from __future__ import annotations

import pytest

from metic import guard, screen, store
from metic.settings import FIELDS, Settings


#: The floor these tests were written against, pinned so they keep testing the
#: RULES rather than whatever the defaults are this month. Retuning a threshold
#: is the entire point of this project; a suite that fails when one moves is a
#: suite that argues against its own purpose. A test about a new gate turns
#: that gate on for itself.
PINNED = {
    "MIN_LIQUIDITY_USD": 20_000.0, "MAX_LIQUIDITY_USD": 0.0,
    "MIN_MARKET_CAP_USD": 50_000.0, "MIN_AGE_MIN": 15.0,
    "MAX_AGE_HOURS": 0.0, "MIN_SWAPS_RATE": 0.0,
    "MAX_BUY_SHARE": 0.0, "MIN_BUY_SHARE": 0.0,
    "MAX_SAME_TICKER": 0.0, "MIN_LOOKS": 0, "MAX_DEV_HOLD_RATE": 0.0,
    "MAX_TOP10_RATE": 0.0,
}


def make_settings(**overrides):
    values = {f.key: f.default for f in FIELDS}
    values.update(PINNED)
    values.update({k.upper(): v for k, v in overrides.items()})
    return Settings(values)


@pytest.fixture()
def conn():
    connection = store.connect(":memory:")
    yield connection
    connection.close()


def gmgn_row(**overrides):
    """A row shaped like the one GMGN actually returns."""
    base = {
        "address": "EqFG72Z35r8cAV8mKu3UK2L8NUTR1ZNyMr88E4BnwN8Q",
        "symbol": "ZEBRA", "name": "Zebra",
        "price": 0.000458326, "liquidity": 61501.6, "market_cap": 443851,
        "volume": 1220400, "swaps": 15822, "buys": 8838, "sells": 6984,
        "price_change_percent1m": -14.6, "price_change_percent5m": -13.5,
        "price_change_percent1h": 195.0,
        "holder_count": 2337, "top_10_holder_rate": 0.1833,
        "smart_degen_count": 75, "renowned_count": 7,
        "sniper_count": 62, "bundler_rate": 0.0973, "bot_degen_rate": 0.5956,
        "rat_trader_amount_rate": 0, "is_wash_trading": False,
        "is_honeypot": 0, "rug_ratio": 0.158,
        "renounced_mint": 1, "renounced_freeze_account": 1, "burn_ratio": 0,
        "launchpad_platform": "Pump.fun", "creator": "mAQdwbg2EUGLgTfCV",
        "initial_liquidity": 18674.1, "history_highest_market_cap": 654259,
        "open_timestamp": 1789939278,
    }
    base.update(overrides)
    return base


NOW = 1789939278 + 3600      # an hour after it opened


def test_age_is_computed_at_the_moment_of_the_look():
    # Stored as age rather than as a timestamp because age is what the floor
    # tests, and a value that must be re-derived to be queried gets queried
    # wrong.
    obs = screen.observe(gmgn_row(), NOW)
    assert obs["age_min"] == pytest.approx(60.0)


def test_nothing_from_the_payload_is_thrown_away():
    obs = screen.observe(gmgn_row(), NOW)
    assert obs["bundler_rate"] == 0.0973
    assert obs["sniper_count"] == 62
    assert obs["smart_degen_count"] == 75
    assert obs["peak_market_cap"] == 654259
    assert obs["launchpad"] == "Pump.fun"
    assert obs["raw"]


def test_a_missing_number_is_none_not_zero():
    # A token with no readable liquidity is not a token with no liquidity.
    obs = screen.observe(gmgn_row(liquidity=None), NOW)
    assert obs["liquidity"] is None
    assert not screen.judge(obs, make_settings(), screen.floor_from(make_settings()))


def test_an_unknown_honeypot_flag_stays_unknown():
    obs = screen.observe(gmgn_row(is_honeypot=None), NOW)
    assert obs["is_honeypot"] is None


# --- the floor -----------------------------------------------------------

def test_a_healthy_token_passes():
    s = make_settings()
    obs = screen.observe(gmgn_row(), NOW)
    assert screen.judge(obs, s, screen.floor_from(s))


def test_wash_trading_abandons_the_token():
    # The manufactured volume is the thing a day trader would be trying to
    # trade, so it is not a minor flag here.
    s = make_settings()
    obs = screen.observe(gmgn_row(is_wash_trading=True), NOW)
    verdict = screen.judge(obs, s, screen.floor_from(s))
    assert not verdict.ok and verdict.abandon


def test_a_high_rug_ratio_abandons():
    s = make_settings(max_rug_ratio=0.5)
    obs = screen.observe(gmgn_row(rug_ratio=0.9), NOW)
    assert screen.judge(obs, s, screen.floor_from(s)).abandon


def test_an_unknown_rug_ratio_does_not_pass():
    s = make_settings(max_rug_ratio=0.5)
    obs = screen.observe(gmgn_row(rug_ratio=None), NOW)
    assert not screen.judge(obs, s, screen.floor_from(s))


def test_a_floor_of_zero_switches_that_check_off():
    # Which is how the wide paper phase gets its sample.
    s = make_settings(min_liquidity_usd=0, min_market_cap_usd=0,
                      min_age_min=0, max_rug_ratio=0)
    obs = screen.observe(gmgn_row(liquidity=900, market_cap=1000), NOW)
    assert screen.judge(obs, s, screen.floor_from(s))


# --- recording -----------------------------------------------------------

def test_a_refused_token_is_recorded_as_fully_as_one_that_passed(conn):
    # The filters here are guesses, and a log that keeps only the winners can
    # never be used to question them.
    s = make_settings()
    obs = screen.observe(gmgn_row(liquidity=900), NOW)
    verdict = screen.judge(obs, s, screen.floor_from(s))
    screen.record(conn, obs, verdict)

    stored = store.rows(conn, "SELECT * FROM observations")
    assert len(stored) == 1
    assert stored[0]["passed"] == 0
    assert stored[0]["liquidity"] == 900
    assert stored[0]["holder_count"] == 2337     # the full row, not a stub
    assert stored[0]["verdict"]


def test_the_verdict_is_stored_on_the_observation(conn):
    # So a row can answer "what did the bot think at that moment" without
    # re-running the floor against settings that have since changed.
    s = make_settings()
    obs = screen.observe(gmgn_row(), NOW)
    screen.record(conn, obs, screen.judge(obs, s, screen.floor_from(s)))
    assert store.row(conn, "SELECT passed, verdict FROM observations")["passed"] == 1


def test_looks_and_passes_accumulate_on_the_token(conn):
    s = make_settings()
    for liquidity in (61501.6, 900, 61501.6):
        obs = screen.observe(gmgn_row(liquidity=liquidity), NOW)
        screen.record(conn, obs, screen.judge(obs, s, screen.floor_from(s)))
    token = store.row(conn, "SELECT looks, passes FROM tokens")
    assert token["looks"] == 3
    assert token["passes"] == 2


def test_an_abandoning_verdict_marks_the_token(conn):
    s = make_settings()
    obs = screen.observe(gmgn_row(is_wash_trading=True), NOW)
    screen.record(conn, obs, screen.judge(obs, s, screen.floor_from(s)))
    assert store.is_abandoned(conn, obs["token"])


# --- the codes, which is what makes the table answerable ----------------

def test_a_refusal_code_is_stable_while_its_detail_carries_the_numbers(conn):
    # The bug this encodes: embedding the dollar figure in the reason made
    # every refusal its own group, so "what did my floor cost me" returned a
    # hundred rows that differed only in a number.
    s = make_settings()
    for liquidity in (4_737, 5_710, 6_047):
        obs = screen.observe(gmgn_row(liquidity=liquidity), NOW)
        verdict = screen.judge(obs, s, screen.floor_from(s))
        screen.record(conn, obs, verdict)
        store.refuse(conn, verdict.code, detail=verdict.detail,
                     liquidity=obs["liquidity"])

    counts = screen.refusal_counts(conn)
    assert len(counts) == 1
    assert counts[0]["reason"] == "liquidity_drained"
    assert counts[0]["n"] == 3
    assert "$" in counts[0]["example"]        # the numbers are still there


def test_the_code_is_stored_on_the_observation_too(conn):
    s = make_settings()
    obs = screen.observe(gmgn_row(liquidity=900), NOW)
    screen.record(conn, obs, screen.judge(obs, s, screen.floor_from(s)))
    stored = store.row(conn, "SELECT verdict, verdict_code FROM observations")
    assert stored["verdict_code"] == "liquidity_drained"
    assert "$900" in stored["verdict"]


def test_every_refusal_path_carries_a_code():
    s = make_settings(max_top10_rate=0.5, max_age_hours=1)
    floor = screen.floor_from(s)
    cases = [
        (gmgn_row(liquidity=None), "liquidity_unknown"),
        (gmgn_row(liquidity=900), "liquidity_drained"),
        (gmgn_row(liquidity=15_000), "liquidity_thin"),
        (gmgn_row(market_cap=1_000), "market_cap_small"),
        (gmgn_row(open_timestamp=NOW - 60), "too_young"),
        (gmgn_row(is_honeypot=1), "honeypot"),
        (gmgn_row(is_wash_trading=True), "wash_trading"),
        (gmgn_row(rug_ratio=0.9), "rug_ratio"),
        (gmgn_row(top_10_holder_rate=0.9), "concentrated"),
        (gmgn_row(open_timestamp=NOW - 7200), "too_old"),
    ]
    for row, expected in cases:
        verdict = screen.judge(screen.observe(row, NOW), s, floor)
        assert verdict.code == expected, f"{expected} got {verdict.code}"


def test_a_token_can_be_abandoned_before_it_was_ever_screened(conn):
    # The bug: abandon_token updated a row the screener was assumed to have
    # created, so a token rugged by the engine before it was ever screened was
    # silently not abandoned - and could be bought again.
    store.abandon_token(conn, "NeverSeenBefore1111111111111111111111111111", "rugged")
    assert store.is_abandoned(conn, "NeverSeenBefore1111111111111111111111111111")


# --- the volume series, which a total cannot show -----------------------

def test_rates_are_measured_between_looks_not_read_off_a_total(conn):
    s = make_settings()
    first = screen.look(conn, gmgn_row(volume=100_000, swaps=1000, buys=600, sells=400), NOW)
    screen.record(conn, first, screen.judge(first, s, screen.floor_from(s)))

    later = screen.look(conn, gmgn_row(volume=106_000, swaps=1120, buys=690, sells=430),
                        NOW + 120)
    screen.record(conn, later, screen.judge(later, s, screen.floor_from(s)))

    row = store.row(conn, "SELECT * FROM observations ORDER BY id DESC LIMIT 1")
    assert row["gap_sec"] == 120
    assert row["volume_rate"] == pytest.approx(3000)     # $6k over two minutes
    assert row["swaps_rate"] == pytest.approx(60)
    assert row["buy_share"] == pytest.approx(0.75)       # 90 buys, 30 sells


def test_the_first_look_has_no_rate_to_report(conn):
    s = make_settings()
    obs = screen.observe(gmgn_row(), NOW)
    screen.record(conn, obs, screen.judge(obs, s, screen.floor_from(s)))
    assert store.row(conn, "SELECT gap_sec FROM observations")["gap_sec"] is None


def test_a_counter_going_backwards_records_nothing_rather_than_a_negative(conn):
    # The vendor resetting its window is not the token untrading itself, and a
    # negative rate would be fiction inside the series this table exists for.
    s = make_settings()
    first = screen.observe(gmgn_row(volume=500_000, swaps=9000), NOW)
    screen.record(conn, first, screen.judge(first, s, screen.floor_from(s)))
    later = screen.observe(gmgn_row(volume=1_000, swaps=20), NOW + 60)
    screen.record(conn, later, screen.judge(later, s, screen.floor_from(s)))
    row = store.row(conn, "SELECT volume_rate, swaps_rate FROM observations "
                          "ORDER BY id DESC LIMIT 1")
    assert row["volume_rate"] is None
    assert row["swaps_rate"] is None


def test_a_half_reset_counter_does_not_crash_the_share(conn):
    # One counter resetting while the other did not made buy_share divide None
    # by a float - which took the whole cycle down, twice.
    s = make_settings()
    first = screen.look(conn, gmgn_row(buys=600, sells=400), NOW)
    screen.record(conn, first, screen.judge(first, s, screen.floor_from(s)))
    # buys went backwards, sells did not
    later = screen.look(conn, gmgn_row(buys=10, sells=500), NOW + 60)
    screen.record(conn, later, screen.judge(later, s, screen.floor_from(s)))
    row = store.row(conn, "SELECT buys_rate, sells_rate, buy_share FROM observations "
                          "ORDER BY id DESC LIMIT 1")
    assert row["buys_rate"] is None
    assert row["sells_rate"] is not None
    assert row["buy_share"] is None     # meaningless, not merely smaller


# --- the gates added with the first measured strategy ---------------------

def test_a_one_sided_tape_is_refused(conn):
    """A token that only goes up is being walked up with no organic sell
    side, and every one measured gave the whole move back."""
    s = make_settings(max_buy_share=0.85)
    obs = screen.observe(gmgn_row(), store.now())
    obs["buy_share"] = 0.93
    verdict = screen.judge(obs, s, screen.floor_from(s))
    assert not verdict.ok
    assert verdict.code == "one_sided"
    assert not verdict.abandon      # it may yet start trading two ways


def test_a_one_sided_tape_is_not_a_safety_refusal():
    """So the control group still buys a share of them. Excluding them from
    the control is how an exclusion stops being testable."""
    assert not screen.is_safety("one_sided")
    assert not screen.is_safety("quiet")
    assert not screen.is_safety("liquidity_deep")


def test_no_buyers_is_refused_when_the_floor_is_on(conn):
    s = make_settings(min_buy_share=0.45)
    obs = screen.observe(gmgn_row(), store.now())
    obs["buy_share"] = 0.20
    assert screen.judge(obs, s, screen.floor_from(s)).code == "no_buyers"


def test_the_buy_share_floor_ships_off(conn):
    """Its separation does not survive the activity gate, so it is off until
    something measures otherwise."""
    from metic.settings import BY_KEY
    assert BY_KEY["MIN_BUY_SHARE"].default == 0.0
    assert BY_KEY["MAX_BUY_SHARE"].default == 0.85


def test_an_unknown_buy_share_does_not_refuse(conn):
    """Absent is not evidence. A token the screener did not describe is not a
    token proven one-sided."""
    s = make_settings(max_buy_share=0.85, min_buy_share=0.45)
    obs = screen.observe(gmgn_row(), store.now())
    obs["buy_share"] = None
    assert screen.judge(obs, s, screen.floor_from(s)).ok


def test_a_quiet_token_is_refused_before_the_chain_is_asked(conn):
    """The point of this gate is that it is free. The chain measures the same
    thing far better and costs two RPC calls a candidate."""
    s = make_settings(min_swaps_rate=50)
    obs = screen.observe(gmgn_row(), store.now())
    obs["swaps_rate"] = 7.0
    assert screen.judge(obs, s, screen.floor_from(s)).code == "quiet"


def test_an_unmeasured_swaps_rate_passes(conn):
    """The first look at a token has no previous look to measure a rate
    between. Refusing it would refuse every token exactly once, at the only
    moment it is young enough to be worth buying."""
    s = make_settings(min_swaps_rate=50)
    obs = screen.observe(gmgn_row(), store.now())
    obs["swaps_rate"] = None
    assert screen.judge(obs, s, screen.floor_from(s)).ok


def test_zero_turns_each_new_gate_off(conn):
    s = make_settings(min_swaps_rate=0, max_buy_share=0, min_buy_share=0,
                      max_liquidity_usd=0)
    obs = screen.observe(gmgn_row(), store.now())
    obs.update({"swaps_rate": 0.0, "buy_share": 1.0, "liquidity": 5_000_000})
    assert screen.judge(obs, s, screen.floor_from(s)).ok


# --- the ordering that two dead gates came from ---------------------------

def test_a_look_carries_the_rates_the_floor_reads(conn):
    """`swaps_rate` and `buy_share` are the only fields that say what a token
    is doing RIGHT NOW. They used to be attached inside record(), after the
    verdict - so the two gates that read them saw None and passed everything,
    while the database filled with the values that would have refused it."""
    s = make_settings()
    first = screen.look(conn, gmgn_row(swaps=1000, buys=600, sells=400), NOW)
    assert "swaps_rate" not in first or first.get("swaps_rate") is None
    screen.record(conn, first, screen.judge(first, s, screen.floor_from(s)))

    later = screen.look(conn, gmgn_row(swaps=1120, buys=690, sells=430), NOW + 60)
    assert later["swaps_rate"] == 120.0
    assert later["buy_share"] == 0.75


def test_the_activity_gate_actually_refuses_through_the_real_path(conn):
    """The regression. Going the way the runner goes, not by hand-building an
    observation that already has the field on it."""
    s = make_settings(min_swaps_rate=50)
    first = screen.look(conn, gmgn_row(swaps=1000), NOW)
    screen.record(conn, first, screen.judge(first, s, screen.floor_from(s)))

    # 10 more swaps in a minute: 10/min, well under the floor
    later = screen.look(conn, gmgn_row(swaps=1010), NOW + 60)
    assert screen.judge(later, s, screen.floor_from(s)).code == "quiet"


def test_the_one_sided_gate_actually_refuses_through_the_real_path(conn):
    s = make_settings(max_buy_share=0.85)
    first = screen.look(conn, gmgn_row(buys=600, sells=400), NOW)
    screen.record(conn, first, screen.judge(first, s, screen.floor_from(s)))

    # 100 buys and 2 sells since: a one-sided tape
    later = screen.look(conn, gmgn_row(buys=700, sells=402), NOW + 60)
    assert screen.judge(later, s, screen.floor_from(s)).code == "one_sided"


def test_the_verdict_stored_was_decided_on_the_rates_stored(conn):
    """The invariant behind all of it: the row a later measurement reads must
    be the row the filter actually saw. Anything else trains a filter on
    numbers the filter was never shown."""
    s = make_settings(min_swaps_rate=50)
    screen.record(conn, screen.look(conn, gmgn_row(swaps=1000), NOW),
                  guard.Verdict(True, "ok", code="ok"))
    later = screen.look(conn, gmgn_row(swaps=1010), NOW + 60)
    screen.record(conn, later, screen.judge(later, s, screen.floor_from(s)))

    row = store.row(conn, "SELECT swaps_rate, verdict_code FROM observations "
                          "ORDER BY id DESC LIMIT 1")
    assert row["swaps_rate"] == 10.0
    assert row["verdict_code"] == "quiet"


# --- one ticker, many contracts ------------------------------------------
#
# MCAT wore seventeen contracts in one afternoon, sixteen inside twenty
# minutes, each from a different creator wallet.

def test_a_cloned_ticker_is_refused(conn):
    s = make_settings(max_same_ticker=1, same_ticker_window_min=30)
    store.insert(conn, "observations",
                 {"token": "othercontract", "symbol": "ZEBRA", "seen_at": NOW - 300})
    obs = screen.look(conn, gmgn_row(), NOW)
    verdict = screen.judge(obs, s, screen.floor_from(s), conn)
    assert not verdict.ok
    assert verdict.code == "cloned_ticker"
    assert not verdict.abandon      # the ticker is cloned, this contract is not proven bad


def test_the_first_contract_of_a_ticker_passes(conn):
    """Blacklisting the NAME would refuse the original too, and the original
    is usually the one that actually ran - MCAT's first contract had $48k of
    liquidity and a $134k cap. Only the later ones are copies."""
    s = make_settings(max_same_ticker=1, same_ticker_window_min=30)
    obs = screen.look(conn, gmgn_row(), NOW)
    assert screen.judge(obs, s, screen.floor_from(s), conn).ok


def test_an_old_reuse_of_a_ticker_is_a_coincidence(conn):
    """Six hours apart is two people picking the same word. Without the
    window this eventually refuses every common ticker."""
    s = make_settings(max_same_ticker=1, same_ticker_window_min=30)
    store.insert(conn, "observations",
                 {"token": "longago", "symbol": "ZEBRA", "seen_at": NOW - 6 * 3600})
    obs = screen.look(conn, gmgn_row(), NOW)
    assert screen.judge(obs, s, screen.floor_from(s), conn).ok


def test_the_same_contract_seen_twice_is_not_a_clone(conn):
    """A token is re-observed every sweep. Counting itself would refuse every
    token on its second look."""
    s = make_settings(max_same_ticker=1, same_ticker_window_min=30)
    first = screen.look(conn, gmgn_row(), NOW - 60)
    screen.record(conn, first, screen.judge(first, s, screen.floor_from(s), conn))
    later = screen.look(conn, gmgn_row(), NOW)
    assert screen.judge(later, s, screen.floor_from(s), conn).ok


def test_no_database_means_no_refusal(conn):
    """judge() runs in tests and in the replay with nothing to ask. A check
    that cannot be made is not a refusal."""
    s = make_settings(max_same_ticker=1)
    store.insert(conn, "observations",
                 {"token": "othercontract", "symbol": "ZEBRA", "seen_at": NOW - 300})
    assert screen.judge(screen.look(conn, gmgn_row(), NOW), s,
                        screen.floor_from(s), None).ok


def test_zero_turns_the_ticker_check_off(conn):
    s = make_settings(max_same_ticker=0)
    for i in range(5):
        store.insert(conn, "observations",
                     {"token": f"clone{i}", "symbol": "ZEBRA", "seen_at": NOW - 60})
    assert screen.judge(screen.look(conn, gmgn_row(), NOW), s,
                        screen.floor_from(s), conn).ok


def test_a_cloned_ticker_is_not_a_safety_refusal():
    """So the control group keeps buying a share of them. The measurement says
    the copies are NOT less likely to run, so this exclusion above all others
    has to stay testable."""
    assert not screen.is_safety("cloned_ticker")


# --- how COSTCO got through ----------------------------------------------
#
# COSTCO and SpaceX were entered two and three minutes after launch. At that
# moment GMGN reported rug_ratio 0 and is_honeypot 0 for both, and
# dev_team_hold_rate 0.9136 and 0.9280 - the only field in the payload that
# described what they were. rug_ratio read 100% later, which is too late.

def costco(**over):
    """The payload as it actually arrived, the first time we saw it."""
    row = gmgn_row(symbol="COSTCO", liquidity=45_976.8, market_cap=300_102,
                   rug_ratio=0.0, is_honeypot=0, top_10_holder_rate=0.9139,
                   dev_team_hold_rate=0.913584485)
    row.update(over)
    return row


def test_the_launch_team_holding_everything_is_refused(conn):
    s = make_settings(max_dev_hold_rate=0.85)
    verdict = screen.judge(screen.look(conn, costco(), NOW), s,
                           screen.floor_from(s), conn)
    assert not verdict.ok
    assert verdict.code == "dev_holds_it_all"
    assert verdict.abandon      # one wallet holding the float does not improve


def test_that_field_is_read_even_when_rug_ratio_says_zero(conn):
    """The whole point. rug_ratio is reported after the rug."""
    obs = screen.look(conn, costco(), NOW)
    assert obs["rug_ratio"] == 0.0
    assert obs["is_honeypot"] == 0
    assert obs["dev_hold_rate"] == pytest.approx(0.913584485)


def test_extreme_concentration_is_refused(conn):
    s = make_settings(max_dev_hold_rate=0.0, max_top10_rate=0.85)
    assert screen.judge(screen.look(conn, costco(), NOW), s,
                        screen.floor_from(s), conn).code == "concentrated"


def test_ordinary_concentration_still_passes(conn):
    """Between 0 and 0.5 the measurement is flat. This is a line drawn at the
    extreme, not a tight one."""
    s = make_settings(max_top10_rate=0.85)
    assert screen.judge(screen.look(conn, gmgn_row(top_10_holder_rate=0.31),
                                    NOW), s, screen.floor_from(s), conn).ok


def test_a_token_is_not_bought_on_its_first_look(conn):
    """No previous observation means no rate to measure between, so
    swaps_rate and buy_share are unknown and every gate reading them passes
    by default - at exactly the moment a token is most dangerous."""
    s = make_settings(min_looks=2)
    first = screen.look(conn, gmgn_row(), NOW)
    assert first.get("swaps_rate") is None      # absent: no rate to measure
    verdict = screen.judge(first, s, screen.floor_from(s), conn)
    assert not verdict.ok
    assert verdict.code == "too_new_to_judge"
    assert not verdict.abandon      # it is new, not bad


def test_the_second_look_is_allowed(conn):
    s = make_settings(min_looks=2)
    first = screen.look(conn, gmgn_row(), NOW - 60)
    screen.record(conn, first, screen.judge(first, s, screen.floor_from(s), conn))
    later = screen.look(conn, gmgn_row(), NOW)
    assert later["swaps_rate"] is not None
    assert screen.judge(later, s, screen.floor_from(s), conn).ok


def test_waiting_is_not_a_safety_refusal():
    """A token we have only seen once is unjudged, not unsafe - so the
    control group still buys a share of them and the delay stays testable."""
    assert not screen.is_safety("too_new_to_judge")
    assert screen.is_safety("dev_holds_it_all") is False


def test_zero_turns_the_wait_off(conn):
    s = make_settings(min_looks=0)
    assert screen.judge(screen.look(conn, gmgn_row(), NOW), s,
                        screen.floor_from(s), conn).ok


# --- the defaults the COSTCO investigation settled ------------------------
#
# A pull request said MAX_TOP10_RATE now shipped at 0.85. The edit did not
# apply, nothing failed, and the bot ran for hours with the gate off while the
# Portuguese tooltip described the value it was supposed to have. Nothing
# pinned it, so nothing noticed.

def test_the_defaults_that_stop_a_costco_are_what_they_claim():
    from metic.settings import BY_KEY
    expected = {
        "MAX_TOP10_RATE": 0.85,      # they read 0.91
        "MAX_DEV_HOLD_RATE": 0.85,   # they read 0.9136 and 0.9280
        "MIN_LOOKS": 2,              # both were bought on a first look
        "MAX_SAME_TICKER": 1.0,
        "MAX_BUY_SHARE": 0.85,
        "MIN_SWAPS_RATE": 50.0,
        "MAX_QUIET_MIN": 1.0,
    }
    actual = {k: BY_KEY[k].default for k in expected}
    assert actual == expected


def test_the_measured_preset_agrees_with_the_defaults():
    """A preset that quietly disagrees with the shipped default means the bot
    behaves differently depending on whether a button was ever pressed."""
    from metic import presets
    from metic.settings import BY_KEY
    for key, value in presets.PRESETS["measured"]["values"].items():
        if key in presets.DOMAIN["floor"]:
            assert BY_KEY[key].default == value, key


def test_the_chart_preset_agrees_with_the_defaults():
    from metic import presets
    from metic.settings import BY_KEY
    for key, value in presets.PRESETS["blowoff-guard"]["values"].items():
        assert BY_KEY[key].default == value, key
