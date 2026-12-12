-- Lesson sessions ("课") whose runs ("趟") are registered as separately sealed
-- pieces ("段").  A run is decoded as one continuous waveform once all of its
-- pieces have been sealed, so splitting a run never changes its verdicts.
CREATE TABLE sessions (
    code text PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE session_groups (
    session_code text NOT NULL REFERENCES sessions(code),
    crew_code text NOT NULL REFERENCES crews(code),
    PRIMARY KEY (session_code, crew_code)
);

CREATE TABLE session_runs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_code text NOT NULL REFERENCES sessions(code),
    crew_code text NOT NULL REFERENCES crews(code),
    run_no integer NOT NULL CHECK (run_no BETWEEN 1 AND 999),
    piece_count integer NOT NULL CHECK (piece_count BETWEEN 1 AND 12),
    state text NOT NULL DEFAULT 'open'
        CHECK (state IN ('open', 'decoding', 'diagnosed', 'unsupported')),
    job_id bigint REFERENCES jobs(id),
    model_digest text,
    model_score double precision,
    phase_path jsonb,
    stroke_count integer,
    block_reason text,
    decoded_at timestamptz,
    UNIQUE (session_code, crew_code, run_no),
    CHECK ((state = 'unsupported') = (block_reason IS NOT NULL))
);

ALTER TABLE rowing_segments DROP CONSTRAINT rowing_segments_state_check;
ALTER TABLE rowing_segments ADD CONSTRAINT rowing_segments_state_check
    CHECK (state IN ('open', 'sealed', 'decoding', 'diagnosed', 'unsupported', 'assigned', 'accepted'));

ALTER TABLE rowing_segments
    ADD COLUMN session_code text REFERENCES sessions(code),
    ADD COLUMN run_id bigint REFERENCES session_runs(id),
    ADD COLUMN run_no integer,
    ADD COLUMN piece_count integer,
    ADD COLUMN piece_index integer;
ALTER TABLE rowing_segments
    ADD CONSTRAINT rowing_segments_piece_shape CHECK (
        (session_code IS NULL AND run_id IS NULL AND run_no IS NULL
         AND piece_count IS NULL AND piece_index IS NULL)
        OR
        (session_code IS NOT NULL AND run_id IS NOT NULL AND run_no IS NOT NULL
         AND piece_count IS NOT NULL AND piece_index IS NOT NULL
         AND piece_index BETWEEN 1 AND piece_count)
    );
CREATE UNIQUE INDEX rowing_segments_run_piece
    ON rowing_segments(run_id, piece_index) WHERE run_id IS NOT NULL;
CREATE INDEX rowing_segments_session
    ON rowing_segments(session_code, crew_code, run_no);

-- Offsets are relative to the whole run (piece 1 starts at offset 0), so a
-- stroke that starts in one piece and ends in the next is judged exactly as it
-- would be if the run had been sealed in one piece.
CREATE TABLE run_stroke_windows (
    run_id bigint NOT NULL REFERENCES session_runs(id),
    stroke_index integer NOT NULL CHECK (stroke_index >= 1),
    start_offset integer NOT NULL CHECK (start_offset >= 0),
    end_offset integer NOT NULL,
    recovery_ticks integer NOT NULL CHECK (recovery_ticks >= 0),
    verdict text NOT NULL CHECK (verdict IN ('complete', 'early_catch', 'incomplete')),
    PRIMARY KEY (run_id, stroke_index),
    CHECK (start_offset < end_offset)
);

-- One extra-practice decision per session.  The row keeps a snapshot of both
-- groups' figures at roll-call time, so late records can complete the live
-- results without rewriting the original arrangement.
CREATE TABLE session_assignments (
    session_code text PRIMARY KEY REFERENCES sessions(code),
    crew_code text REFERENCES crews(code),
    runs_with_early_catch integer NOT NULL CHECK (runs_with_early_catch >= 0),
    longest_early_catch_streak integer NOT NULL CHECK (longest_early_catch_streak >= 0),
    basis jsonb NOT NULL,
    comparison jsonb NOT NULL,
    reason_code text NOT NULL,
    reason text NOT NULL,
    decided_by bigint REFERENCES users(id),
    decided_at timestamptz NOT NULL DEFAULT now()
);
