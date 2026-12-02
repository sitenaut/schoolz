import hashlib


def lock_key(job_id: str) -> int:
    # ruleid: builtin-hash-is-per-process
    return hash(job_id) & 0x7FFFFFFF


def stable_lock_key(job_id: str) -> int:
    # ok: builtin-hash-is-per-process
    return int.from_bytes(hashlib.sha256(job_id.encode()).digest()[:8], "big", signed=True)


class Point:
    def __init__(self, x, y):
        self.x, self.y = x, y

    def __hash__(self):
        # ok: builtin-hash-is-per-process
        return hash((self.x, self.y))
