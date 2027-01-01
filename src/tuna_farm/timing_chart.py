"""Risk bands and a price index rebased to the first filtered close."""
from itertools import groupby
from math import ceil, floor


def graph(history):
    # Index, dates and class codes come only from the local filter, never analyst HTML.
    if len(history) < 2:
        return ""
    values = [v for _, v, *_ in history if v is not None]
    if not values:
        return ""
    low, high = floor(min(values)) - 1, ceil(max(values)) + 1
    n = len(history)
    dx = 1000 / n
    base = 0
    bands = []
    colors = ("#478fed", "#e4a52e", "#e5607a")
    for state, rows in groupby(history, key=lambda t: t[2]):
        end = base + sum(1 for _ in rows)
        if state is not None:
            bands.append(f'<rect x="{base*dx:.2f}" width="{(end-base)*dx:.2f}" height="190" '
                         f'fill="{colors[state]}" fill-opacity=".20"/>')
        base = end
    trace, move = [], "M"
    for i, (_, value, *_) in enumerate(history):
        if value is None:
            move = "M"
            continue
        trace.append(f"{move}{(i+.5)*dx:.2f},{(high-value)*190/(high-low):.2f}")
        move = "L"
    return (f'<svg class="regime-plot" aria-label="국면별 가격 추이 · 시작 100" viewBox="0 0 1000 190" '
            f'preserveAspectRatio="none" role="img" width="100%" height="190">{"".join(bands)}'
            f'<path d="M0 47.5H1000 M0 95H1000 M0 142.5H1000" stroke="currentColor" stroke-opacity=".14" '
            f'stroke-dasharray="4 4" fill="none"/>'
            f'<path d="{" ".join(trace)}" stroke="currentColor" stroke-width="1.7" '
            f'vector-effect="non-scaling-stroke" stroke-linejoin="round" fill="none"/></svg>')
