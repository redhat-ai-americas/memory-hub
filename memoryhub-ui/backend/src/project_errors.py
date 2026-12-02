"""HTTP mapping for project and team governance errors raised by Core."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException
from memoryhub_core.exceptions import (
    CampaignAlreadyExistsError,
    CampaignNotFoundError,
    LastAdminError,
    LastOwnerError,
    MembershipNotFoundError,
    ProjectAccessDeniedError,
    ProjectInviteOnlyError,
    ProjectNotEmptyError,
    ProjectNotFoundError,
    ProjectReadOnlyError,
    ProjectRoleError,
    ProjectStateError,
    TeamAlreadyExistsError,
    TeamMembershipError,
    TeamNotFoundError,
)


@contextmanager
def project_errors() -> Iterator[None]:
    try:
        yield
    except ProjectNotFoundError:
        raise HTTPException(status_code=404, detail="Project not found") from None
    except CampaignNotFoundError:
        raise HTTPException(status_code=404, detail="Campaign not found") from None
    except CampaignAlreadyExistsError:
        raise HTTPException(status_code=409, detail="Campaign already exists") from None
    except MembershipNotFoundError:
        raise HTTPException(status_code=404, detail="Project membership not found") from None
    except TeamNotFoundError:
        raise HTTPException(status_code=404, detail="Team not found") from None
    except ProjectAccessDeniedError:
        raise HTTPException(status_code=403, detail="Project management forbidden") from None
    except ProjectInviteOnlyError:
        raise HTTPException(status_code=403, detail="Project requires an invitation") from None
    except TeamMembershipError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except ProjectReadOnlyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except LastAdminError:
        raise HTTPException(status_code=409, detail="Cannot remove the last project admin") from None
    except LastOwnerError:
        raise HTTPException(status_code=409, detail="Cannot remove the last project owner") from None
    except TeamAlreadyExistsError:
        raise HTTPException(status_code=409, detail="Team already exists") from None
    except (ProjectStateError, ProjectNotEmptyError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except (ProjectRoleError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
