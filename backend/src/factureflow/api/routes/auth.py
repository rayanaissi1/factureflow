from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from factureflow.api.deps import ActorDep, ContainerDep, SessionDep
from factureflow.api.schemas import LoginRequest, LoginResponse, UserView
from factureflow.infra.db.tables import UserRow
from factureflow.infra.security import create_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["Connexion"])

# Vérifié quand le compte n'existe pas : le temps de réponse ne révèle pas les identifiants valides.
_DUMMY_HASH = hash_password("compte-inexistant")


@router.post("/login")
def login(body: LoginRequest, container: ContainerDep, session: SessionDep) -> LoginResponse:
    user = session.scalar(select(UserRow).where(UserRow.username == body.username))
    valid = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if user is None or not valid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Identifiant ou mot de passe incorrect.")
    settings = container.settings
    token = create_token(
        user.username, settings.jwt_secret.get_secret_value(), settings.jwt_ttl_minutes
    )
    return LoginResponse(access_token=token, user=UserView.model_validate(user))


@router.get("/me")
def me(actor: ActorDep, session: SessionDep) -> UserView:
    return UserView.model_validate(
        session.scalars(select(UserRow).where(UserRow.username == actor.username)).one()
    )
