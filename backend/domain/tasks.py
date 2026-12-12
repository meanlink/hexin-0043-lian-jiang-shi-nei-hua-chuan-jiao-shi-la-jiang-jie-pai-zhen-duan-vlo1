from core.errors import DomainError
from domain import analysis


def run(conn, kind, payload):
    if kind == "decode_synthetic_rowing":
        return analysis.run(conn, payload["segment_id"])
    if kind == "decode_session_run":
        return analysis.run_decode(conn, payload["run_id"])
    raise DomainError(400, "Unknown worker calculation")
