from app.routing import APIRouter, Depends
from app.services import UserService


class FastAPI:
    """Minimal application object."""

    def __init__(self) -> None:
        self.router = APIRouter()


def create_app(service: UserService = Depends(UserService)) -> FastAPI:
    """Create an application and wire a router."""

    router = APIRouter()
    return FastAPI()


class AppFactory:
    """Factory class that builds app instances."""

    def build(self) -> FastAPI:
        return create_app()
