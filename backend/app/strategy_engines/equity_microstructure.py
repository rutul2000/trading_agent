"""Session-aware equity microstructure diagnostics from supplied OHLCV candles.

The module is provider-agnostic and read-only. Candle timestamps are interpreted
as bar-open timestamps. Every candle supplied to the analyzer must be complete.
OHLCV-derived volume profile is explicitly an approximation, not exchange
volume-at-price data.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from math import floor, isfinite
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo


IST = ZoneInfo("Asia/Kolkata")
_REQUIRED = ("open", "high", "low", "close", "volume")


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not isfinite(result):
        raise ValueError(f"{field} must be a finite number")
    return result


def _timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        raw = float(value)
        if not isfinite(raw):
            raise ValueError("candle time must be finite")
        if abs(raw) > 1e12:
            raw /= 1000.0
        result = datetime.fromtimestamp(raw, tz=timezone.utc)
    elif isinstance(value, str):
        try:
            result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("candle time must be epoch seconds or ISO-8601") from exc
    else:
        raise ValueError("each candle requires a valid time")
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("candle timestamps must include a timezone or be epoch values")
    return result.astimezone(IST)


def _normalize_candles(
    rows: Sequence[Mapping[str, Any]], label: str
) -> list[dict[str, Any]]:
    if not rows:
        raise ValueError(f"{label} candles are required")
    result: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"{label} candle {index} must be an object")
        missing = [key for key in (*_REQUIRED, "time") if key not in row]
        if missing:
            raise ValueError(f"{label} candle {index} missing: {', '.join(missing)}")
        candle = {"time": _timestamp(row["time"])}
        for key in _REQUIRED:
            candle[key] = _number(row[key], f"{label}[{index}].{key}")
        if candle["low"] <= 0 or candle["volume"] < 0:
            raise ValueError(f"{label} candle {index} has invalid low or volume")
        if (candle["high"] < candle["low"]
                or candle["high"] < max(candle["open"], candle["close"])
                or candle["low"] > min(candle["open"], candle["close"])):
            raise ValueError(f"{label} candle {index} has inconsistent OHLC values")
        result.append(candle)
    times = [row["time"] for row in result]
    if times != sorted(times) or len(set(times)) != len(times):
        raise ValueError(f"{label} candles must be strictly chronological without duplicates")
    return result


def _parse_clock(value: str, field: str) -> time:
    try:
        parsed = time.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must use HH:MM format") from exc
    if parsed.tzinfo is not None:
        raise ValueError(f"{field} must be a local exchange time without timezone")
    return parsed


def _atr(candles: Sequence[Mapping[str, Any]], period: int = 14) -> float | None:
    if len(candles) < period + 1:
        return None
    ranges = []
    for previous, current in zip(candles[-period-1:-1], candles[-period:]):
        ranges.append(max(
            current["high"] - current["low"],
            abs(current["high"] - previous["close"]),
            abs(current["low"] - previous["close"]),
        ))
    value = sum(ranges) / len(ranges)
    return value if isfinite(value) and value > 0 else None


def _volume_profile(
    candles: Sequence[Mapping[str, Any]], bins: int, value_area_fraction: float
) -> dict[str, Any] | None:
    total_volume = sum(row["volume"] for row in candles)
    low = min(row["low"] for row in candles)
    high = max(row["high"] for row in candles)
    if total_volume <= 0 or high <= low:
        return None
    width = (high - low) / bins
    volumes = [0.0] * bins
    # OHLCV has no intrabar volume-at-price. Distribute each candle's
    # volume uniformly over the bins intersecting its high-low range. This
    # uses more of the candle range than a single typical-price assignment,
    # but remains an explicitly labelled approximation.
    for row in candles:
        candle_low, candle_high = row["low"], row["high"]
        span = candle_high - candle_low
        if span <= 0:
            index = min(bins - 1, max(0, int((candle_low - low) / width)))
            volumes[index] += row["volume"]
            continue
        first = min(bins - 1, max(0, int((candle_low - low) / width)))
        last = min(bins - 1, max(0, int((candle_high - low) / width)))
        for index in range(first, last + 1):
            bin_low = low + index * width
            bin_high = low + (index + 1) * width
            overlap = max(0.0, min(candle_high, bin_high) - max(candle_low, bin_low))
            if overlap > 0:
                volumes[index] += row["volume"] * overlap / span
    poc_index = max(range(bins), key=lambda index: volumes[index])
    target = total_volume * value_area_fraction
    selected = {poc_index}
    accumulated = volumes[poc_index]
    left, right = poc_index - 1, poc_index + 1
    while accumulated < target and (left >= 0 or right < bins):
        left_volume = volumes[left] if left >= 0 else -1.0
        right_volume = volumes[right] if right < bins else -1.0
        if right_volume > left_volume:
            selected.add(right)
            accumulated += max(0.0, right_volume)
            right += 1
        else:
            selected.add(left)
            accumulated += max(0.0, left_volume)
            left -= 1
    return {
        "method": "candle_range_uniform_bin_proxy",
        "bins": bins,
        "poc": round(low + (poc_index + 0.5) * width, 4),
        "value_area_low": round(low + min(selected) * width, 4),
        "value_area_high": round(low + (max(selected) + 1) * width, 4),
        "total_volume": round(total_volume, 4),
        "bin_volumes": [round(value, 6) for value in volumes],
        "warning": "Approximation: each candle volume is uniformly distributed over its high-low range; not true exchange volume-at-price.",
    }


def analyze_equity_microstructure(
    candles: Sequence[Mapping[str, Any]],
    *,
    timeframe_minutes: int,
    opening_range_minutes: int = 15,
    session_open: str = "09:15",
    session_close: str = "15:30",
    previous_session_candles: Sequence[Mapping[str, Any]] | None = None,
    previous_session_complete: bool = False,
    volume_profile_bins: int = 24,
    value_area_fraction: float = 0.70,
    breakout_lookback: int = 20,
    orb_confirmation_bars: int = 2,
) -> dict[str, Any]:
    """Analyze one current NSE session plus an optional explicitly complete prior session."""
    if timeframe_minutes not in {1, 2, 3, 5, 10, 15, 30, 60}:
        raise ValueError("timeframe_minutes must be one of 1, 2, 3, 5, 10, 15, 30 or 60")
    if opening_range_minutes < timeframe_minutes or opening_range_minutes > 120:
        raise ValueError("opening_range_minutes must be >= timeframe_minutes and <= 120")
    if opening_range_minutes % timeframe_minutes:
        raise ValueError("opening_range_minutes must be divisible by timeframe_minutes")
    if not 5 <= volume_profile_bins <= 100:
        raise ValueError("volume_profile_bins must be between 5 and 100")
    if not 0.5 <= value_area_fraction <= 0.9:
        raise ValueError("value_area_fraction must be between 0.5 and 0.9")
    if not 5 <= breakout_lookback <= 100:
        raise ValueError("breakout_lookback must be between 5 and 100")
    if not 1 <= orb_confirmation_bars <= 5:
        raise ValueError("orb_confirmation_bars must be between 1 and 5")

    start_clock = _parse_clock(session_open, "session_open")
    close_clock = _parse_clock(session_close, "session_close")
    if start_clock >= close_clock:
        raise ValueError("session_open must be earlier than session_close")

    current = _normalize_candles(candles, "current-session")
    session_date = current[0]["time"].date()
    if any(row["time"].date() != session_date for row in current):
        raise ValueError("current candles must belong to exactly one exchange-local session date")
    session_start = datetime.combine(session_date, start_clock, tzinfo=IST)
    session_end = datetime.combine(session_date, close_clock, tzinfo=IST)
    bar_delta = timedelta(minutes=timeframe_minutes)
    if any(row["time"] < session_start or row["time"] + bar_delta > session_end for row in current):
        raise ValueError("current candles must fit inside the configured exchange session")
    if any((right["time"] - left["time"]) != bar_delta
           for left, right in zip(current, current[1:])):
        raise ValueError("current-session candles must be contiguous at the declared timeframe")

    latest = current[-1]
    price = latest["close"]
    last_bar_end = latest["time"] + bar_delta
    opening_end = session_start + timedelta(minutes=opening_range_minutes)
    opening_rows = [
        row for row in current
        if row["time"] >= session_start and row["time"] + bar_delta <= opening_end
    ]
    orb_ready = last_bar_end >= opening_end and len(opening_rows) == opening_range_minutes // timeframe_minutes
    orb: dict[str, Any] = {"status": "unavailable", "high": None, "low": None, "breakout": "not_ready"}
    if orb_ready:
        orb_high = max(row["high"] for row in opening_rows)
        orb_low = min(row["low"] for row in opening_rows)
        breakout = "above" if price > orb_high else "below" if price < orb_low else "inside"
        post_range = [row for row in current if row["time"] >= opening_end]
        confirming = post_range[-orb_confirmation_bars:]
        confirmed = (
            len(confirming) == orb_confirmation_bars
            and (all(row["close"] > orb_high for row in confirming) if breakout == "above"
                 else all(row["close"] < orb_low for row in confirming) if breakout == "below"
                 else False)
        )
        orb = {
            "status": "available", "high": round(orb_high, 4),
            "low": round(orb_low, 4), "breakout": breakout,
            "confirmation": "confirmed" if confirmed else "pending" if breakout != "inside" else "inside",
            "confirmation_bars_required": orb_confirmation_bars,
            "confirmation_bars_observed": len(confirming),
            "opening_range_minutes": opening_range_minutes,
            "bars": len(opening_rows),
        }

    total_volume = sum(row["volume"] for row in current)
    vwap = None
    if total_volume > 0 and current[0]["time"] == session_start:
        vwap = sum(
            ((row["high"] + row["low"] + row["close"]) / 3.0) * row["volume"]
            for row in current
        ) / total_volume

    previous_levels: dict[str, Any] = {
        "status": "unavailable", "high": None, "low": None,
        "breakout": "unavailable",
    }
    previous: list[dict[str, Any]] = []
    if previous_session_candles:
        previous = _normalize_candles(previous_session_candles, "previous-session")
        previous_dates = {row["time"].date() for row in previous}
        if len(previous_dates) != 1 or max(previous_dates) >= session_date:
            raise ValueError("previous-session candles must belong to one earlier exchange-local date")
        if previous_session_complete:
            prior_date = previous[0]["time"].date()
            prior_open = datetime.combine(prior_date, start_clock, tzinfo=IST)
            prior_close = datetime.combine(prior_date, close_clock, tzinfo=IST)
            if (previous[0]["time"] != prior_open
                    or previous[-1]["time"] + bar_delta != prior_close
                    or any((right["time"] - left["time"]) != bar_delta
                           for left, right in zip(previous, previous[1:]))):
                raise ValueError("previous_session_complete requires contiguous candles covering the full configured session")
            prior_high = max(row["high"] for row in previous)
            prior_low = min(row["low"] for row in previous)
            previous_levels = {
                "status": "available", "high": round(prior_high, 4),
                "low": round(prior_low, 4),
                "breakout": "above" if price > prior_high else "below" if price < prior_low else "inside",
                "session_date": previous[0]["time"].date().isoformat(),
            }

    failed_breakout = "none"
    if len(current) >= breakout_lookback + 2:
        reference = current[-(breakout_lookback + 2):-2]
        breakout_bar, confirmation_bar = current[-2], current[-1]
        resistance = max(row["high"] for row in reference)
        support = min(row["low"] for row in reference)
        if breakout_bar["close"] > resistance and confirmation_bar["close"] <= resistance:
            failed_breakout = "failed_upside_breakout"
        elif breakout_bar["close"] < support and confirmation_bar["close"] >= support:
            failed_breakout = "failed_downside_breakout"

    profile = _volume_profile(current, volume_profile_bins, value_area_fraction)
    atr = _atr(current)
    evidence: list[str] = []
    risks: list[str] = []
    score = 0.0
    available_features = 0
    total_features = 4

    if orb["status"] == "available":
        available_features += 1
        if orb["breakout"] == "above" and orb["confirmation"] == "confirmed":
            score += 25
            evidence.append(f"Confirmed opening-range breakout: {orb_confirmation_bars} consecutive closes above opening-range high.")
        elif orb["breakout"] == "below" and orb["confirmation"] == "confirmed":
            score -= 25
            evidence.append(f"Confirmed opening-range breakdown: {orb_confirmation_bars} consecutive closes below opening-range low.")
        elif orb["breakout"] in {"above", "below"}:
            risks.append("Opening-range break is pending consecutive-close confirmation; no directional ORB score applied.")
        else:
            evidence.append("Opening range has not been broken on a closing basis.")
    else:
        risks.append("Opening range is not complete or its full set of bars is unavailable.")

    if vwap is not None:
        available_features += 1
        if price > vwap:
            score += 15
            evidence.append("Price is above session VWAP.")
        elif price < vwap:
            score -= 15
            evidence.append("Price is below session VWAP.")
        else:
            evidence.append("Price is at session VWAP.")
    else:
        risks.append("Session VWAP unavailable: provide candles from the configured session open with positive cumulative volume.")

    if previous_levels["status"] == "available":
        available_features += 1
        if previous_levels["breakout"] == "above":
            score += 20
            evidence.append("Price is above the verified supplied previous-session high.")
        elif previous_levels["breakout"] == "below":
            score -= 20
            evidence.append("Price is below the verified supplied previous-session low.")
        else:
            evidence.append("Price remains inside previous-session high/low.")
    else:
        risks.append("Previous-session levels omitted: complete prior-session candles were not supplied.")

    if len(current) >= breakout_lookback + 2:
        available_features += 1
        if failed_breakout == "failed_upside_breakout":
            score -= 30
            evidence.append("Failed upside breakout: prior close exceeded reference resistance, latest close returned below it.")
        elif failed_breakout == "failed_downside_breakout":
            score += 30
            evidence.append("Failed downside breakout: prior close broke support, latest close reclaimed it.")
        else:
            evidence.append("No failed breakout detected under the configured two-close rule.")
    else:
        risks.append(f"Failed-breakout check requires at least {breakout_lookback + 2} current-session candles.")

    score = max(-100.0, min(100.0, score))
    coverage = available_features / total_features
    action = "BUY" if score >= 35 and coverage >= 0.5 else "SELL" if score <= -35 and coverage >= 0.5 else "HOLD"
    confidence = round(abs(score) / 100.0 * coverage, 3)
    stop_loss = target_1 = target_2 = risk_reward_1 = risk_reward_2 = None
    if atr is not None and action in {"BUY", "SELL"}:
        risk_distance = 1.5 * atr
        if action == "BUY":
            stop_loss = round(price - risk_distance, 4)
            target_1 = round(price + 1.5 * risk_distance, 4)
            target_2 = round(price + 2.0 * risk_distance, 4)
        else:
            stop_loss = round(price + risk_distance, 4)
            target_1 = round(price - 1.5 * risk_distance, 4)
            target_2 = round(price - 2.0 * risk_distance, 4)
        risk_reward_1, risk_reward_2 = 1.5, 2.0
    elif action != "HOLD":
        risks.append("Directional score exists, but at least 15 prior bars are required for ATR-based risk references.")

    if profile is None:
        risks.append("Volume profile unavailable because usable session volume or price range is missing.")
    else:
        evidence.append("Volume profile uniformly allocates candle volume across its high-low range; it is not true volume-at-price.")

    return {
        "session_date": session_date.isoformat(),
        "timeframe_minutes": timeframe_minutes,
        "as_of": last_bar_end.isoformat(),
        "price": round(price, 4),
        "opening_range": orb,
        "session_vwap": round(vwap, 4) if vwap is not None else None,
        "previous_session_levels": previous_levels,
        "failed_breakout": failed_breakout,
        "volume_profile": profile,
        "atr": round(atr, 4) if atr is not None else None,
        "signal": {
            "action": action, "score": round(score, 2),
            "confidence": confidence, "data_quality": round(coverage, 3),
            "evidence": evidence, "risks": risks,
            "entry_reference": round(price, 4) if action != "HOLD" else None,
            "stop_loss_reference": stop_loss,
            "target_1_reference": target_1,
            "target_2_reference": target_2,
            "risk_reward_target_1": risk_reward_1,
            "risk_reward_target_2": risk_reward_2,
            "confidence_note": "Heuristic signal strength multiplied by feature coverage; not a calibrated probability.",
        },
        "data_quality": {
            "current_session_candles": len(current),
            "previous_session_candles": len(previous),
            "previous_session_complete_asserted": bool(previous_session_complete),
            "volume_profile_method": "candle_range_uniform_bin_proxy",
            "warnings": [
                "All supplied candles are assumed complete; the caller must exclude an in-progress candle.",
                "Session VWAP is emitted only when the supplied series starts at the configured session open.",
                "ORB directional scoring requires the configured number of consecutive post-range closes.",
                "Session calendar and holidays are not inferred; session boundaries are caller-configurable.",
                "Previous-session levels are used only when previous_session_complete is explicitly true.",
            ],
        },
        "paper_trading": True,
        "live_execution_enabled": False,
        "orders_placed": False,
    }
