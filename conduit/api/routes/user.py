import logging

from fastapi import APIRouter, BackgroundTasks, status

from conduit.api.dependencies import CurrentUser, SessionDB, SettingsDep, Token
from conduit.deedbook_audit import emit_background
from conduit.exceptions import (
    InvalidCredentialsException,
    UserEmailExistsException,
    UserNameExistsException,
    UserNotFoundException,
)
from conduit.schemas.user import (
    UserData,
    UserLoginRequest,
    UserRegistrationRequest,
    UserResponse,
    UserUpdateRequest,
)
from conduit.services import password as password_service
from conduit.services import user as user_service
from conduit.services.auth import create_access_token

router = APIRouter()
log = logging.getLogger("conduit.api.users")


@router.post(
    path="/users",
    tags=["users"],
    response_model=UserResponse,
    summary="Register new user",
    status_code=status.HTTP_201_CREATED,
)
async def add_user(
    session: SessionDB,
    user_request: UserRegistrationRequest,
    settings: SettingsDep,
    background_tasks: BackgroundTasks,
) -> UserResponse:
    user = user_request.user
    maybe_user_email_db = await user_service.get_user_by_email(
        session=session,
        email=user.email,
    )
    if maybe_user_email_db:
        raise UserEmailExistsException()

    response = await user_service.get_user_by_username(
        session=session,
        username=user.username,
    )
    maybe_user_username_db, _ = response if response else (None, False)
    if maybe_user_username_db:
        raise UserNameExistsException()

    db_user = await user_service.create_user(
        session=session,
        user_registration=user,
    )
    # Audit deedbook : inscription d'un nouvel utilisateur
    emit_background(background_tasks, {
        "action": "create",
        "actor": {"type": "human", "end_user": user.email},
        "resource": {"type": "record", "id": str(db_user.id), "name": "users"},
        "result": {"status": "success"},
        "change": {"after": {"username": db_user.username, "email": db_user.email}},
    })
    return UserResponse(
        user=UserData(
            username=db_user.username,
            email=db_user.email,
            bio=db_user.bio,
            image=db_user.image,
            token=create_access_token(
                subject=db_user.id,  # type: ignore[arg-type]
                expires_minutes=settings.access_token_expire_minutes,
                secret_key=settings.secret_key,
                algorithm=settings.algorithm,
            ),
        )
    )


@router.post(
    path="/users/login",
    tags=["users"],
    response_model=UserResponse,
    summary="Login with email/password",
    status_code=status.HTTP_200_OK,
)
async def login_user(
    session: SessionDB,
    user_request: UserLoginRequest,
    settings: SettingsDep,
) -> UserResponse:
    user = user_request.user
    user_db = await user_service.get_user_by_email(
        session=session,
        email=user.email,
    )
    if not user_db:
        raise UserNotFoundException()
    if not password_service.verify_password(
        plain_password=user.password.get_secret_value(),
        hashed_password=user_db.hashed_password,
    ):
        raise InvalidCredentialsException()

    return UserResponse(
        user=UserData(
            username=user_db.username,
            email=user_db.email,
            bio=user_db.bio,
            image=user_db.image,
            token=create_access_token(
                subject=user_db.id,  # type: ignore[arg-type]
                expires_minutes=settings.access_token_expire_minutes,
                secret_key=settings.secret_key,
                algorithm=settings.algorithm,
            ),
        ),
    )


@router.get(
    path="/user",
    tags=["users"],
    response_model=UserResponse,
    summary="Get current logged user",
    status_code=status.HTTP_200_OK,
)
async def get_user(
    token: Token,
    current_user: CurrentUser,
) -> UserResponse:
    return UserResponse(
        user=UserData(
            username=current_user.username,
            email=current_user.email,
            bio=current_user.bio,
            image=current_user.image,
            token=token,
        )
    )


@router.put(
    path="/user",
    tags=["users"],
    response_model=UserResponse,
    summary="Update current logged user",
    status_code=status.HTTP_200_OK,
)
async def update_current_user(
    session: SessionDB,
    current_user: CurrentUser,
    token: Token,
    user_request: UserUpdateRequest,
    background_tasks: BackgroundTasks,
) -> UserResponse:
    user = user_request.user
    if user.email:
        existing_user = await user_service.get_user_by_email(
            session=session,
            email=user.email,
        )
        if existing_user and existing_user.id != current_user.id:
            raise UserEmailExistsException()

    if user.username:
        response = await user_service.get_user_by_username(
            session=session,
            username=user.username,
            current_user_id=current_user.id,
        )
        existing_user = response[0] if response else None
        if existing_user and existing_user.id != current_user.id:
            raise UserNameExistsException()

    current_user = await user_service.update_user(
        session=session,
        user_update=user,
        user_current=current_user,
    )
    # Audit deedbook : mise à jour du profil utilisateur
    emit_background(background_tasks, {
        "action": "update",
        "actor": {"type": "human", "end_user": current_user.email},
        "resource": {"type": "record", "id": str(current_user.id), "name": "users"},
        "result": {"status": "success"},
        "change": {
            "before": {"username": current_user.username},
            "after": {"username": current_user.username, "email": current_user.email},
        },
    })
    return UserResponse(
        user=UserData(
            email=current_user.email,
            username=current_user.username,
            bio=current_user.bio,
            image=current_user.image,
            token=token,
        ),
    )
