"""Human-facing horizons. Keep each study's original session counts and calendar."""
LABELS = {5: "1주", 10: "2주", 20: "1개월", 21: "1개월", 60: "3개월", 63: "3개월",
          120: "6개월", 126: "6개월", 240: "12개월", 252: "12개월", 504: "24개월"}
SVD_WINDOWS = (5, 21, 63, 126, 252)
THEME_PRESETS = (21, 63, 126, 252)
# Saved baskets must replay on their original sessions, including the old six-month sample.
THEME_WINDOWS = tuple(sorted((*THEME_PRESETS, 40, 120, 504)))


def basket_label(days):
    if days == 40:
        return "2개월"
    if days == 120:
        return "6개월 (기존)"
    return LABELS[days]


def options(days):
    return [(str(n), LABELS[n]) for n in days]
