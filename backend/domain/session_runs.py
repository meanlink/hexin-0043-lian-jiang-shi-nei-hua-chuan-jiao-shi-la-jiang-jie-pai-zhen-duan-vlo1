"""Session runs ("趟") built from separately sealed pieces ("段").

A coach registers one lesson ("课") as a set of runs per group.  Each run is cut
into pieces and every piece is sealed on its own, but the run is decoded as a
single continuous waveform once all of its pieces have arrived.  Decoding the
concatenation, rather than each piece alone, keeps the run's verdicts identical
to sealing the whole run in one piece: the last stroke of a piece still finds
its catch in the following piece, and a piece cut mid-stroke no longer fails the
start/end context check.
"""

from psycopg.types.json import Jsonb

from core.errors import DomainError
from core.jobs import enqueue
from domain import selection

EARLY_CATCH = selection.EARLY_CATCH


# --------------------------------------------------------------------------
# Registration
# --------------------------------------------------------------------------

def ensure_session(conn, code, groups=()):
    conn.execute("INSERT INTO sessions(code) VALUES (%s) ON CONFLICT (code) DO NOTHING", (code,))
    for group in groups:
        conn.execute(
            "INSERT INTO session_groups(session_code,crew_code) VALUES (%s,%s) ON CONFLICT DO NOTHING",
            (code, group),
        )


def session(conn, code):
    row = conn.execute("SELECT * FROM sessions WHERE code=%s", (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Lesson session not found")
    return row


def register_piece(conn, body, actor):
    """Register one piece of a run and return the stored segment row."""
    ensure_session(conn, body.session_code, [body.crew_code])
    conn.execute(
        "INSERT INTO session_runs(session_code,crew_code,run_no,piece_count) VALUES (%s,%s,%s,%s) "
        "ON CONFLICT (session_code,crew_code,run_no) DO NOTHING",
        (body.session_code, body.crew_code, body.run_no, body.piece_count),
    )
    run = conn.execute(
        "SELECT * FROM session_runs WHERE session_code=%s AND crew_code=%s AND run_no=%s FOR UPDATE",
        (body.session_code, body.crew_code, body.run_no),
    ).fetchone()
    if run["piece_count"] != body.piece_count:
        raise DomainError(409, "The run was registered with a different number of pieces")
    if run["state"] != "open":
        raise DomainError(409, "A decoded run cannot accept another piece")
    duplicate = conn.execute(
        "SELECT 1 FROM rowing_segments WHERE run_id=%s AND piece_index=%s", (run["id"], body.piece_index),
    ).fetchone()
    if duplicate is not None:
        raise DomainError(409, "This piece of the run is already registered")
    return conn.execute(
        "INSERT INTO rowing_segments("
        "reference,crew_code,sample_count,submitted_by,session_code,run_id,run_no,piece_count,piece_index"
        ") VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
        (
            body.reference, body.crew_code, body.sample_count, actor, body.session_code, run["id"],
            body.run_no, body.piece_count, body.piece_index,
        ),
    ).fetchone()


def seal_piece(conn, segment, ticks):
    """Seal one piece; schedule the whole-run decode when the last piece lands.

    A run's pieces may carry ticks numbered from 0 within each piece or
    continuing across the run.  Offsets are rebuilt from the registered piece
    order, not the tick labels, so either convention yields the same run.
    """
    conn.execute("UPDATE rowing_segments SET state='sealed' WHERE id=%s", (segment["id"],))
    run = conn.execute(
        "SELECT * FROM session_runs WHERE id=%s FOR UPDATE", (segment["run_id"],),
    ).fetchone()
    pieces = conn.execute(
        "SELECT piece_index,state FROM rowing_segments WHERE run_id=%s ORDER BY piece_index", (run["id"],),
    ).fetchall()
    present = {row["piece_index"] for row in pieces}
    missing = [index for index in range(1, run["piece_count"] + 1) if index not in present]
    waiting = [row["piece_index"] for row in pieces if row["state"] != "sealed"]
    answer = {
        "segment_id": segment["id"], "run_id": run["id"], "run_no": run["run_no"],
        "piece_index": segment["piece_index"], "state": "sealed", "run_state": run["state"],
    }
    if missing:
        answer["missing_pieces"] = missing
        return answer
    if waiting:
        answer["waiting_for_pieces"] = waiting
        return answer
    if run["state"] == "open":
        job = enqueue(conn, "decode_session_run", {"run_id": run["id"]})
        conn.execute(
            "UPDATE session_runs SET state='decoding',job_id=%s WHERE id=%s", (job["id"], run["id"]),
        )
        conn.execute("UPDATE rowing_segments SET state='decoding' WHERE run_id=%s", (run["id"],))
        answer.update(state="decoding", run_state="decoding", job_id=job["id"])
    return answer


# --------------------------------------------------------------------------
# Reading results
# --------------------------------------------------------------------------

def _window_rows(conn, run_id):
    return conn.execute(
        "SELECT stroke_index,start_offset,end_offset,recovery_ticks,verdict "
        "FROM run_stroke_windows WHERE run_id=%s ORDER BY stroke_index", (run_id,),
    ).fetchall()


_longest_streak = selection.longest_streak


def group_result(conn, session_code, crew_code):
    """One group's runs in a session.

    Only runs that are fully collected and diagnosed count.  Runs still missing
    pieces (or unsupported) are listed as pending and excluded from both
    figures; streaks are computed within a single run.
    """
    runs = conn.execute(
        "SELECT id,run_no,state,piece_count,stroke_count FROM session_runs "
        "WHERE session_code=%s AND crew_code=%s ORDER BY run_no",
        (session_code, crew_code),
    ).fetchall()
    all_pieces = {
        run["id"]: {piece["piece_index"] for piece in conn.execute(
            "SELECT piece_index FROM rowing_segments WHERE run_id=%s", (run["id"],),
        ).fetchall()}
        for run in runs
    }
    collected, pending = [], []
    for run in runs:
        if run["state"] == "diagnosed":
            strokes = _window_rows(conn, run["id"])
            early = [row["stroke_index"] for row in strokes if row["verdict"] == EARLY_CATCH]
            collected.append({
                "run_no": run["run_no"],
                "run_index": run["run_no"],
                "state": run["state"],
                "collected": True,
                "complete": True,
                "piece_count": run["piece_count"],
                "stroke_count": run["stroke_count"],
                "early_catch_strokes": early,
                "early_catch_stroke_indices": [index - 1 for index in early],
                "longest_early_catch_streak": _longest_streak(early),
                "strokes": strokes,
            })
        else:
            present = all_pieces[run["id"]]
            pending.append({
                "run_no": run["run_no"],
                "run_index": run["run_no"],
                "state": run["state"],
                "collected": False,
                "complete": False,
                "piece_count": run["piece_count"],
                "pieces_received": len(present),
                "missing_pieces": [
                    index for index in range(1, run["piece_count"] + 1) if index not in present
                ],
            })
    return {
        "session_code": session_code,
        "crew_code": crew_code,
        "runs_with_early_catch": sum(1 for run in collected if run["early_catch_strokes"]),
        "longest_early_catch_streak": max(
            (run["longest_early_catch_streak"] for run in collected), default=0),
        "collected_runs": len(collected),
        "runs": collected,
        "pending_runs": pending,
    }


def _groups(conn, code):
    return [row["crew_code"] for row in conn.execute(
        "SELECT crew_code FROM session_groups WHERE session_code=%s ORDER BY crew_code", (code,),
    )]


def registered_groups(conn, code):
    return _groups(conn, code)


def _basis(conn, code):
    return [group_result(conn, code, group) for group in _groups(conn, code)]


def session_overview(conn, code, crew_code=None):
    session(conn, code)
    basis = _basis(conn, code)
    if crew_code is not None:
        match = next((row for row in basis if row["crew_code"] == crew_code), None)
        if match is None:
            raise DomainError(404, "Group did not row in this session")
        return {"session_code": code, "group": match, "assignment": assignment(conn, code)}
    return {"session_code": code, "groups": basis, "assignment": assignment(conn, code)}


def run_detail(conn, code, crew_code, run_no):
    session(conn, code)
    run = conn.execute(
        "SELECT id,run_no,piece_count,state,stroke_count,model_digest,block_reason,decoded_at "
        "FROM session_runs WHERE session_code=%s AND crew_code=%s AND run_no=%s",
        (code, crew_code, run_no),
    ).fetchone()
    if run is None:
        raise DomainError(404, "Session run not found")
    pieces = conn.execute(
        "SELECT id,reference,piece_index,state,sample_count,"
        "(SELECT count(*) FROM sensor_ticks t WHERE t.segment_id=s.id) AS received_ticks "
        "FROM rowing_segments s WHERE run_id=%s ORDER BY piece_index", (run["id"],),
    ).fetchall()
    run["pieces"] = pieces
    run["strokes"] = _window_rows(conn, run["id"])
    run["early_catch_strokes"] = [
        row["stroke_index"] for row in run["strokes"] if row["verdict"] == EARLY_CATCH
    ]
    return run


# --------------------------------------------------------------------------
# Roll-call: one group gets the extra practice
# --------------------------------------------------------------------------

def _render(row):
    if row is None:
        return None
    return {
        "session_code": row["session_code"],
        "group_code": row["crew_code"],
        "selected_group": row["crew_code"],
        "runs_with_early_catch": row["runs_with_early_catch"],
        "longest_early_catch_streak": row["longest_early_catch_streak"],
        "reason_code": row["reason_code"],
        "reason": row["reason"],
        "basis": row["basis"],
        "comparison": row["comparison"],
        "decided_by": row["decided_by"],
        "decided_at": row["decided_at"],
    }


def assignment(conn, code):
    return _render(conn.execute(
        "SELECT * FROM session_assignments WHERE session_code=%s", (code,),
    ).fetchone())


def roll_call(conn, code, actor):
    """Pick the more serious group once; concurrent calls keep one decision.

    The session row lock serialises concurrent roll calls and the primary key on
    ``session_assignments`` backs it up, so two coaches submitting at the same
    instant still produce a single extra-practice arrangement.  Returning the
    stored row preserves the original basis and reason even after a late record
    changes the live figures.
    """
    session(conn, code)
    conn.execute("SELECT 1 FROM sessions WHERE code=%s FOR UPDATE", (code,))
    existing = assignment(conn, code)
    if existing is not None:
        return existing
    basis = _basis(conn, code)
    chosen, reason_code = selection.choose(basis)
    target = next((row for row in basis if row["crew_code"] == chosen), None)
    conn.execute(
        "INSERT INTO session_assignments("
        "session_code,crew_code,runs_with_early_catch,longest_early_catch_streak,"
        "basis,comparison,reason_code,reason,decided_by"
        ") VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (session_code) DO NOTHING",
        (
            code, chosen, target["runs_with_early_catch"] if target else 0,
            target["longest_early_catch_streak"] if target else 0,
            Jsonb(basis),
            Jsonb(selection.compare(basis)),
            reason_code, selection.describe(basis, chosen, reason_code), actor,
        ),
    )
    return assignment(conn, code)
