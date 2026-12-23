from sqlalchemy.exc import DBAPIError


def transient_database_error(exc: DBAPIError) -> bool:
    code = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
    return bool(
        exc.connection_invalidated
        or (isinstance(code, str) and (code.startswith("08") or code in {"40001", "40P01"}))
    )
