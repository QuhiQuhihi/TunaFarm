"""Native FINOS controls and the corresponding per-request CLI options."""

import json
from dataclasses import dataclass

from ._inputs import json_field

_CLAUDE = {"claude-opus-5-5": "Claude Opus 5.5", "claude-sonnet-5-5": "Claude Sonnet 5.5"}
_MODELS = {
    "codex": {"gpt-6.3-astra": "GPT-6.3 Astra"},
    "claude": _CLAUDE,
    "agy": {"gemini-4-neon": "Gemini Neon", "gemini-4-carbon": "Gemini Carbon",
            "gemini-helium": "Gemini Helium", "gemini-4-hydrogen": "Gemini Hydrogen", **_CLAUDE},
}
_EFFORT = {"low": "낮음", "medium": "보통", "high": "높음", "xhigh": "매우 높음", "max": "최대"}
_AGY_XHIGH = {"gemini-4-neon", "gemini-helium", "gemini-4-hydrogen"}


def _select(label, default, choices):
    return {"type": "select", "label": label, "default": "default",
            "options": [{"value": key, "label": name} for key, name in {"default": default, **choices}.items()]}


def features(provider):
    # FINOS keeps custom feature values by key across agent changes.
    efforts = {k: v for k, v in _EFFORT.items() if provider != "agy" or k != "max"}
    controls = {
        provider + "_model": _select("모델", "CLI 기본 모델", _MODELS[provider]),
        provider + "_effort": _select("추론 강도", "기본값", efforts),
    }
    if provider != "agy":
        controls[provider + "_fast"] = {
            "type": "toggle", "label": "Fast" if provider == "codex" else "Fast · Opus 5.5 전용",
            "default": False, "description": "사용량이나 비용이 늘어날 수 있습니다.",
        }
    return controls


@dataclass(frozen=True)
class AgentSettings:
    provider: str
    model: str = "default"
    effort: str = "default"
    fast: bool = False

    @classmethod
    def from_request(cls, provider, body):
        options = json_field(body, "workspace_options", dict, "Agent 설정을 다시 선택하세요.", default={})
        return cls(provider, options.get(provider + "_model", "default"),
                   options.get(provider + "_effort", "default"), options.get(provider + "_fast", False))

    def __post_init__(self):
        if (self.provider not in _MODELS or not isinstance(self.model, str)
                or self.model != "default" and self.model not in _MODELS[self.provider]
                or not isinstance(self.effort, str) or self.effort != "default" and self.effort not in _EFFORT
                or type(self.fast) is not bool):
            raise ValueError("모델, 추론 강도와 Fast 설정을 확인하세요.")
        if self.provider == "claude" and self.fast and self.model != "claude-opus-5-5":
            raise ValueError("Fast를 쓰려면 Claude Opus 5.5를 선택하세요. 다른 모델을 쓰려면 Fast를 끄세요.")
        if self.provider == "agy":
            if self.fast:
                raise ValueError("이 버전의 agy는 Fast를 지원하지 않습니다.")
            if self.model == "default" and self.effort != "default":
                raise ValueError("agy에서 추론 강도를 지정하려면 먼저 모델을 선택하세요.")
            if self.effort == "max" or self.effort == "xhigh" and self.model not in _AGY_XHIGH:
                raise ValueError("이 모델에서 지원하는 추론 강도를 선택하세요. ‘매우 높음’은 Neon, Helium, Hydrogen에서 쓸 수 있습니다.")

    def arguments(self, base, *, native_codex=False):
        """Keep stdin, sandbox and tool restrictions intact. Never edit CLI profiles."""
        model = [] if self.model == "default" else ["--model", self.model]
        if self.provider == "codex":
            tier = "fast" if self.fast else "default"
            if native_codex:
                effort = [] if self.effort == "default" else ["--effort", self.effort]
                return [*base[:-1], "--no-read-memories", "--web-search", "disabled",
                        *model, *effort, "--service-tier", tier, "-"]
            effort = [] if self.effort == "default" else ["-c", f'model_reasoning_effort="{self.effort}"']
            return [*base[:-1], "-c", "memories.use_memories=false", "-c", 'web_search="disabled"',
                    *model, *effort, "-c", f'service_tier="{tier}"', "-"]
        if self.provider == "claude":
            args = [*base, *model]
            pos = args.index("--settings") + 1
            args[pos] = json.dumps({**json.loads(args[pos]), "fastMode": self.fast}, separators=(",", ":"))
            if self.effort != "default":
                args.extend(["--effort", self.effort])
            return args
        if self.model == "default":
            return list(base)
        # agy 1.6.4 advertises exact model/effort pairs, including the suffix for Medium.
        level = "medium" if self.effort == "default" else self.effort
        return [*base, "--model", f"{self.model}-{level}"]

    def summary(self):
        model = _MODELS[self.provider].get(self.model, "CLI 기본 모델")
        effort = _EFFORT.get(self.effort, "기본값")
        if self.provider == "agy":
            if self.model != "default" and self.effort == "default":
                effort = "보통"
            return f"{model} · 추론 강도 {effort}"
        return f"{model} · 추론 강도 {effort} · Fast {'켜짐' if self.fast else '꺼짐'}"
