from core.errors import DomainError
from core.jobs import enqueue
from domain import session_runs
from domain import store
from domain.contracts import PieceIn, SegmentIn, TicksIn


def open_segment(conn, body: SegmentIn, actor):
    store.group(conn, body.crew_code)
    if body.session_code is not None:
        return session_runs.register_piece(conn, body, actor)
    return conn.execute(
        "INSERT INTO rowing_segments(reference,crew_code,sample_count,submitted_by) "
        "VALUES (%s,%s,%s,%s) RETURNING *", (body.reference, body.crew_code, body.sample_count, actor),
    ).fetchone()


def open_piece(conn, session_code, crew_code, run_no, body: PieceIn, actor):
    store.group(conn, crew_code)
    return session_runs.register_piece(
        conn,
        SegmentIn(
            reference=body.reference,
            crew_code=crew_code,
            sample_count=body.sample_count,
            session_code=session_code,
            run_no=run_no,
            piece_count=body.piece_count,
            piece_index=body.piece_index,
        ),
        actor,
    )


def append(conn, segment, body: TicksIn):
    if segment["state"] != "open":
        raise DomainError(409, "A sealed segment retains its original waveform")
    # A standalone segment owns ticks 0..sample_count-1.  A piece of a run may
    # use either per-piece offsets or offsets continuing the run's numbering, so
    # only the exercise window is enforced here; `seal` checks completeness.
    if segment["run_id"] is None and any(row.tick >= segment["sample_count"] for row in body.samples):
        raise DomainError(409, "A tick lies outside the declared exercise window")
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO sensor_ticks(segment_id,tick,load_value,slide_value) VALUES (%s,%s,%s,%s)",
            [(segment["id"], row.tick, row.load_value, row.slide_value) for row in body.samples],
        )
    return {"segment_id": segment["id"], "recorded": len(body.samples)}


def _missing_detail(segment, ticks):
    if segment["run_id"] is not None:
        if ticks and ticks != list(range(min(ticks), max(ticks) + 1)):
            return "Piece ticks must be contiguous"
        if len(ticks) != segment["sample_count"]:
            return f"Piece has {len(ticks)} of {segment['sample_count']} sensor ticks"
        return None
    missing = sorted(set(range(segment["sample_count"])) - set(ticks))
    if missing:
        return f"Segment has missing sensor ticks: {', '.join(map(str, missing))}"
    return None


def seal(conn, segment):
    if segment["state"] != "open":
        raise DomainError(409, "Only an open segment can be sealed")
    ticks = [row["tick"] for row in store.samples(conn, segment["id"])]
    problem = _missing_detail(segment, ticks)
    if problem is not None:
        raise DomainError(409, problem)
    if segment["run_id"] is not None:
        return session_runs.seal_piece(conn, segment, ticks)
    job = enqueue(conn, "decode_synthetic_rowing", {"segment_id": segment["id"]})
    conn.execute(
        "UPDATE rowing_segments SET state='decoding',job_id=%s WHERE id=%s", (job["id"], segment["id"]),
    )
    return {"segment_id": segment["id"], "state": "decoding", "job_id": job["id"]}
