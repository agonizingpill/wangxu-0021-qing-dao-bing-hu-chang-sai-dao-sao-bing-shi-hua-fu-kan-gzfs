"""One pre-start control throw per patch: clear the stone or the ice, never both."""
from typing import Literal

from pydantic import BaseModel

from core.errors import DomainError
from core.jobs import enqueue
from domain import patch_geometry, reference_book, sheets, trajectory_dtw, trial_throws


class ControlOrder(BaseModel):
    subject: Literal["stone", "ice"]
    stone_id: sheets.Code


class ControlRecord(BaseModel):
    tag: sheets.Code
    lane_cm: sheets.Coordinate
    from_cm: sheets.Coordinate
    to_cm: sheets.Coordinate
    speed_ms: sheets.SpeedTrace


def _failed_round(conn, draw, patch):
    rows = trial_throws.results(conn, draw["code"], patch["patch_ref"], patch["current_round"])
    if any(row["passed"] is None for row in rows):
        raise DomainError(409, "Wait until all current-round comparisons have finished")
    if not any(row["passed"] is False for row in rows):
        raise DomainError(409, "A control throw requires a failed comparison from the current round")


def _check_stone_eligible(conn, draw, patch, stone_id):
    suspect = conn.execute(
        "SELECT 1 FROM clearance_throws t JOIN throw_comparisons c ON c.throw_tag=t.tag "
        "WHERE t.draw_code=%s AND t.patch_ref=%s AND t.round_number=%s AND t.stone_id=%s AND NOT c.passed",
        (draw["code"], patch["patch_ref"], patch["current_round"], stone_id),
    ).fetchone()
    if suspect is None:
        raise DomainError(409, "A stone check repeats the original stone that failed the current round")


def _check_ice_eligible(conn, draw, patch, stone_id):
    verified = conn.execute(
        "SELECT 1 FROM clearance_throws t JOIN throw_comparisons c ON c.throw_tag=t.tag "
        "WHERE t.draw_code=%s AND t.stone_id=%s AND c.passed AND NOT EXISTS ("
        "SELECT 1 FROM clearance_throws f JOIN throw_comparisons fc ON fc.throw_tag=f.tag "
        "WHERE f.draw_code=%s AND f.patch_ref=%s AND f.round_number=%s AND f.stone_id=%s AND NOT fc.passed)",
        (draw["code"], stone_id, draw["code"], patch["patch_ref"], patch["current_round"], stone_id),
    ).fetchone()
    if verified is None:
        raise DomainError(409, "An ice check needs a verified stone from the same set")


def dispatch(conn, draw, patch_ref, data, actor):
    patch = patch_geometry.get(conn, draw["code"], patch_ref)
    if patch["accepted_by"]:
        raise DomainError(409, "Sweep patch already has accepted throws")
    _failed_round(conn, draw, patch)
    if data.subject == "stone":
        _check_stone_eligible(conn, draw, patch, data.stone_id)
    else:
        _check_ice_eligible(conn, draw, patch, data.stone_id)
    return conn.execute(
        "INSERT INTO control_orders(draw_code,patch_ref,subject,stone_id,ice_round,requested_by) "
        "VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
        (draw["code"], patch_ref, data.subject, data.stone_id, patch["current_round"], actor),
    ).fetchone()


def _require_clean_path(conn, draw, sheet, data):
    if not 0 <= data.from_cm < data.to_cm <= sheet["length_cm"]:
        raise DomainError(409, "Clean-ice control path must stay inside the sheet")
    suspect = conn.execute(
        "SELECT 1 FROM repair_patches WHERE draw_code=%s AND accepted_by IS NULL "
        "AND from_cm<%s AND to_cm>%s AND left_cm<=%s AND right_cm>=%s LIMIT 1",
        (draw["code"], data.to_cm, data.from_cm, data.lane_cm, data.lane_cm),
    ).fetchone()
    if suspect:
        raise DomainError(409, "Stone check must run on clean ice outside every open sweep patch")


def record(conn, draw, patch_ref, data):
    patch = patch_geometry.get(conn, draw["code"], patch_ref)
    if patch["accepted_by"]:
        raise DomainError(409, "Sweep patch already has accepted throws")
    order = conn.execute(
        "SELECT * FROM control_orders WHERE draw_code=%s AND patch_ref=%s", (draw["code"], patch_ref)
    ).fetchone()
    if order is None:
        raise DomainError(404, "Control throw has not been dispatched")
    if order["tag"] is not None:
        raise DomainError(409, "Control throw already recorded")
    reference_book.validate_trace(data.speed_ms)
    if len([r for r in reference_book.for_draw(conn, draw) if abs(len(r["speed_ms"]) - len(data.speed_ms)) <= 3]) < 4:
        raise DomainError(409, "Four matched clean-ice reference traces are required for this set and cadence")
    sheet = sheets.get_sheet(conn, draw["sheet"])
    if order["subject"] == "stone":
        _require_clean_path(conn, draw, sheet, data)
    else:
        patch_geometry.crossed_side(sheet, patch, data.from_cm, data.to_cm, data.lane_cm)
    order = conn.execute(
        "UPDATE control_orders SET tag=%s,lane_cm=%s,from_cm=%s,to_cm=%s,speed_ms=%s,recorded_at=now() "
        "WHERE draw_code=%s AND patch_ref=%s RETURNING *",
        (data.tag, data.lane_cm, data.from_cm, data.to_cm, data.speed_ms, draw["code"], patch_ref),
    ).fetchone()
    job = enqueue(conn, "compare_control_throw", {"draw_code": draw["code"], "patch_ref": patch_ref})
    return {"order": order, "job": job}


def run_assessment(conn, draw_code, patch_ref):
    order = conn.execute(
        "SELECT * FROM control_orders WHERE draw_code=%s AND patch_ref=%s", (draw_code, patch_ref)
    ).fetchone()
    if order is None or order["tag"] is None:
        raise DomainError(404, "Recorded control throw not found")
    draw = sheets.get_draw(conn, draw_code, change=True)
    result = trajectory_dtw.compare(order["speed_ms"], reference_book.for_draw(conn, draw))
    return conn.execute(
        "INSERT INTO control_assessments(draw_code,patch_ref,subject,passed,best_reference,distance,pass_limit,"
        "samples,training_digest) VALUES (%(draw_code)s,%(patch_ref)s,%(subject)s,%(passed)s,%(best_reference)s,"
        "%(distance)s,%(pass_limit)s,%(samples)s,%(training_digest)s) RETURNING *",
        {"draw_code": draw_code, "patch_ref": patch_ref, "subject": order["subject"], **result},
    ).fetchone()


def status(conn, code, patch_ref):
    patch_geometry.get(conn, code, patch_ref)
    order = conn.execute(
        "SELECT * FROM control_orders WHERE draw_code=%s AND patch_ref=%s", (code, patch_ref)
    ).fetchone()
    if order is None:
        raise DomainError(404, "Control throw has not been dispatched")
    assessment = conn.execute(
        "SELECT * FROM control_assessments WHERE draw_code=%s AND patch_ref=%s", (code, patch_ref)
    ).fetchone()
    verdicts = {subject: {"state": "pending"} for subject in ("stone", "ice")}
    if assessment:
        verdicts[assessment["subject"]] = {
            "state": "checked",
            "passed": assessment["passed"],
            "distance": assessment["distance"],
            "pass_limit": assessment["pass_limit"],
            "best_reference": assessment["best_reference"],
        }
    return {"order": order, "assessment": assessment, "verdicts": verdicts}
