"""Independent prioritisation notes on a single saved proposal revision."""

from pathlib import Path
from statistics import median

from . import development_workspace as development
from . import idea_inbox, lab_log, product_ideas
from .analysis import identity, instant
from .history_finos import _field
from .history_render import _details, _e, _line, _section, _table

CRITERIA = [
    ("market", "시장·시점", 25),
    ("investor", "투자자 목적", 20),
    ("difference", "기존 상품 대비 차별점", 25),
    ("assets", "기업·기초자산", 15),
    ("construction", "ETF 구성 적합성", 15),
]
_NOTES = {"rationale": "평가 근거", "contrary": "반례", "missing": "미확인 사항", "next_check": "다음 확인"}
_OPTIONAL = {"handoff_owner": "확인 담당자 제안", "effort": "예상 소요 시간"}


def total(values):
    """Weight the five ratings, allowing half points only for even-sized medians."""
    if (not isinstance(values, (list, tuple)) or len(values) != len(CRITERIA)
            or any(type(v) not in (int, float) or not 1 <= v <= 5 or (v * 2) % 1 for v in values)):
        raise ValueError("다섯 항목에 1~5점 또는 항목별 중앙값을 입력하세요.")
    tenths = sum(int(v * 2) * weight for v, (_, _, weight) in zip(values, CRITERIA, strict=True))
    return (tenths + 5) // 10


def band(total):
    if type(total) is not int or not 0 <= total <= 100:
        raise ValueError("100점 기준 정수 점수를 확인하세요.")
    return "개발 우선 검토" if total >= 70 else "짧은 확인" if total >= 55 else "보류·종료 검토"


def form():
    scale = [(str(i), f"{i}점") for i in range(1, 6)]
    fields = [_field(key, f"{label} · {weight}%", None, scale) for key, label, weight in CRITERIA]
    fields += [_field(key, label) for key, label in _NOTES.items()]
    fields += [_field(key, label + " · 선택") for key, label in _OPTIONAL.items()]
    result = development._form("score", "독립 평가 저장", fields)
    result["description"] = "제안 작성자를 제외한 평가자가 항목마다 1~5점을 매깁니다. 같은 버전에 다시 평가하면 이력이 남습니다."
    return result


def _path(desk):
    if not development._team(desk):
        raise ValueError("독립 평가는 비공개 팀 연구 환경에서만 가능합니다.")
    root = Path(desk.team_home).resolve()
    ideas = idea_inbox._private_path(desk.idea_path)
    path = idea_inbox._private_path(root / "proposal_scores.sqlite")
    if ideas.parent != root or path != root / "proposal_scores.sqlite" or path == ideas:
        raise ValueError("팀 제안과 독립 평가의 보관 위치를 확인하세요.")
    return path


def _rating(value):
    if type(value) not in (str, int) or str(value) not in ("1", "2", "3", "4", "5"):
        raise ValueError("각 항목에 1~5점 사이의 정수를 선택하세요.")
    return int(value)


def submit(desk, owner, data):
    path = _path(desk)
    row = development._submission(desk, owner, data, form(), _OPTIONAL)
    if owner.casefold() == row["owner"].casefold():
        raise ValueError("해당 제안 버전의 작성자는 독립 평가를 남길 수 없습니다.")
    ratings = [_rating(data[key]) for key, _, _ in CRITERIA]
    points = total(ratings)
    notes = {key: product_ideas._text(data.get(key, ""), 2048 if key in _NOTES else 160,
                                     optional=key in _OPTIONAL, label=label)
             for key, label in (_NOTES | _OPTIONAL).items()}
    body = {"idea_id": data["idea_id"], "version": row["version"], "draft_ref": development._draft_ref(row),
            "criteria": CRITERIA, "ratings": ratings, "total": points, "band": band(points), **notes}
    key = "score-" + lab_log.digest([owner, body])
    added = lab_log.append(path, "live", data["idea_id"], owner, [(key, "score", {"id": key, **body})])
    return {"id": key, "idea_id": data["idea_id"], "version": row["version"], "added": added,
            "total": points, "band": body["band"],
            "message": "독립 평가를 저장했습니다." if added else "이미 저장한 독립 평가입니다."}


def history(desk, idea_id, version):
    if not development._team(desk):
        return []
    path = _path(desk)
    row = development._select(development._ideas(desk).get(identity(idea_id), {}), version)
    ref = development._draft_ref(row)
    if not path.is_file():
        return []
    return [r for r in lab_log.history(path, "live", idea_id)
            if r["event"] == "score" and r["draft_ref"] == ref and r["version"] == row["version"]
            and r["actor"].casefold() != row["owner"].casefold()]


def _evidence(row):
    stamp = instant(row["recorded_at"]).astimezone(product_ideas._KST).strftime("%Y-%m-%d %H:%M:%S KST")
    marks = " · ".join(f"{_e(label)} {_e(value)}점" for (_, label, _), value in
                       zip(row["criteria"], row["ratings"], strict=True))
    out = (f'<h3>{_e(row["actor"])} · {_e(row["total"])}점 · {_e(row["band"])}</h3>'
           f'<small>{stamp}</small><p>{marks}</p>')
    out += "".join(_line(label, _e(row[key])) for key, label in (_NOTES | _OPTIONAL).items() if row[key])
    return out + f'<small>평가 ID　{_e(row["id"])}</small>'


def render(desk, idea_id, version):
    if not development._team(desk):
        return ""
    records = history(desk, idea_id, version)
    criteria = [list(c) for c in CRITERIA]
    latest = {r["actor"].casefold(): r for r in records if r["criteria"] == criteria}
    out = _section("제안 독립 평가", f"{_e(version)}차 · 평가자 {len(latest)}명")
    out += ('<p class="caption">항목별 중앙값을 5로 나눈 뒤 배점을 곱합니다. 합계만 반올림합니다. '
            '점수는 추가 조사 순서를 정하는 참고 자료입니다. 개발 승인과 업무 배정은 별도입니다.</p>')
    if not latest:
        out += '<p class="notice">현재 평가 기준으로 받은 점수가 없습니다. 제안 작성자 외의 팀원이 독립 평가를 저장할 수 있습니다.</p>'
    else:
        rows, medians, debate = [], [], []
        for index, (_, label, weight) in enumerate(CRITERIA):
            ratings = [r["ratings"][index] for r in latest.values()]
            middle = median(ratings)
            medians.append(middle)
            spread = max(ratings) - min(ratings)
            if spread >= 2:
                debate.append(label)
            marks = " · ".join(f'{_e(r["actor"])} {r["ratings"][index]}점' for r in latest.values())
            rows.append((label, f"{weight}%", f"{middle:g}점", marks,
                         f"<b>논의 필요 · {spread}점 차</b>" if spread >= 2 else f"{spread}점 차"))
        points = total(medians)
        out += _line("개인 평가" if len(latest) == 1 else "평가자별 최신 기록 기준", f"{points} / 100점 · {band(points)}")
        out += _table(("항목", "배점", "중앙값", "개별 평가", "최고·최저 차이"), rows)
        if debate:
            out += f'<p class="notice alert">{" · ".join(debate)}에서 2점 이상 차이가 납니다. 평가 근거와 반례를 대조하세요.</p>'
        out += _details("최신 평가 근거와 후속 조사 제안", "".join(map(_evidence, latest.values())), expanded=bool(debate))
    if records:
        out += _details(f"평가 이력 {len(records)}건 · 최신순", "".join(map(_evidence, reversed(records))))
    return out
