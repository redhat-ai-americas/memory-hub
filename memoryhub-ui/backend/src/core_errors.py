"""Map Core domain denials to dashboard HTTP responses."""

from fastapi import HTTPException


async def invoke_core(fn, *args, **kwargs):
    try:
        return await fn(*args, **kwargs)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
