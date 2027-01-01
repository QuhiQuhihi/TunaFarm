"""Version-bound public investigations for any research theme. No fund, trial or model required."""

import gzip
import json
import re
import sqlite3
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from http.client import HTTPException
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

from . import idea_inbox
from . import theme_evidence as evidence
from .idea_inbox import _private_path
from .theme_universe import archive, read, save

STATES = ("근거 확보", "반증 발견", "추가 검증", "범위 밖")
_CUES = {
    "직접 매출과 분모": "매출|순도|순수|비중|사업|응용",
    "실제 상장·주주권": "상장|명의|지분|변경|유통|의결|조회 실패|운영사",
    "실적 전망과 수정 이력": "전망|수정|가이던스|컨센서스",
    "단가·물량과 현금흐름": "수주|실현|현금흐름|운임|재고|부채|가격",
    "유료 계약과 유지율": "반복|유료|구독|계약|갱신|ARR|NRR",
    "동일 기준 비교 상품": "구성|중복|지수|ETF|편입표|기존 상품",
    "공식 시행 여부": "승인|시행|법적|약가|소송|규제",
    "시장 환경과 시점": "금리|10년|VIX|환율|스프레드",
}
_DEFAULT = ["직접 매출과 분모", "실제 상장·주주권", "동일 기준 비교 상품"]
_PUBLIC = re.compile(r"[A-Za-z가-힣0-9][A-Za-z가-힣0-9 &./+-]{1,66}")
_ALLOWED = {"edgar", "original", "basket"}
_TITLES = "https://dumps.wikimedia.org/kowiki/latest/kowiki-latest-all-titles-in-ns0.gz"
_ACE = re.compile(r"(?<![a-z])ACE(?![a-z])|한국투자신탁", re.IGNORECASE)


def home(workspace):
    return _private_path(Path(workspace) / "feeds" / "theme-lab" / "tasks.json").parent


def public_terms(root):
    """A separately sourced public vocabulary. Never send a private title to a search service."""
    p = root / "vocabulary.json"
    terms = read(p) if p.exists() else {}
    return {
        k: v
        for k, v in terms.items()
        if _PUBLIC.fullmatch(k)
        and _PUBLIC.fullmatch(v)
        and not _ACE.search(k + " " + v)
    }


def market_terms(root):
    from . import theme_market

    terms = {}
    for item in theme_market.inventory(asset_type="ETF"):
        if item["identity"] != "matched" or _ACE.search(
            str(item["name"]) + " " + str(item.get("provider", ""))
        ):
            continue
        for field in ("underlying_index", "reference_name", "comparison_index"):
            label = item.get(field) or ""
            for term in re.findall(r"[가-힣]{3,}|[A-Za-z]{5,}", label):
                word = term.removesuffix("지수")
                if (
                    word.lower()
                    not in {
                        "글로벌",
                        "인덱스",
                        "액티브",
                        "미국",
                        "코리아",
                        "대한민국",
                        "index",
                        "investment",
                        "funds",
                        "global",
                        "korea",
                        "asset",
                        "active",
                    }
                    and len(word) >= 3
                ):
                    terms[word] = word
    save(root / "market-terms.json", terms)
    return terms


def _titles(raw):
    # Only public article names, never article text, queries or investment evidence.
    with gzip.GzipFile(fileobj=BytesIO(raw)) as src:
        data = src.read(64 * 1024 * 1024)
    if len(data) == 64 * 1024 * 1024 or not data.startswith(b"page_title\n"):
        raise ValueError("공개 용어 목록 확인")
    return data


def refresh_titles(root):
    """One fixed public download per month. No private search terms in any request."""
    path = root / "titles.json"
    try:
        if path.exists():
            old = read(path)
            if old["url"] == _TITLES and datetime.now(UTC) - datetime.fromisoformat(
                old["at"]
            ) < timedelta(days=30):
                return
        raw, ref = evidence.Capture(root).fetch(_TITLES)
        _titles(raw)
        save(path, ref)
    except (KeyError, ValueError, EOFError, OSError, HTTPException):
        # A failed download never replaces an earlier usable snapshot.
        return


def title_terms(root, rows):
    """Find exact word spans in the offline catalogue, never export unmatched fragments."""
    pointer = root / "titles.json"
    if not pointer.exists():
        return {}
    wants = set()
    for row in rows:
        parts = re.findall("[가-힣A-Za-z0-9]+", row["title"])
        for start in range(len(parts)):
            for length in range(1, min(len(parts) - start, 5) + 1):
                phrase = "".join(parts[start : start + length])
                if (
                    4 <= len(phrase) <= 28
                    and not _ACE.search(phrase)
                    and not phrase.isnumeric()
                ):
                    wants.add(phrase.lower().encode())
    ref = read(pointer)
    if ref["url"] != _TITLES or not wants:
        return {}
    data = _titles(evidence.Capture(root).original(ref["sha256"]))
    terms = {}
    for raw in data.splitlines():
        word = raw.translate(None, b"_-").lower()
        if word in wants:
            label = raw.decode("utf-8").replace("_", " ")
            if _PUBLIC.fullmatch(label) and not _ACE.search(label):
                terms[label] = label
    return terms


def public_topic(title, terms):
    normal = re.sub("[^0-9a-z가-힣]", "", title.lower())
    matches = []
    for key, value in terms.items():
        word = re.sub("[^0-9a-z가-힣]", "", key.lower())
        if (
            len(word) > 1
            and word in normal
            and _PUBLIC.fullmatch(value)
            and not _ACE.search(value)
        ):
            matches.append((len(word), value))
    return max(matches)[1] if matches else ""


def plan(row, case, terms):
    current = case and case["source_version"] == row["version"]
    ref = case if current else {}
    intent = " ".join(
        [
            row["summary"],
            row["next"],
            ref.get("issue", ""),
            ref.get("assets", ""),
            ref.get("next", ""),
        ]
    )
    axes = [k for k, p in _CUES.items() if re.search(p, intent, re.IGNORECASE)]
    axes = list(dict.fromkeys(axes + _DEFAULT))[: max(3, len(axes))]
    topic = public_topic(row["title"], terms)
    token = evidence.digest((row["source_id"] + "/" + row["version"]).encode())[:24]
    code = (
        case["code"]
        if current
        else "N" + evidence.digest(row["source_id"].encode())[:10].upper()
    )
    return {
        "ticket": token,
        "code": code,
        "version": row["version"],
        "source_id": row["source_id"],
        "url": row["url"],
        "title": row["title"],
        "as_of": row["date"] or row["edited_at"][:10],
        "issue": ref.get("issue")
        or row["next"]
        or "상장 주식으로 직접 노출을 재현할 수 있는가?",
        "scope": "범위 밖"
        if re.search(r"채권|인버스|레버리지|선물형|멀티에셋", row["title"])
        else "주식 조사",
        "topic": topic,
        "axes": axes,
        "original": bool(current),
    }


def prepare(workspace, *, market=False):
    from . import theme_cases

    root = home(workspace)
    batch = theme_cases._batch(SimpleNamespace(team_home=workspace, personal=False))
    mapping = {c["source_id"]: c for c in batch["cases"]} if batch else {}
    inbox = Path(workspace) / "notion.sqlite"
    inputs = [r for r in idea_inbox.read(inbox) if r["kind"] == "theme"]
    if not inbox.exists():
        inputs = [c["source"] for c in mapping.values()]
    p = root / "market-terms.json"
    if market or not p.is_file():
        try:
            market_terms(root)
        except (OSError, ValueError, sqlite3.Error, KeyError):
            pass
    terms = {**(read(p) if p.exists() else {}), **public_terms(root)}
    uncovered = [row for row in inputs if not public_topic(row["title"], terms)]
    if uncovered:
        extra = title_terms(root, uncovered)
        terms = {**extra, **terms}
    jobs = sorted(
        [plan(row, mapping.get(row["source_id"]), terms) for row in inputs],
        key=lambda i: i["code"],
    )
    if len({j["code"] for j in jobs}) != len(jobs):
        raise ValueError("테마 식별자를 다시 확인하세요.")
    envelope = {"batch": batch["id"] if batch else "", "jobs": jobs}
    key = archive(root / "plans", envelope)
    save(root / "tasks.json", {"key": key})
    return envelope


def _load(root, kind, key):
    if not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError("조사 버전 확인")
    raw = _private_path(root / kind / (key + ".json")).read_bytes()
    if evidence.digest(raw) != key:
        raise ValueError("조사 결과가 변경되었습니다.")
    return json.loads(raw)


def tasks(root):
    if not (root / "tasks.json").exists():
        return {"jobs": [], "batch": ""}
    return _load(root, "plans", read(root / "tasks.json")["key"])


def result(root, job):
    ref = root / "current" / (job["ticket"] + ".json")
    if not ref.exists():
        return None
    doc = _load(root, "reports", read(ref)["key"])
    if doc["ticket"] != job["ticket"] or doc["version"] != job["version"]:
        raise ValueError("원본 버전 불일치")
    return doc


def queue(root, *, all_jobs=False):
    for job in tasks(root)["jobs"]:
        report = result(root, job)
        if not job["topic"] or (
            not all_jobs and report and date.fromisoformat(report["due"]) > date.today()
        ):
            continue
        # No Notion identifiers, titles, proposal contents, thresholds or research outcomes.
        yield {"ticket": job["ticket"], "topic": job["topic"], "axes": job["axes"]}


def _validate_text(text, limit):
    if (
        not isinstance(text, str)
        or not 1 <= len(text.strip()) <= limit
        or any(ord(s) < 32 for s in text)
    ):
        raise ValueError("항목별로 한 줄을 입력하세요.")
    return text.strip()


def _numbers(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 16:
        raise ValueError("연산 수 확인")
    numbers = [Decimal(str(v)) for v in values]
    if not all(
        v.is_finite() and abs(v) <= 10**18 and v.as_tuple().exponent >= -10
        for v in numbers
    ):
        raise ValueError("수치 범위 확인")
    return numbers


def calculate(op, vs):
    nums = _numbers(vs)
    if op == "sum":
        return sum(nums)
    if op == "mean":
        return sum(nums) / len(nums)
    if op == "revision" and len(nums) % 4 == 0:
        changes = []
        for i in range(0, len(nums), 4):
            a, b, c, d = nums[i : i + 4]
            if not 0 < a <= b or not 0 < c <= d:
                raise ValueError("이전과 현재 가이던스 상하단 확인")
            changes.append(((c + d) / (a + b) - 1) * 100)
        return sum(changes) / len(changes)
    if (
        op == "share"
        and len(nums) >= 2
        and min(nums) >= 0
        and 0 < nums[-1]
        and sum(nums[:-1]) <= nums[-1]
    ):
        return sum(nums[:-1]) / nums[-1] * 100
    if op == "growth" and len(nums) == 2 and nums[0] > 0:
        return (nums[1] / nums[0] - 1) * 100
    if op == "delta" and len(nums) == 2:
        return nums[1] - nums[0]
    raise ValueError("연산과 단위 확인")


def _basket(root, source):
    from . import theme_kr_peers

    url = theme_kr_peers._TIGER + "search/detail/pdfListAjax.ajax"
    proof = read(
        root / "evidence" / ("tiger" + source["asof"].replace("-", "") + ".json")
    )
    if (
        proof["url"] != url
        or proof["form"]["fixDate"] != source["asof"].replace("-", "")
        or source["url"]
        != theme_kr_peers._TIGER
        + "search/detail/index.do?ksdFund="
        + proof["form"]["ksdFund"]
    ):
        raise ValueError("바스켓 식별자 오류")
    key = proof["sha256"]
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("바스켓 버전 오류")
    data = _private_path(root / "evidence" / (key + ".body")).read_bytes()
    if evidence.digest(data) != key:
        raise ValueError("바스켓 무결성 오류")
    text = data.decode("utf-8-sig")
    rows = list(theme_kr_peers._table(text))
    count = re.search('data-tot-cnt="([0-9]+)"', text)
    if (
        not count
        or len(rows) != int(count[1])
        or len({r[0] for r in rows}) != len(rows)
    ):
        raise ValueError("바스켓 누락 또는 중복")
    if not all(
        len(k.split("=")) == 2 and any(r[0] + "=" + r[4] == k for r in rows)
        for k in source["anchors"]
    ):
        raise ValueError("바스켓 구성 불일치")
    return {"check": "basket", "refs": [proof], "count": len(rows)}


def _check_names(cap, proof, names, asof):
    """Negative evidence is bounded to a complete, dated exchange directory."""
    if not isinstance(names, list) or not 1 <= len(names) <= 16:
        raise ValueError("상호 확인")
    terms = [_validate_text(n, 80).casefold() for n in names]
    if proof["check"] != "original":
        return
    body = cap.original(proof["refs"][0]["sha256"]).decode("utf-8-sig")
    rows = [r.split("|") for r in body.splitlines()]
    if (
        len(rows) < 3
        or rows[0][1:2] != ["Security Name"]
        or not rows[-1][0].startswith(
            "File Creation Time: " + date.fromisoformat(asof).strftime("%m%d%Y")
        )
        or any(len(r) != len(rows[0]) or not r[1] for r in rows[1:-1])
    ):
        proof["check"] = "incomplete-list"
        return
    matches = sum(any(n in r[1].casefold() for n in terms) for r in rows[1:-1])
    proof.update(names=names, examined=len(rows) - 2, matches=matches)
    if matches:
        proof["check"] = "name-hit"


def _source(cap, item):
    if (
        not isinstance(item, dict)
        or set(item)
        - {
            "asof",
            "filed",
            "url",
            "anchors",
            "label",
            "fact",
            "kind",
            "locator",
            "absent_names",
        }
        or item.get("kind") not in (None, "pcf")
    ):
        raise ValueError("지원하지 않는 출처 필드")
    data = {k: _validate_text(item[k], 260) for k in ("label", "fact", "locator")}
    url = item["url"]
    if not evidence.safe(url):
        raise ValueError("자료 주소 확인")
    anchors = item["anchors"]
    if (
        not isinstance(anchors, list)
        or not 1 <= len(anchors) <= 8
        or any(
            not isinstance(k, str) or not 1 <= len(k.strip()) <= 100 for k in anchors
        )
    ):
        raise ValueError("대조 문구가 없습니다.")
    data.update(url=url, anchors=anchors, asof=evidence.stamp(item["asof"]))
    proof = (
        _basket(cap.root, item)
        if item.get("kind") == "pcf"
        else cap.check(url, anchors)
    )
    if "absent_names" in item:
        _check_names(cap, proof, item["absent_names"], data["asof"])
        if proof["check"] in ("basket", "edgar"):
            raise ValueError("상장 명부 확인")
    filed = proof.get("filed") or item.get("filed")
    if filed:
        data["filed"] = evidence.stamp(filed)
        if filed < data["asof"] or (item.get("filed") and item["filed"] != filed):
            proof["check"] = "date-mismatch"
    data["proof"] = proof
    return data


def _numbers_in(text):
    return {
        Decimal(x.replace(",", ""))
        for x in re.findall(
            r"(?<!\d)-?\d+(?:,\d{3})*(?:\.\d+)?", text.replace("−", "-")
        )
    }


def submit(workspace, record):
    root = home(workspace)
    if not isinstance(record, dict) or not isinstance(record.get("sources"), list):
        raise TypeError("조사 형식 확인")
    jobs = {j["ticket"]: j for j in tasks(root)["jobs"]}
    job = jobs.get(record.get("ticket"))
    if not job or not job["topic"]:
        raise ValueError("활성 공개 조사 과제 확인")
    content = {
        k: _validate_text(record[k], 400)
        for k in ("question", "reason", "finding", "counter", "next", "demand")
    }
    if record["state"] not in STATES or not 0 <= len(record["sources"]) <= 18:
        raise ValueError("판단 또는 근거 수 확인")
    if len(record["sources"]) < 2 and (
        record["state"] != "추가 검증" or record.get("calculations")
    ):
        raise ValueError("원문 부족 · 추가 검증만 가능")
    cap = evidence.Capture(root)
    sources = [_source(cap, item) for item in record["sources"]]
    unique = len({s["url"].split("#")[0] for s in sources})
    if unique != len(sources):
        raise ValueError("동일 자료를 두 번 셌습니다.")
    calculations = []
    for calc in record.get("calculations", []):
        name, op, values, unit, refs = calc
        if not refs or any(type(i) != int or not 1 <= i <= len(sources) for i in refs):
            raise ValueError("입력 자료 번호 확인")
        value = calculate(op, values)
        facts = " ".join(sources[i - 1]["fact"] for i in refs)
        anchors = " ".join(a for i in refs for a in sources[i - 1]["anchors"])
        if not set(_numbers(values)) <= _numbers_in(facts) & _numbers_in(anchors):
            raise ValueError("산식 입력과 인용 수치 불일치")
        calculations.append(
            {
                "name": _validate_text(name, 95),
                "op": op,
                "values": list(map(str, values)),
                "result": str(value.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)),
                "unit": _validate_text(unit, 24),
                "refs": refs,
            }
        )
    complete = len(sources) >= 2 and all(
        s["proof"]["check"] in _ALLOWED for s in sources
    )
    state = record["state"] if complete else "대조 보류"
    if job["scope"] == "범위 밖":
        state = "범위 밖"
    plan = root / "current" / (job["ticket"] + ".json")
    old = read(plan)["key"] if plan.is_file() else None
    today = date.today()
    payload = {
        **content,
        "ticket": job["ticket"],
        "version": job["version"],
        "state": state,
        "complete": complete,
        "sources": sources,
        "calculations": calculations,
        "observed": today.isoformat(),
        "due": (today + timedelta(days=7 if complete else 1)).isoformat(),
    }
    if old:
        prior = result(root, job)
        if all(prior[k] == v for k, v in payload.items()):
            return prior
    doc = {
        **payload,
        "prior": old,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    key = archive(root / "reports", doc)
    save(plan, {"key": key})
    return doc
