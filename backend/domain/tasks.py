"""Worker dispatch for path-bound instrumented throws."""
from core.errors import DomainError
from domain.control_trials import run_assessment
from domain.trial_throws import run_comparison


def run(conn, kind, payload):
    if kind == "compare_curling_throw":
        return run_comparison(conn, payload["tag"])
    if kind == "compare_control_throw":
        return run_assessment(conn, payload["draw_code"], payload["patch_ref"])
    raise DomainError(422, "Unknown ice-check worker task")
