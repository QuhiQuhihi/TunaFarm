"""Human-facing horizons. Keep each study's original session counts and calendar."""
LABELS = {5: "1주", 10: "2주", 20: "1개월", 21: "1개월", 60: "3개월", 63: "3개월",
          120: "6개월", 126: "6개월", 240: "12개월", 252: "12개월", 504: "24개월"}
SVD_WINDOWS = (5, 21, 63, 126, 252)


def options(days):
    return [(str(n), LABELS[n]) for n in days]
