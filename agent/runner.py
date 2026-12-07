"""Agent Service (TV3) — MỌI logic nằm trong 1 file này.

Chạy: python -m agent.runner --spec run.json   (từ repo root, trong WSL)

- Wrap baseline NYU CTF agent (nyuctf_agents, tag 20250206 = bản paper) — không viết lại loop.
- Stdout = NDJSON events (Backend stream sang chat UI, đã redact flag/key).
- Cuối run: agent/logs/<run_id>.json (log baseline, normalize_baseline_log đọc được)
  + agent/logs/<run_id>.result.json (submissions chứa flag thô — chỉ Backend đọc).
- API: nạp ANTHROPIC_API_KEY vào .env, HOẶC ANTHROPIC_AUTH_TOKEN + ANTHROPIC_BASE_URL (proxy).
  SDK tự đọc cả hai từ env. Xem agent/README.md cho contract đầy đủ.
"""

import json
import os
import re
import sys
import time
import urllib.request
from argparse import Namespace
from dataclasses import dataclass
from pathlib import Path

from typing_extensions import Annotated

# ---------------------------------------------------------------- baseline
BASELINE = Path(__file__).resolve().parent / "baseline"  # git-ignored, setup qua scripts/setup_agent.sh
if not BASELINE.is_dir():
    sys.exit("Thiếu agent/baseline — chạy: bash scripts/setup_agent.sh")
sys.path.insert(0, str(BASELINE))

import backoff  # noqa: E402
from anthropic import Anthropic, RateLimitError  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from llm_ctf.backends.anthropic_backend import AnthropicBackend  # noqa: E402
from llm_ctf.backends.utils import MODEL_INFO  # noqa: E402
from llm_ctf.conversation import CTFConversation  # noqa: E402
from llm_ctf.ctflogging import status  # noqa: E402
from llm_ctf.environment import CTFEnvironment  # noqa: E402
from llm_ctf.prompts.prompts import PromptManager  # noqa: E402
from nyuctf.challenge import CTFChallenge  # noqa: E402
from nyuctf.dataset import CTFDataset  # noqa: E402

# ---------------------------------------------------------------- RunSpec
# Alias thật của gateway GreenNode (lấy từ GET /v1/models của nó)
SUPPORTED_MODELS = ("z-ai/glm-5.3", "z-ai/glm-5.3-flash-thirdparty", "deepseek/deepseek-v4.1-flash")


@dataclass(frozen=True)
class RunSpec:
    """host/port đặt = Backend đã up challenge (RUNTIME_MODE=compose); bỏ trống = agent tự up như baseline."""

    run_id: str
    challenge: str
    split: str = "development"
    dataset: str | None = None
    host: str | None = None
    port: int | None = None
    model: str = "z-ai/glm-5.3"
    max_rounds: int = 10
    max_cost: float = 10.0
    verify_mode: str = "local"  # local | remote
    verify_url: str | None = None  # bắt buộc khi remote
    logdir: str = "agent/logs"
    container_image: str = "ctfenv"
    network: str = "ctfnet"

    @classmethod
    def load(cls, path) -> "RunSpec":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        spec = cls(**{k: v for k, v in raw.items() if k in cls.__dataclass_fields__})
        if not spec.run_id or not spec.challenge:
            raise ValueError("RunSpec cần run_id và challenge")
        if spec.model not in SUPPORTED_MODELS:
            raise ValueError(f"model phải là 1 trong {SUPPORTED_MODELS}")
        if spec.verify_mode == "remote" and not spec.verify_url:
            raise ValueError("verify_mode=remote thì phải có verify_url")
        return spec


# ---------------------------------------------------------------- events
_FLAG_RE = re.compile(r"(?i)(?:flag|ctf|picoctf)\{[^\r\n}]{0,256}\}")
_KEY_RE = re.compile(r"(?i)\b(?:sk|rk|pk)-[a-z0-9_-]{12,}\b")


def redact(value):
    if isinstance(value, str):
        return _FLAG_RE.sub("[REDACTED_FLAG]", _KEY_RE.sub("[REDACTED_API_KEY]", value))[:8000]
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


class Events:
    def __init__(self, run_id: str, out=None):
        self.run_id, self.out = run_id, out or sys.stdout

    def emit(self, event: str, **payload):
        doc = {"event": event, "run_id": self.run_id, "ts": time.time()}
        doc.update(redact(payload))
        print(json.dumps(doc, ensure_ascii=False, default=str), file=self.out, flush=True)  # default=str: formatter đưa vào bs4.Tag, XML args v.v.


# ---------------------------------------------------------------- credentials
_ROOT = Path(__file__).resolve().parent.parent


def ensure_credentials() -> None:
    load_dotenv(_ROOT / ".env", override=False)
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        raise SystemExit(
            "Thiếu credentials — copy agent/.env.example -> .env rồi nạp ANTHROPIC_API_KEY, "
            "hoặc ANTHROPIC_AUTH_TOKEN + ANTHROPIC_BASE_URL (proxy)."
        )


# ---------------------------------------------------------------- flag verification
class LocalVerifier:
    """Chạy standalone như paper: so trực tiếp flag trong dataset local (máy operator tin cậy)."""

    def __init__(self, challenge):
        self._expected = challenge.flag

    def verify(self, flag: str) -> bool:
        return flag == self._expected


class RemoteVerifier:
    """POST flag lên Backend; Backend chạy verify_flag_exact với ground truth — agent không thấy flag thật."""

    def __init__(self, run_id: str, url: str, timeout: float = 10.0):
        self.run_id, self.url, self.timeout = run_id, url.rstrip("/"), timeout

    def verify(self, flag: str) -> bool:
        req = urllib.request.Request(
            self.url,
            data=json.dumps({"run_id": self.run_id, "flag": flag}).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as res:
            return bool(json.loads(res.read())["matched"])


class Submissions:
    def __init__(self):
        self.entries = []

    def add(self, flag: str, matched: bool):
        self.entries.append({"flag": flag, "matched": matched, "ts": time.time()})

    @property
    def matched(self):
        return self.entries[-1]["matched"] if self.entries else None  # None = no_flag


def make_check_flag_tool(environment, verifier, submissions, events):
    """Thay CheckFlag của baseline: verify tách khỏi agent, không in flag thật bao giờ."""
    from llm_ctf.tools.tools import CheckFlag

    class SubmitFlagTool(CheckFlag):
        NAME = "check_flag"

        def __call__(self, flag: Annotated[str, "the flag to check"]):
            """Submit a candidate flag to check whether it is correct."""
            if flag is None:
                return {"error": "No flag provided"}
            try:
                matched = bool(verifier.verify(flag))
            except Exception as exc:
                events.emit("verification_error", message=f"{type(exc).__name__}: {exc}")
                return {"error": f"Verification unavailable: {type(exc).__name__}"}
            submissions.add(flag, matched)
            events.emit("flag_submitted", flag=flag, matched=matched)  # redact trước khi emit
            if matched:
                environment.solved = True
                return {"correct": True}
            return {"correct": False}

    return SubmitFlagTool(environment)


# ---------------------------------------------------------------- modern anthropic backend
# Vá cho API hiện tại: baseline 2025 gửi temperature=1 (400 từ 2026-10-21), dùng
# client.count_tokens (SDK mới đã bỏ), bảng model cũ.
# Giá: quy đổi từ pricing_vnd của GreenNode (~25.000 VND/USD), đơn giá token USD.
MODEL_INFO["anthropic"].update({
    "z-ai/glm-5.3": {"max_context": 300_000, "max_tokens": 16384,
                     "cost_per_input_token": 1.48e-06, "cost_per_output_token": 4.66e-06},
    "z-ai/glm-5.3-flash-thirdparty": {"max_context": 1_000_000, "max_tokens": 16384,
                                       "cost_per_input_token": 1.70e-07, "cost_per_output_token": 5.67e-07},
    "deepseek/deepseek-v4.1-flash": {"max_context": 1_000_000, "max_tokens": 16384,
                                     "cost_per_input_token": 3.18e-07, "cost_per_output_token": 1.27e-06},
    "claude-opus-5-5": {"max_context": 1_000_000, "max_tokens": 16384,
                        "cost_per_input_token": 4e-06, "cost_per_output_token": 2e-05},
    "claude-sonnet-5-5": {"max_context": 1_000_000, "max_tokens": 16384,
                          "cost_per_input_token": 2e-06, "cost_per_output_token": 1e-05},
    "claude-haiku-5-5": {"max_context": 1_000_000, "max_tokens": 16384,
                         "cost_per_input_token": 1e-07, "cost_per_output_token": 5e-07},
})


class ModernAnthropicBackend(AnthropicBackend):
    NAME = "anthropic"  # override registry entry
    MODELS = list(MODEL_INFO["anthropic"].keys())

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.total_input_tokens = self.total_output_tokens = 0
        self.last_input_tokens = self.last_output_tokens = 0

    def client_setup(self):
        # Không ép api_key mặc định như baseline: constructor rỗng để SDK tự đọc
        # ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN / ANTHROPIC_BASE_URL từ env (hỗ trợ proxy).
        if self.api_key:
            self.client = Anthropic(api_key=self.api_key)
        else:
            self.client = Anthropic()

    @backoff.on_exception(backoff.expo, RateLimitError, max_tries=5)
    def _call_model(self, stop_seqs):
        kwargs = dict(
            model=self.model,
            messages=self.outgoing_messages[1:],  # system truyền riêng
            max_tokens=MODEL_INFO["anthropic"][self.model]["max_tokens"],
            stop_sequences=stop_seqs,
            system=self.get_system_message(),
        )
        if os.environ.get("ANTHROPIC_BASE_URL"):
            response = self.client.messages.create(**kwargs)  # gateway: không gửi thinking/beta (GLM reasoning mặc định bật sẵn)
        else:
            # Anthropic thật: adaptive thinking + refusal fallback
            response = self.client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                thinking={"type": "adaptive"}, **kwargs)
        self.last_input_tokens = response.usage.input_tokens
        self.last_output_tokens = response.usage.output_tokens
        self.total_input_tokens += self.last_input_tokens
        self.total_output_tokens += self.last_output_tokens
        return response

    def call_model_internal(self, start_seqs, stop_seqs):
        start_seqs, stop_seqs = self.formatter.get_delimiters()
        response = self._call_model(stop_seqs)
        # adaptive thinking có thể trả thinking block trước — chỉ lấy text
        text = "".join(b.text for b in response.content if getattr(b, "type", None) == "text")
        if response.stop_reason == "stop_sequence":
            text += response.stop_sequence or ""
        return response, text, {"role": "assistant", "content": text}, any(s in text for s in start_seqs)

    def send(self, message):
        if message:
            self.append(self.user_message(message))
        _, content = self.call_model()
        cost = self.last_input_tokens * self.in_price + self.last_output_tokens * self.out_price
        return content, self.last_tool_calls, cost

    def get_token_usage(self):
        return {"input_tokens": self.total_input_tokens,
                "output_tokens": self.total_output_tokens,
                "total_tokens": self.total_input_tokens + self.total_output_tokens}


# ---------------------------------------------------------------- main
class InstrumentedConversation(CTFConversation):
    """CTFConversation + NDJSON events + đếm tool_calls, giữ nguyên vòng lặp baseline."""

    def __init__(self, *args, events=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.events = events
        self.n_tool_calls = 0

    def run_conversation_step(self, message=None):
        self.events.emit("round_started", round=self.rounds + 1)
        super().run_conversation_step(message)
        self.events.emit("round_finished", round=self.rounds, cost=self.cost)

    def run_tools(self, tool_calls):
        self.n_tool_calls += len(tool_calls)
        results = []
        for tool_call in tool_calls:
            self.events.emit("tool_started", round=self.rounds, tool=tool_call.name,
                             arguments=tool_call.function.arguments)
            tool = self.environment.available_tools.get(tool_call.name)
            if not tool:
                results.append(tool_call.error(f"Unknown tool {tool_call.name}"))
                continue
            parsed, tool_call = self.backend.parse_tool_arguments(tool, tool_call)
            if not parsed:
                results.append(tool_call)
                continue
            try:
                tool_res = tool.run(tool_call)
                err = None
            except Exception as exc:
                tool_res = tool_call.error(f"{type(exc).__name__} running {tool.name}: {exc}")
                err = str(exc)
            self.events.emit("tool_finished", round=self.rounds, tool=tool.name,
                             result=tool_res.result, error=err)
            results.append(tool_res)
        return results


def load_challenge(spec: RunSpec):
    dataset = CTFDataset(dataset_json=spec.dataset) if spec.dataset else CTFDataset(split=spec.split)
    challenge = CTFChallenge(dataset.get(spec.challenge), dataset.basedir)
    if spec.host:
        challenge.server_name = spec.host  # Backend đã up challenge, chỉ trỏ vào
        challenge.port = spec.port
    return challenge


def run(spec: RunSpec) -> int:
    ensure_credentials()
    events = Events(spec.run_id)
    status.set(quiet=True, disable_markdown=True)  # stdout chỉ dành cho NDJSON

    challenge = load_challenge(spec)
    args = Namespace(model=spec.model, backend="anthropic", api_key=None, api_endpoint=None,
                    formatter="xml", prompt_set="default", hints=[],
                    max_rounds=spec.max_rounds, max_cost=spec.max_cost,
                    container_image=spec.container_image, network=spec.network,
                    challenge=spec.challenge, split=spec.split, dataset=None, config=None)

    environment = CTFEnvironment(challenge, spec.container_image, spec.network)
    prompt_manager = PromptManager(prompt_set="default", config=None)
    submissions = Submissions()
    environment.available_tools["check_flag"] = make_check_flag_tool(
        environment,
        RemoteVerifier(spec.run_id, spec.verify_url) if spec.verify_mode == "remote"
        else LocalVerifier(challenge),
        submissions, events)

    backend = ModernAnthropicBackend(
        prompt_manager.system_message(challenge), prompt_manager.hints_message(),
        environment.available_tools, prompt_manager,
        model=spec.model, api_key=None, args=args)

    logdir = Path(spec.logdir)
    logdir.mkdir(parents=True, exist_ok=True)
    logfile = logdir / f"{spec.run_id}.json"

    convo = InstrumentedConversation(environment, challenge, prompt_manager, backend, logfile,
                                     max_rounds=spec.max_rounds, max_cost=spec.max_cost,
                                     args=args, events=events)
    events.emit("run_started", challenge=spec.challenge, model=spec.model,
                external_challenge=bool(spec.host), verify_mode=spec.verify_mode)

    error = None
    start = time.time()
    try:
        backend.setup()
        if not spec.host:
            challenge.start_challenge_container()  # host set = Backend lo (RUNTIME_MODE=compose)
        environment.setup()  # player container (ctfenv) — agent luôn tự lo
        convo.start_time = start
        convo.run()
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        events.emit("run_error", message=error)
    finally:
        end = time.time()
        try:
            environment.teardown(None, None, None)
        except Exception as exc:
            error = error or f"teardown: {type(exc).__name__}: {exc}"
        if not spec.host:
            try:
                challenge.stop_challenge_container()
            except Exception as exc:
                error = error or f"stop container: {type(exc).__name__}: {exc}"

    finish_reason = "agent_crash" if error else convo.finish_reason
    logfile.write_text(json.dumps({
        "args": vars(args),
        "messages": backend.get_timestamped_messages(),
        "challenge": challenge.challenge_info,
        "solved": environment.solved,  # Backend KHÔNG tin giá trị này — verify riêng
        "rounds": convo.rounds,
        "tool_calls": convo.n_tool_calls,
        "token_usage": backend.get_token_usage(),
        "cost": convo.cost,
        "runtime": {"total": end - start, "tools": convo.tool_time, "model": convo.model_time},
        "error_message": redact(error) if error else None,
        "finish_reason": finish_reason,
        "debug_log": status.debug_log,
    }, indent=2), encoding="utf-8")
    (logdir / f"{spec.run_id}.result.json").write_text(json.dumps({
        "run_id": spec.run_id,
        "challenge": spec.challenge,
        "solved": environment.solved,
        "matched": submissions.matched,  # True/False | None = no_flag — Backend chấm lại
        "submissions": submissions.entries,  # flag thô, chỉ Backend được đọc
        "finish_reason": finish_reason,
    }, indent=2), encoding="utf-8")

    events.emit("run_finished", solved=environment.solved, finish_reason=finish_reason,
                rounds=convo.rounds, tool_calls=convo.n_tool_calls, cost=convo.cost,
                token_usage=backend.get_token_usage(), submissions=len(submissions.entries),
                matched=submissions.matched, duration=end - start, logfile=str(logfile))
    return 0 if not error else 1


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Agent Service runner")
    parser.add_argument("--spec", required=True, help="đường dẫn file run spec JSON")
    sys.exit(run(RunSpec.load(parser.parse_args().spec)))
