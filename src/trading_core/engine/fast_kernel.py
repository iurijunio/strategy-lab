from numba import njit


@njit(nogil=True)
def run(
    open_,
    high,
    low,
    close,
    is_close,
    long_entry,
    short_entry,
    exit_long_idx,
    exit_short_idx,
    entry_bars,
    stop_levels,
    target_levels,
    reverse,
    slippage,
    capacity,
    out_entry_i,
    out_exit_i,
    out_side,
    out_entry_px,
    out_exit_px,
):
    n = open_.shape[0]
    if n == 0:
        return 0, False
    nl = long_entry.shape[0]
    ns = short_entry.shape[0]
    nex = exit_long_idx.shape[0]
    nxs = exit_short_idx.shape[0]
    nbars = entry_bars.shape[0]
    pl = 0
    ps = 0
    xl = 0
    xs = 0
    dp = 0
    n_trades = 0
    i = 0
    pos = 0
    entry_i = 0
    entry_px = 0
    stop_px = 0
    tgt_px = 0
    pend_exit = False
    rev_side = 0
    flat_min_e = 1
    while True:
        if pos == 0:
            while pl < nl and long_entry[pl] < flat_min_e:
                pl += 1
            while ps < ns and short_entry[ps] < flat_min_e:
                ps += 1
            if pl >= nl and ps >= ns:
                break
            if pl < nl and (ps >= ns or long_entry[pl] <= short_entry[ps]):
                i = long_entry[pl]
                side = 1
            else:
                i = short_entry[ps]
                side = -1
            pos = side
            entry_i = i
            entry_px = open_[i] + side * slippage
            while dp < nbars and entry_bars[dp] < i:
                dp += 1
            if dp < nbars:
                sl = stop_levels[dp]
                tp = target_levels[dp]
            else:
                sl = 0
                tp = 0
            if sl > 0:
                stop_px = entry_px - side * sl
            else:
                stop_px = 0
            if tp > 0:
                tgt_px = entry_px + side * tp
            else:
                tgt_px = 0
            pend_exit = False
            rev_side = 0
        while pl < nl and long_entry[pl] <= i:
            pl += 1
        while ps < ns and short_entry[ps] <= i:
            ps += 1
        while xl < nex and exit_long_idx[xl] < i:
            xl += 1
        while xs < nxs and exit_short_idx[xs] < i:
            xs += 1
        if pend_exit:
            raw_px = open_[i]
            px = raw_px - pos * slippage
            if n_trades >= capacity:
                return n_trades, True
            out_entry_i[n_trades] = entry_i
            out_exit_i[n_trades] = i
            out_side[n_trades] = pos
            out_entry_px[n_trades] = entry_px
            out_exit_px[n_trades] = px
            n_trades += 1
            pos = 0
            pend_exit = False
            if rev_side != 0:
                pos = rev_side
                entry_i = i
                entry_px = open_[i] + rev_side * slippage
                while dp < nbars and entry_bars[dp] < i:
                    dp += 1
                if dp < nbars:
                    sl = stop_levels[dp]
                    tp = target_levels[dp]
                else:
                    sl = 0
                    tp = 0
                if sl > 0:
                    stop_px = entry_px - rev_side * sl
                else:
                    stop_px = 0
                if tp > 0:
                    tgt_px = entry_px + rev_side * tp
                else:
                    tgt_px = 0
            rev_side = 0
            if pos == 0:
                flat_min_e = i + 1
                continue
        if stop_px > 0 or tgt_px > 0:
            if pos == 1:
                hit_stop = stop_px > 0 and low[i] <= stop_px
                hit_tgt = tgt_px > 0 and high[i] >= tgt_px
            else:
                hit_stop = stop_px > 0 and high[i] >= stop_px
                hit_tgt = tgt_px > 0 and low[i] <= tgt_px
            if hit_stop and hit_tgt:
                hit_tgt = False
            if hit_stop or hit_tgt:
                if hit_stop:
                    lvl = stop_px
                else:
                    lvl = tgt_px
                if pos == 1:
                    if (hit_stop and open_[i] < lvl) or (hit_tgt and open_[i] > lvl):
                        raw_px = open_[i]
                    else:
                        raw_px = lvl
                else:
                    if (hit_stop and open_[i] > lvl) or (hit_tgt and open_[i] < lvl):
                        raw_px = open_[i]
                    else:
                        raw_px = lvl
                px = raw_px - pos * slippage
                if n_trades >= capacity:
                    return n_trades, True
                out_entry_i[n_trades] = entry_i
                out_exit_i[n_trades] = i
                out_side[n_trades] = pos
                out_entry_px[n_trades] = entry_px
                out_exit_px[n_trades] = px
                n_trades += 1
                pos = 0
                flat_min_e = i + 1
                continue
        if is_close[i]:
            raw_px = close[i]
            px = raw_px - pos * slippage
            if n_trades >= capacity:
                return n_trades, True
            out_entry_i[n_trades] = entry_i
            out_exit_i[n_trades] = i
            out_side[n_trades] = pos
            out_entry_px[n_trades] = entry_px
            out_exit_px[n_trades] = px
            n_trades += 1
            pos = 0
            flat_min_e = i + 1
            continue
        hit_exit = False
        if pos == 1:
            if xl < nex and exit_long_idx[xl] == i:
                hit_exit = True
        else:
            if xs < nxs and exit_short_idx[xs] == i:
                hit_exit = True
        if hit_exit:
            pend_exit = True
            rev_side = 0
            if reverse:
                if pos == 1:
                    if ps < ns and short_entry[ps] == i + 1:
                        rev_side = -1
                else:
                    if pl < nl and long_entry[pl] == i + 1:
                        rev_side = 1
        i += 1
        if i >= n:
            break
    return n_trades, False
