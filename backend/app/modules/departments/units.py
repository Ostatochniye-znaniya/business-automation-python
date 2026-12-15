"""The UI lists faculties and departments together. Only its API keys are namespaced."""

_OFFSET = 1_000_000_000


def department_key(department_id: int | None) -> int | None:
    return _OFFSET + department_id if department_id is not None else None


def department_id(unit_key: int | None) -> int | None:
    return unit_key - _OFFSET if unit_key and unit_key > _OFFSET else None
