import numpy as np
from numba import njit


@njit(nogil=True)
def evaluate(
    entry_i,
    exit_i,
    side,
    entry_px,
    exit_px,
    bar_minute,
    weekday_of_bar,
    day_of_bar,
    bar_close,
    close_bars,
    start,
    step,
    end_count,
    close_count,
    group_masks,
    weekday_slot,
    slot_offsets,
    slot_groups,
    n_weekdays,
    price_scale,
    point_value,
    brokerage,
    fees,
    slippage,
    contracts,
    tick_money,
    min_trades,
    out_trades,
    out_net,
    out_drawdown,
    out_fr,
    out_computed,
    out_weekday_trades,
    out_weekday_net,
):
    n_trades = entry_i.shape[0]
    n_groups = out_trades.shape[1]
    t_minute = np.empty(n_trades, dtype=np.int64)
    t_slot = np.empty(n_trades, dtype=np.int64)
    t_day = np.empty(n_trades, dtype=np.int64)
    for t in range(n_trades):
        entry = entry_i[t]
        t_minute[t] = bar_minute[entry]
        weekday = weekday_of_bar[entry]
        if weekday >= 1 and weekday <= 7:
            t_slot[t] = weekday_slot[weekday]
        else:
            t_slot[t] = -1
        t_day[t] = day_of_bar[exit_i[t]]
    net_c = np.empty(n_trades, dtype=np.float64)
    wcount = np.empty(n_weekdays, dtype=np.int64)
    wnet = np.empty(n_weekdays, dtype=np.float64)
    active = np.empty(n_groups, dtype=np.bool_)
    cum = np.empty(n_groups, dtype=np.float64)
    peak = np.empty(n_groups, dtype=np.float64)
    dd = np.empty(n_groups, dtype=np.float64)
    contracts_f = float(contracts)
    scale_f = float(price_scale)
    cost = (brokerage + fees) * contracts_f * 2.0
    for close_index in range(1, close_count + 1):
        for t in range(n_trades):
            day = t_day[t]
            close_bar = close_bars[day, close_index]
            if exit_i[t] > close_bar:
                raw = bar_close[close_bar]
                px = raw - side[t] * slippage
            else:
                px = exit_px[t]
            stored = side[t] * (px - entry_px[t])
            points = float(stored) / scale_f
            gross = points * point_value * contracts_f
            net_c[t] = gross - cost
        max_end = end_count if end_count < close_index else close_index
        for end_index in range(1, max_end + 1):
            end_minute = start + end_index * step
            pair = (
                (end_index - 1) * (close_count + 1)
                - (end_index - 1) * end_index // 2
                + (close_index - end_index)
            )
            for s in range(n_weekdays):
                wcount[s] = 0
                wnet[s] = 0.0
            for g in range(n_groups):
                active[g] = False
                out_trades[pair, g] = 0
                out_net[pair, g] = 0.0
                out_drawdown[pair, g] = np.nan
                out_fr[pair, g] = np.nan
                out_computed[pair, g] = False
            for t in range(n_trades):
                if t_minute[t] <= end_minute and t_slot[t] >= 0:
                    s = t_slot[t]
                    wcount[s] += 1
                    wnet[s] += net_c[t]
            for s in range(n_weekdays):
                out_weekday_trades[pair, s] = wcount[s]
                out_weekday_net[pair, s] = wnet[s]
            for g in range(n_groups):
                mask = group_masks[g]
                count = 0
                total = 0.0
                for s in range(n_weekdays):
                    if (mask >> s) & 1:
                        count += wcount[s]
                        total += wnet[s]
                out_trades[pair, g] = count
                out_net[pair, g] = total
                if count >= min_trades:
                    active[g] = True
                    out_computed[pair, g] = True
                    cum[g] = 0.0
                    peak[g] = 0.0
                    dd[g] = 0.0
            for t in range(n_trades):
                if t_minute[t] <= end_minute:
                    s = t_slot[t]
                    if s >= 0:
                        value = net_c[t]
                        begin = slot_offsets[s]
                        finish = slot_offsets[s + 1]
                        for j in range(begin, finish):
                            g = slot_groups[j]
                            if active[g]:
                                total = cum[g] + value
                                cum[g] = total
                                if total > peak[g]:
                                    peak[g] = total
                                fall = peak[g] - total
                                if fall > dd[g]:
                                    dd[g] = fall
            for g in range(n_groups):
                if active[g]:
                    out_net[pair, g] = cum[g]
                    drawdown = dd[g]
                    if drawdown == 0.0:
                        drawdown = tick_money
                    out_drawdown[pair, g] = drawdown
                    out_fr[pair, g] = cum[g] / drawdown


@njit(nogil=True)
def select(
    entry_i,
    exit_i,
    side,
    entry_px,
    exit_px,
    bar_minute,
    weekday_of_bar,
    day_of_bar,
    bar_close,
    close_bars,
    day_ids,
    close_index,
    end_minute,
    group_mask,
    weekday_slot,
    price_scale,
    point_value,
    brokerage,
    fees,
    slippage,
    contracts,
    out_net,
    out_day,
):
    n_trades = entry_i.shape[0]
    contracts_f = float(contracts)
    scale_f = float(price_scale)
    cost = (brokerage + fees) * contracts_f * 2.0
    count = 0
    for t in range(n_trades):
        entry = entry_i[t]
        if bar_minute[entry] > end_minute:
            continue
        weekday = weekday_of_bar[entry]
        if weekday < 1 or weekday > 7:
            continue
        slot = weekday_slot[weekday]
        if slot < 0 or ((group_mask >> slot) & 1) == 0:
            continue
        day = day_of_bar[exit_i[t]]
        close_bar = close_bars[day, close_index]
        if exit_i[t] > close_bar:
            px = bar_close[close_bar] - side[t] * slippage
        else:
            px = exit_px[t]
        stored = side[t] * (px - entry_px[t])
        points = float(stored) / scale_f
        gross = points * point_value * contracts_f
        out_net[count] = gross - cost
        out_day[count] = day_ids[day]
        count += 1
    return count
