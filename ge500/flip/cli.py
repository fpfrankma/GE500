"""Command surface for the flipping research tools.

    python -m ge500 flip screen                 what quotes now vs what persists
    python -m ge500 flip backtest [--hours 48]  simulate market making per item
    python -m ge500 flip basket --capital 30e6  the slots to actually work
    python -m ge500 flip validate               walk-forward: pick on A, score on B
    python -m ge500 flip swing                  daily position trading, by execution model

Everything prints measured numbers. Nothing here tells you what an item "should"
be worth, and nothing here touches the game.
"""

from __future__ import annotations

import pandas as pd

from ge500.flip import backtest as BT
from ge500.flip import portfolio as PF
from ge500.flip import screen as SC
from ge500.flip import swing as SW
from ge500.flip.fills import FillAssumptions
from ge500.flip.tax import EXEMPT_NAMES

M = 1_000_000.0


def _fmt_gp(x: float) -> str:
    a = abs(x)
    if a >= 1e9:
        return f"{x / 1e9:,.2f}B"
    if a >= 1e6:
        return f"{x / 1e6:,.1f}M"
    if a >= 1e3:
        return f"{x / 1e3:,.1f}k"
    return f"{x:,.0f}"


def cmd_screen(conn, args) -> int:
    bt = None
    if not args.no_backtest:
        bt = BT.run(conn, hours=args.hours, assumptions=FillAssumptions(
            participation=args.participation))
    df = SC.build(conn, backtest=bt, hours=args.hours)

    print("\n=== top quoted margins (before persistence screening) ===")
    trap = SC.trap_report(df, top_n=args.top)
    show = trap.assign(
        quoted=trap["quoted_gp_per_limit"].map(_fmt_gp),
        persists=(trap["margin_positive_share"] * 100).round(0).astype("Int64").astype(str) + "%",
    )[["name", "low_price", "high_price", "quoted", "persists", "verdict"]]
    print(show.to_string(index=False))
    n_trap = int((trap["verdict"] == "TRAP").sum())
    print(f"\n  {n_trap} of the top {len(trap)} quoted margins do not survive "
          f"persistence screening.")

    print("\n=== WHAT ACTUALLY TRADED: ranked by simulated gold per hour ===")
    live = df[df["tradeable"]].copy()
    if "gp_per_hour" in live and live["gp_per_hour"].notna().any():
        live = live.sort_values("gp_per_hour", ascending=False)
    cols = ["name", "low_price", "high_price", "quoted_margin", "median_margin",
            "margin_positive_share", "gp_per_hour", "capital_required"]
    out = live[cols].head(args.top).copy()
    out["margin_positive_share"] = (out["margin_positive_share"] * 100).round(0)
    print(out.to_string(index=False))
    print(f"\n  {len(live):,} items pass the persistence screen out of {len(df):,} quoted.")
    return 0


def cmd_backtest(conn, args) -> int:
    a = FillAssumptions(participation=args.participation)
    print(f"assumptions: {a.describe()}")
    res = BT.run(conn, hours=args.hours, assumptions=a)
    if res.empty:
        print("no 5-minute bars in that window")
        return 1
    cols = ["name", "gp_per_hour", "total_gp", "realised_gp", "unrealised_gp",
            "round_trips", "win_rate", "capital_required", "return_on_capital"]
    print(f"\n=== TOP {args.top} ITEMS, {res.hours.iloc[0]:.0f}h ===")
    print(res[cols].head(args.top).to_string(index=False))
    print(f"\nacross all {len(res):,} items that traded: "
          f"{_fmt_gp(res.total_gp.sum())} total, "
          f"{(res.total_gp > 0).sum():,} profitable")
    print("The whole-market total is not a strategy — you can only work "
          f"{PF.MEMBER_SLOTS} items at once. Use `flip basket`.")
    return 0


def cmd_basket(conn, args) -> int:
    a = FillAssumptions(participation=args.participation)
    res = BT.run(conn, hours=args.hours, assumptions=a)
    if res.empty:
        print("no 5-minute bars in that window")
        return 1
    alloc = PF.allocate(res, capital=args.capital, slots=args.slots)
    if alloc.items.empty:
        print("nothing cleared the screen at that bankroll")
        return 1
    print(f"=== WORK THESE {len(alloc.items)} SLOTS ===")
    cols = ["name", "gp_per_hour", "capital_required", "round_trips", "win_rate",
            "avg_hold_bars", "buy_limit"]
    print(alloc.items[cols].to_string(index=False))
    print(f"\n{alloc.summary()}")
    print(f"idle capital: {_fmt_gp(alloc.capital_idle)}")

    print("\n=== DOES MORE GOLD HELP? ===")
    curve = PF.capital_curve(res, slots=args.slots)
    curve["capital"] = curve["capital"].map(_fmt_gp)
    curve["gp_per_hour"] = curve["gp_per_hour"].map(_fmt_gp)
    curve["gp_per_day"] = curve["gp_per_day"].map(_fmt_gp)
    print(curve[["capital", "items", "gp_per_hour", "gp_per_day"]].to_string(index=False))
    print("\nWhen that column stops rising, more gold buys you nothing: the "
          "binding constraints are offer slots and four-hour buy limits.")
    return 0


def cmd_validate(conn, args) -> int:
    """Pick items on the first half of the window, score them on the second.

    In-sample rankings are the standard way a flipping backtest lies to you.
    This is the only number worth quoting.
    """
    bars = BT.load_bars(conn, hours=args.hours)
    if bars.empty:
        print("no 5-minute bars in that window")
        return 1
    bars["interval_start"] = pd.to_datetime(bars["interval_start"], utc=True)
    lo, hi = bars["interval_start"].min(), bars["interval_start"].max()
    split = lo + (hi - lo) / 2

    def slice_run(sub, a):
        rows = []
        for iid, g in sub.groupby("item_id", sort=False):
            nm = str(g["name"].iloc[0])
            r = BT.backtest_item(g, int(iid), nm, float(g["buy_limit"].iloc[0]), a,
                                 exempt=nm in EXEMPT_NAMES)
            if r.round_trips or r.units_bought:
                rows.append(r.as_row())
        return pd.DataFrame(rows)

    print(f"window {lo:%Y-%m-%d %H:%M} .. {hi:%Y-%m-%d %H:%M} UTC, split {split:%m-%d %H:%M}")
    print(f"\n{'part':>6} {'in-sample':>12} {'OUT-OF-SAMPLE':>14} {'per day':>10} {'held up':>9}")
    for p in args.participations:
        a = FillAssumptions(participation=p)
        train = slice_run(bars[bars["interval_start"] < split], a)
        test = slice_run(bars[bars["interval_start"] >= split], a)
        if train.empty or test.empty:
            continue
        alloc = PF.allocate(train, capital=args.capital, slots=args.slots)
        if alloc.items.empty:
            continue
        sel = test[test["item_id"].isin(set(alloc.items["item_id"]))]
        oos = float(sel["gp_per_hour"].sum())
        print(f"{p:>6.0%} {_fmt_gp(alloc.gp_per_hour):>11}/h {_fmt_gp(oos):>13}/h "
              f"{_fmt_gp(oos * 24):>9} {int((sel.gp_per_hour > 0).sum())}/{len(alloc.items):<3}")
    print("\nIf out-of-sample collapses as participation rises, that is the market "
          "telling you it cannot absorb your size.")
    return 0


def cmd_swing(conn, args) -> int:
    df = SW.load_daily(conn)
    if df.empty:
        print("no daily bars")
        return 1
    print(f"{len(df):,} daily bars, {df.item_id.nunique():,} items, "
          f"{df.d.min():%Y-%m-%d}..{df.d.max():%Y-%m-%d}")
    print(f"\n{'signal':>10} {'execution':>10} {'final':>10} {'return':>9} "
          f"{'CAGR':>9} {'maxDD':>8} {'trips':>6} {'win':>5}")
    for sig in args.signals:
        for ex in ("cross", "mid", "patient"):
            p = SW.SwingParams(signal=sig, execution=ex,
                               min_daily_value=args.min_daily_value)
            s = SW.summarise(SW.run(df, args.capital, p))
            if not s:
                continue
            print(f"{sig:>10} {ex:>10} {_fmt_gp(s['final']):>10} {s['total_return']:>9.1%} "
                  f"{s['cagr']:>9.1%} {s['max_drawdown']:>8.1%} {s['round_trips']:>6} "
                  f"{s['win_rate']:>5.2f}")
    print("\n'mid' is the honest test of whether a signal predicts direction at all. "
          "'patient' adds the spread on top and assumes every limit order fills.")
    return 0


def add_parser(sub) -> None:
    p = sub.add_parser("flip", help="flipping research: screen, backtest, allocate")
    p.add_argument("what", choices=["screen", "backtest", "basket", "validate", "swing"])
    p.add_argument("--hours", type=int, default=48, help="5-minute history window")
    p.add_argument("--participation", type=float, default=0.10,
                   help="share of observed flow you assume you can take")
    p.add_argument("--capital", type=float, default=50 * M, help="bankroll in gp")
    p.add_argument("--slots", type=int, default=PF.MEMBER_SLOTS)
    p.add_argument("--top", type=int, default=20)
    p.add_argument("--no-backtest", action="store_true",
                   help="screen without simulating (much faster, much less honest)")
    p.add_argument("--min-daily-value", type=float, default=50 * M,
                   help="swing: liquidity floor in gp of daily traded value")
    p.add_argument("--signals", nargs="+", default=["reversion", "momentum", "spread"])
    p.add_argument("--participations", nargs="+", type=float,
                   default=[0.05, 0.10, 0.20, 0.30, 0.50],
                   help="validate: participation levels to sweep")


def dispatch(conn, args) -> int:
    return {
        "screen": cmd_screen, "backtest": cmd_backtest, "basket": cmd_basket,
        "validate": cmd_validate, "swing": cmd_swing,
    }[args.what](conn, args)
