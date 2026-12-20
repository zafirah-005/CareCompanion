"""Phase 4 §3: the ``users`` list that feeds the dashboard's dev-only
"acting as" picker — deliberately minimal, not a user-management surface.
"""

from __future__ import annotations

import uuid

from care_api.schemas.common import ORMModel


class UserRead(ORMModel):
    id: uuid.UUID
    full_name: str
    role: str
