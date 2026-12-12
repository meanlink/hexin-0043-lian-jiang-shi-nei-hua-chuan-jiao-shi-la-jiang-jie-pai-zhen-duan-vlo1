"""Unit tests for whole-run decoding, independent of a database.

A run is split at a stroke boundary and again through the middle of a stroke.
In both cases the concatenated waveform must decode to the same verdicts as the
run decoded in one piece.  The two faults the split registration used to show
are also reproduced: a piece's closing stroke looks complete because its catch
lies in the next piece, and a piece cut mid-stroke fails the start/end context
check on its own.
"""

import sys
from itertools import groupby
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from domain import strokes, training, viterbi
from domain.demo_waves import PHASES, VALUES, labelled_waves

STATES = list(PHASES)


def reference_cycles():
    """The same 48 labelled cycles the demo seed installs."""
    rows = [
        (code, {"phase": phase, "load_value": load, "slide_value": slide})
        for code, _tick, phase, load, slide in labelled_waves()
    ]
    return [[row[1] for row in group] for _, group in groupby(rows, key=lambda row: row[0])]


def wave(phases, offset=0):
    return [
        {"tick": index + offset, "load_value": VALUES[phase][0], "slide_value": VALUES[phase][1]}
        for index, phase in enumerate(phases)
    ]


TABLES = training.learn(reference_cycles(), STATES)[:3]


def decode(samples):
    initial, transitions, emissions = TABLES
    return viterbi.decode(samples, STATES, initial, transitions, emissions)[0]


def verdicts(path, required):
    return [(row[0], row[1], row[3]) for row in strokes.inspect(path, required)]


RUN = ["approach", "catch", "drive", "finish", "recovery", "recovery",
       "approach", "catch", "drive", "finish", "recovery",
       "approach", "catch", "drive", "finish", "recovery", "recovery", "recovery"]


def test_whole_run_is_diagnosable():
    whole = verdicts(decode(wave(RUN)), 2)
    assert [row[2] for row in whole] == ["complete", "early_catch", "complete"]


def test_split_on_stroke_boundary_matches_whole_run():
    head, tail = RUN[:12], RUN[12:]
    joined = decode(wave(head) + wave(tail, offset=len(head)))
    assert verdicts(joined, 2) == verdicts(decode(wave(RUN)), 2)


def test_split_through_middle_of_stroke_matches_whole_run():
    head, tail = RUN[:9], RUN[9:]
    joined = decode(wave(head) + wave(tail, offset=len(head)))
    assert verdicts(joined, 2) == verdicts(decode(wave(RUN)), 2)


def test_first_piece_alone_reports_the_boundary_stroke_as_normal():
    """Piece 1 ends on stroke 2's recovery, so alone it misses stroke 2's short recovery."""
    head = verdicts(decode(wave(RUN[:12])), 2)
    assert head[1][2] == "complete"
    assert verdicts(decode(wave(RUN)), 2)[1][2] == "early_catch"


def test_piece_cut_mid_stroke_fails_the_start_or_end_context_check():
    """A piece that starts inside a stroke cannot begin on ``approach``."""
    tail = decode(wave(RUN[9:]))
    assert tail[0] != "approach"
    assert decode(wave(RUN))[0] == "approach"
