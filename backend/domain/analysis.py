from psycopg.types.json import Jsonb

from domain import reference, store, strokes, training, viterbi


def _context(conn):
    states, cycles = reference.calibration(conn)
    if len(cycles) < 16 or len(states) != 5:
        return None
    return states, cycles, training.learn(cycles, states)


def run(conn, segment_id):
    """Decode a standalone segment (no lesson), kept for the original workflow."""
    current = store.segment(conn, segment_id, lock=True)
    if current["state"] != "decoding":
        return {"segment_id": segment_id, "state": current["state"], "processed": False}
    group = store.group(conn, current["crew_code"])
    observations = store.samples(conn, segment_id)
    context = _context(conn)
    if context is None:
        return block(conn, segment_id, "labelled_waveforms_missing")
    states, cycles, (initial, transitions, emissions, digest) = context
    path, score = viterbi.decode(observations, states, initial, transitions, emissions)
    windows = strokes.inspect(path, group["recovery_ticks"])
    if path[0] != "approach" or path[-1] != "recovery" or len(windows) < 2:
        return block(conn, segment_id, "window_lacks_complete_start_or_end_context")
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO decoded_ticks(segment_id,tick,phase) VALUES (%s,%s,%s)",
            [(segment_id, sample["tick"], phase) for sample, phase in zip(observations, path, strict=True)],
        )
        cursor.executemany(
            "INSERT INTO stroke_windows(segment_id,start_tick,end_tick,recovery_ticks,verdict) VALUES (%s,%s,%s,%s,%s)",
            [(segment_id, *window) for window in windows],
        )
    conn.execute(
        "UPDATE rowing_segments SET state='diagnosed',model_digest=%s,model_score=%s WHERE id=%s",
        (digest, score, segment_id),
    )
    return {
        "segment_id": segment_id, "state": "diagnosed", "method": "Discrete HMM + Viterbi", "reference_cycles": len(cycles),
        "model_digest": digest, "log_likelihood": score, "phase_path": path, "verdicts": [row[-1] for row in windows],
    }


def block(conn, segment_id, reason):
    conn.execute(
        "UPDATE rowing_segments SET state='unsupported',block_reason=%s WHERE id=%s", (reason, segment_id),
    )
    return {"segment_id": segment_id, "state": "unsupported", "reason": reason}


def _pieces(conn, run_id):
    return conn.execute(
        "SELECT id,sample_count FROM rowing_segments WHERE run_id=%s ORDER BY piece_index",
        (run_id,),
    ).fetchall()


def _piece_samples(conn, segment_id):
    """A piece's samples in arrival order.

    Ticks may be numbered from 0 within each piece or continue across the run.
    Offsets are rebuilt from the registered piece order, so only the order
    matters here, not the tick labels.
    """
    return conn.execute(
        "SELECT tick,load_value,slide_value FROM sensor_ticks WHERE segment_id=%s ORDER BY tick",
        (segment_id,),
    ).fetchall()


def run_decode(conn, run_id):
    """Decode every piece of a run as one continuous waveform.

    Judging a piece in isolation caused both reported faults: the last stroke
    of a piece looked complete because its catch lies in the next piece, and a
    piece cut through the middle of a stroke failed the start/end context
    check.  Concatenating the pieces before decoding makes the run's verdicts
    exactly those of the run sealed as a single piece.
    """
    current = conn.execute(
        "SELECT * FROM session_runs WHERE id=%s FOR UPDATE", (run_id,),
    ).fetchone()
    if current is None:
        return {"run_id": run_id, "state": "missing", "processed": False}
    if current["state"] != "decoding":
        return {"run_id": run_id, "state": current["state"], "processed": False}
    pieces = _pieces(conn, run_id)
    group = store.group(conn, current["crew_code"])
    context = _context(conn)
    if context is None:
        return _block_run(conn, run_id, "labelled_waveforms_missing")

    observations, offsets = [], []
    offset = 0
    for piece in pieces:
        samples = _piece_samples(conn, piece["id"])
        if len(samples) != piece["sample_count"]:
            return _block_run(conn, run_id, "piece_ticks_incomplete")
        observations.extend(samples)
        offsets.append(offset)
        offset += piece["sample_count"]
    if len(observations) < 12:
        return _block_run(conn, run_id, "run_too_short")

    states, cycles, (initial, transitions, emissions, digest) = context
    path, score = viterbi.decode(observations, states, initial, transitions, emissions)
    windows = strokes.inspect(path, group["recovery_ticks"])
    if path[0] != "approach" or path[-1] != "recovery" or len(windows) < 2:
        return _block_run(conn, run_id, "window_lacks_complete_start_or_end_context")

    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO run_stroke_windows("
            "run_id,stroke_index,start_offset,end_offset,recovery_ticks,verdict"
            ") VALUES (%s,%s,%s,%s,%s,%s)",
            [(run_id, index, *window) for index, window in enumerate(windows, start=1)],
        )
    conn.execute(
        "UPDATE session_runs SET state='diagnosed',model_digest=%s,model_score=%s,"
        "phase_path=%s,stroke_count=%s,decoded_at=now() WHERE id=%s",
        (digest, score, Jsonb(path), len(windows), run_id),
    )
    conn.execute(
        "UPDATE rowing_segments SET state='diagnosed',model_digest=%s,model_score=%s WHERE run_id=%s",
        (digest, score, run_id),
    )
    return {
        "run_id": run_id, "state": "diagnosed", "method": "Discrete HMM + Viterbi",
        "reference_cycles": len(cycles), "model_digest": digest, "log_likelihood": score,
        "piece_offsets": offsets, "phase_path": path, "verdicts": [row[-1] for row in windows],
    }


def _block_run(conn, run_id, reason):
    conn.execute(
        "UPDATE session_runs SET state='unsupported',block_reason=%s,decoded_at=now() WHERE id=%s",
        (reason, run_id),
    )
    conn.execute(
        "UPDATE rowing_segments SET state='unsupported',block_reason=%s WHERE run_id=%s",
        (reason, run_id),
    )
    return {"run_id": run_id, "state": "unsupported", "reason": reason}
