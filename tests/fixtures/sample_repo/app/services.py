class BaseService:
    """Base class for services."""


class UserService(BaseService):
    """Service that returns users."""

    def list_all(self) -> list[str]:
        return ["alice", "bob"]
