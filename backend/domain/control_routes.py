"""Dispatch the single pre-start control throw for a patch and read its verdict."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import control_trials, sheets

router = APIRouter(prefix="/draws/{code}/patches/{patch}/control", tags=["Control diagnostic throw"])


@router.post("/orders", status_code=201)
def dispatch(code: sheets.Code, patch: sheets.Code, data: control_trials.ControlOrder,
             user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return control_trials.dispatch(conn, sheets.get_draw(conn, code, change=True), patch, data,
                                       user["username"])


@router.post("/record", status_code=202)
def record(code: sheets.Code, patch: sheets.Code, data: control_trials.ControlRecord,
           _user=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return control_trials.record(conn, sheets.get_draw(conn, code, change=True), patch, data)


@router.get("")
def view(code: sheets.Code, patch: sheets.Code, _user=Depends(allow())):
    with transaction() as conn:
        sheets.get_draw(conn, code)
        return control_trials.status(conn, code, patch)
