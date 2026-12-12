from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import capture, session_runs
from domain.contracts import PieceIn, SessionIn

router = APIRouter(prefix="/sessions", tags=["Lesson sessions"])
alias_router = APIRouter(prefix="/lessons", tags=["Lesson sessions"], include_in_schema=False)


@router.post("", status_code=201)
def create(body: SessionIn, _user=Depends(allow("operator"))):
    with transaction() as conn:
        session_runs.ensure_session(conn, body.code, body.groups)
        row = session_runs.session(conn, body.code)
        return {
            "session_code": row["code"],
            "lesson_code": row["code"],
            "groups": session_runs.registered_groups(conn, body.code),
            "created_at": row["created_at"],
        }


@router.post("/{code}/groups/{crew_code}/runs/{run_no}/pieces", status_code=201)
def register_piece(
    code: str, crew_code: str, run_no: int, body: PieceIn,
    user=Depends(allow("operator")),
):
    """Register one piece of a run without repeating the session and run numbers."""
    with transaction() as conn:
        session_runs.session(conn, code)
        return capture.open_piece(conn, code, crew_code, run_no, body, user["id"])


@router.get("/{code}")
def detail(code: str, crew_code: str | None = None, group_code: str | None = None,
           _user=Depends(allow())):
    """Whole session, or one group's runs with ``?crew_code=``."""
    with transaction() as conn:
        return session_runs.session_overview(conn, code, crew_code or group_code)


@router.get("/{code}/groups/{crew_code}")
def group(code: str, crew_code: str, _user=Depends(allow())):
    """This session's early-catch strokes for one group's collected runs."""
    with transaction() as conn:
        return session_runs.session_overview(conn, code, crew_code)


@router.get("/{code}/runs/{crew_code}/{run_no}")
def run(code: str, crew_code: str, run_no: int, _user=Depends(allow())):
    with transaction() as conn:
        return session_runs.run_detail(conn, code, crew_code, run_no)


@router.post("/{code}/roll-call", status_code=201)
def roll_call(code: str, user=Depends(allow("operator", "admin"))):
    """Pick at most one group for extra practice; repeated calls keep the first."""
    with transaction() as conn:
        return session_runs.roll_call(conn, code, user["id"])


# The same three read paths are reachable under "/lessons/{code}" so a coach who
# thinks of the slot as a lesson does not have to guess the session prefix.
alias_router.add_api_route("/{code}", detail, methods=["GET"])
alias_router.add_api_route("/{code}/groups/{crew_code}", group, methods=["GET"])
alias_router.add_api_route("/{code}/runs/{crew_code}/{run_no}", run, methods=["GET"])
alias_router.add_api_route("/{code}/roll-call", roll_call, methods=["POST"], status_code=201)