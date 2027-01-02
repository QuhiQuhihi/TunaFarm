"""Assemble dated, local-only market observations. No prices or user records in the client."""

import gzip
import json

if __package__:
    from .config import DATA, prepare_data
    from .naming import label, names
    from .projection import load
else:
    from config import DATA, prepare_data
    from naming import label, names
    from projection import load

LAYERS = ("upper", "fixed", "dynamic")
CASES = {
    2101: ("데이터센터 전력 인프라", "power"),
    1035: ("반도체 제조·검사장비", "semi"),
    1734: ("금·은 광산", "gold"),
    2700: ("전력망·산업시설 건설", "grid"),
    2051: ("전력·인프라 시공", ""),
    2390: ("방산·정부 IT 서비스", ""),
    1388: ("전력 설비·건설", ""),
}
KOREAN = {
    "VRT": "버티브",
    "ETN": "이튼",
    "VST": "비스트라",
    "CEG": "콘스텔레이션 에너지",
    "GEV": "GE 버노바",
    "NVT": "엔벤트 일렉트릭",
    "NRG": "NRG 에너지",
    "APH": "암페놀",
    "MOD": "모딘 매뉴팩처링",
    "HUBB": "허벨",
    "TLN": "탈렌 에너지",
    "TT": "트레인 테크놀로지스",
    "JCI": "존슨컨트롤즈",
    "AAON": "에이에이온",
    "FLS": "플로우서브",
    "GTLS": "차트 인더스트리스",
    "FIX": "컴포트 시스템즈 USA",
    "PWR": "콴타 서비스",
    "STRL": "스털링 인프라스트럭처",
    "EME": "엠코 그룹",
    "MTZ": "마스텍",
    "PRIM": "프리모리스 서비스",
    "KLAC": "KLA",
    "LRCX": "램리서치",
    "AMAT": "어플라이드 머티어리얼즈",
    "ONTO": "온토 이노베이션",
    "MKSI": "MKS 인스트루먼츠",
    "TER": "테라다인",
    "NEM": "뉴몬트",
    "CDE": "쾨르 마이닝",
    "HL": "헤클라 마이닝",
    "NVDA": "엔비디아",
    "ORCL": "오라클",
    "AEM": "애그니코 이글 마인스",
}


def read(fn):
    return json.loads((DATA / fn).read_text(encoding="utf8"))


def compact(x):
    if isinstance(x, float):
        return round(x, 6)
    if isinstance(x, list):
        return [compact(item) for item in x]
    if isinstance(x, dict):
        return {k: compact(v) for k, v in x.items()}
    return x


def decisions(q):
    """Validation belongs to the day the evidence became observable."""
    seen = {}
    for i, d in enumerate(q):
        test = {}
        outcomes = {}
        if i:
            for layer in LAYERS[1:]:
                for g in q[i - 1][layer]:
                    v = g["validation"]
                    if g["event"] and v:
                        assert v["asof"] == d["d"]
                        test[g["track"]] = {
                            k: x for k, x in v.items() if k not in ("outcome", "twice")
                        }
        if i >= 2:
            for layer in LAYERS[1:]:
                for g in q[i - 2][layer]:
                    v = g["validation"]
                    if g["event"] and v and v["independent"]:
                        outcomes[g["track"]] = v["outcome"]
        seen[d["d"]] = (compact(test), outcomes)
    return seen


def build():
    data, dates = load()
    geom = read("geometry.json")
    stocks = [
        [a[0], KOREAN.get(a[0]) or names.get(a[0]) or a[1]] for a in data["symbols"]
    ]
    cases = read("basket.json")
    if cases["meta"]["snapshot"] != data["snapshot"]:
        raise ValueError("바스켓과 지도의 자료판이 다릅니다.")
    assert len(dates) == 31 and dates[15]["dynamic"][164]["track"] == 2101
    assert {stocks[k][0] for k in dates[15]["dynamic"][164]["m"]} == {
        "VRT",
        "ETN",
        "VST",
        "CEG",
        "GEV",
        "NVT",
        "NRG",
        "APH",
        "MOD",
        "HUBB",
    }
    assert (
        data["stats"]["fixed"]["events"] == 199
        and data["stats"]["dynamic"]["events"] == 304
    )
    evidence = decisions(data["snap"])
    timeline = []
    lineages = {}
    titles = {}
    counter = 0
    for n, d in enumerate(dates):
        date = d["d"]
        score, xy = geom[date]
        quarter = bool(d["dynamic"])
        assert quarter == (n % 3 == 0)
        test, results = evidence.get(date, ({}, {}))
        snap = {
            "d": date,
            "b": d["start"],
            "n": len(d["keys"]),
            "total": d["total"],
            "score": score,
            "v": test,
            "end": results,
        }
        # Physical clusters and economic hypotheses have separate namespaces.
        # A new track may join an observed peer's hypothesis, never change past IDs.
        if quarter:
            for layer, opposite in [("fixed", "dynamic"), ("dynamic", "fixed")]:
                for g in d[layer]:
                    t = g["track"]
                    if t in lineages:
                        continue
                    other = (
                        d[opposite][g["match"]]["track"]
                        if g["match"] is not None
                        else None
                    )
                    if other in lineages:
                        lineages[t] = lineages[other]
                    else:
                        counter += 1
                        lineages[t] = counter
        offset = 0
        for k, layer in enumerate(LAYERS):
            groups = []
            for g in d[layer]:
                t = g.get("track", 0)
                x, y, near, *_ = xy[offset]
                offset += 1
                short = label([stocks[m][0] for m in g["m"]])
                if t:
                    short = CASES.get(t, (titles.get(t) or short, ""))[0]
                    if short:
                        titles[t] = short
                groups.append(
                    [
                        t,
                        lineages.get(t, 0),
                        short,
                        g["m"],
                        (
                            g["r"] * 10000
                            if abs(g["r"] - 0.2) < 0.00005
                            else round(g["r"] * 10000)
                        ),
                        x,
                        y,
                        g.get("event") or "",
                        g.get("match"),
                        near[0],
                        round(near[1] * 1000),
                    ]
                )
            snap["afx"[k]] = groups
        assert offset == len(xy)
        timeline.append(snap)
    # Only bundle case-specific runs for dates that actually have this observation.
    for track, (_, example) in CASES.items():
        if not example:
            continue
        case = cases["cases"][example]
        observed = [
            d for d in data["snap"] if any(g["track"] == track for g in d["dynamic"])
        ]
        assert observed[0]["d"] == case["formed"]
        case["dates"] = {d["d"]: case["dates"][d["d"]] for d in observed}
    return {
        "s": stocks,
        "dates": timeline,
        "baskets": cases["cases"],
        "ref": data["ref"],
        "digest": data["snapshot"],
        "examples": {t: key for t, (_, key) in CASES.items() if key},
    }


def pack(data):
    text = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return gzip.compress(text.encode(), compresslevel=9, mtime=0)


if __name__ == "__main__":
    prepare_data()
    payload = build()
    extra = read("extra.json")
    for d in payload["dates"]:
        if not d["x"]:
            continue
        day = extra[d["d"]]
        if len(day) != sum(len(d[k]) for k in "afx"):
            raise ValueError("분기 관측과 바스켓 계산 수가 다릅니다.")
        for k in "afx":
            for t, _, _, m, *_ in d[k]:
                study = day[str(t)]
                if len(m) >= 3 and study["seeds"] != [
                    payload["s"][i][0] for i in m[:3]
                ]:
                    raise ValueError("바스켓 대표 종목이 해당 군집과 다릅니다.")
                if set(study["dates"]) != {"40", "120", "252", "504"}:
                    raise ValueError("바스켓 분석 기간이 누락되었습니다.")
    for name in ["core", "atlas"]:
        if name == "atlas":
            payload["extra"] = extra
        if name == "core":
            # Inline copy omits long security-name tails. Tickers remain exact.
            shorter = [
                [sym, text if len(text) < 29 else text[:25] + "…"]
                for sym, text in payload["s"]
            ]
            buf = pack(dict(payload, s=shorter))
        else:
            buf = pack(payload)
        temp = DATA / (name + ".tmp")
        temp.write_bytes(buf)
        temp.replace(DATA / (name + ".json.gz"))
        print(name, len(buf))
