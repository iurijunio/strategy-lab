from numba import njit


@njit(nogil=True)
def run(
    open_,
    high,
    low,
    close,
    entry_long,
    entry_short,
    exit_long,
    exit_short,
    in_entry_window,
    is_close_time,
    day_id,
    stop_distance,
    target_distance,
    allow_long,
    allow_short,
    reverse,
    slippage,
    capacity,
    out_entry_i,
    out_exit_i,
    out_side,
    out_entry_px,
    out_exit_px,
    out_reason,
    out_mae,
    out_mfe,
    out_stop,
    out_target,
    out_ambiguous,
):
    n = open_.shape[0]
    pos = 0
    entry_i = 0
    entry_px = 0
    stop_px = 0
    tgt_px = 0
    mae = 0
    mfe = 0
    n_trades = 0
    ambiguous = 0
    pend_entry = 0
    pend_exit = False
    for i in range(n):
        if pos != 0 and pend_exit:
            raw = open_[i]
            if pos == 1:
                px = raw - slippage
            else:
                px = raw + slippage
            if n_trades >= capacity:
                return n_trades, ambiguous, True
            out_entry_i[n_trades] = entry_i
            out_exit_i[n_trades] = i
            out_side[n_trades] = pos
            out_entry_px[n_trades] = entry_px
            out_exit_px[n_trades] = px
            out_reason[n_trades] = 2
            out_mae[n_trades] = mae
            out_mfe[n_trades] = mfe
            out_stop[n_trades] = stop_px
            out_target[n_trades] = tgt_px
            out_ambiguous[n_trades] = 0
            n_trades += 1
            pos = 0
        pend_exit = False

        if pos == 0 and pend_entry != 0 and in_entry_window[i]:
            pos = pend_entry
            entry_i = i
            if pos == 1:
                entry_px = open_[i] + slippage
            else:
                entry_px = open_[i] - slippage
            sl = stop_distance[i]
            tp = target_distance[i]
            if sl > 0:
                stop_px = entry_px - pos * sl
            else:
                stop_px = 0
            if tp > 0:
                tgt_px = entry_px + pos * tp
            else:
                tgt_px = 0
            mae = 0
            mfe = 0
        pend_entry = 0

        if pos != 0:
            if pos == 1:
                up = high[i] - entry_px
                dn = low[i] - entry_px
            else:
                up = entry_px - low[i]
                dn = entry_px - high[i]
            if up > mfe:
                mfe = up
            if dn < mae:
                mae = dn
            hit_stop = False
            hit_tgt = False
            if pos == 1:
                if stop_px > 0 and low[i] <= stop_px:
                    hit_stop = True
                if tgt_px > 0 and high[i] >= tgt_px:
                    hit_tgt = True
            else:
                if stop_px > 0 and high[i] >= stop_px:
                    hit_stop = True
                if tgt_px > 0 and low[i] <= tgt_px:
                    hit_tgt = True
            amb = False
            if hit_stop and hit_tgt:
                amb = True
                hit_tgt = False
            if hit_stop or hit_tgt:
                if hit_stop:
                    lvl = stop_px
                    reason = 0
                else:
                    lvl = tgt_px
                    reason = 1
                if pos == 1:
                    if (hit_stop and open_[i] < lvl) or (hit_tgt and open_[i] > lvl):
                        raw = open_[i]
                    else:
                        raw = lvl
                else:
                    if (hit_stop and open_[i] > lvl) or (hit_tgt and open_[i] < lvl):
                        raw = open_[i]
                    else:
                        raw = lvl
                if pos == 1:
                    px = raw - slippage
                else:
                    px = raw + slippage
                if n_trades >= capacity:
                    return n_trades, ambiguous, True
                out_entry_i[n_trades] = entry_i
                out_exit_i[n_trades] = i
                out_side[n_trades] = pos
                out_entry_px[n_trades] = entry_px
                out_exit_px[n_trades] = px
                out_reason[n_trades] = reason
                out_mae[n_trades] = mae
                out_mfe[n_trades] = mfe
                out_stop[n_trades] = stop_px
                out_target[n_trades] = tgt_px
                if amb:
                    out_ambiguous[n_trades] = 1
                    ambiguous += 1
                else:
                    out_ambiguous[n_trades] = 0
                n_trades += 1
                pos = 0

        if pos != 0 and is_close_time[i]:
            raw = close[i]
            if pos == 1:
                px = raw - slippage
            else:
                px = raw + slippage
            if n_trades >= capacity:
                return n_trades, ambiguous, True
            out_entry_i[n_trades] = entry_i
            out_exit_i[n_trades] = i
            out_side[n_trades] = pos
            out_entry_px[n_trades] = entry_px
            out_exit_px[n_trades] = px
            out_reason[n_trades] = 3
            out_mae[n_trades] = mae
            out_mfe[n_trades] = mfe
            out_stop[n_trades] = stop_px
            out_target[n_trades] = tgt_px
            out_ambiguous[n_trades] = 0
            n_trades += 1
            pos = 0

        if pos != 0:
            if (pos == 1 and exit_long[i]) or (pos == -1 and exit_short[i]):
                pend_exit = True
                if (
                    reverse
                    and in_entry_window[i]
                    and i + 1 < n
                    and in_entry_window[i + 1]
                    and day_id[i + 1] == day_id[i]
                ):
                    if pos == 1 and entry_short[i] and allow_short:
                        pend_entry = -1
                    elif pos == -1 and entry_long[i] and allow_long:
                        pend_entry = 1
        elif (
            in_entry_window[i]
            and i + 1 < n
            and in_entry_window[i + 1]
            and day_id[i + 1] == day_id[i]
        ):
            if entry_long[i] and allow_long:
                pend_entry = 1
            elif entry_short[i] and allow_short:
                pend_entry = -1
    return n_trades, ambiguous, False
