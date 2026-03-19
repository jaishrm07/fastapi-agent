class APIRouter:
    """Simple router placeholder."""


def Depends(dependency):
    return dependency


def route(path: str):
    def decorator(func):
        return func

    return decorator


@route("/users")
def list_users(service=Depends("user_service")):
    return service.list_all()
