from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm

from app import models
from app.auth import (
    create_access_token,
    hash_password,
    verify_password,
)
from app.dependencies import CurrentUser, SessionDep
from app.enums import UserRole
from app.schemas import (
    TicketResponse,
    Token,
    UserCreate,
    UserPrivate,
    UserPublic,
    UserUpdateData,
    UserUpdateRole,
)
from app.services.users import (
    check_existing_user_data,
    check_user_existance,
    fetch_assigned_tickets,
    fetch_created_tickets,
    fetch_messages,
    fetch_user_email,
)

router = APIRouter()


@router.post("", response_model=UserPrivate, status_code=status.HTTP_201_CREATED)
async def create_user(user: UserCreate, db: SessionDep):
    # Check if username or email already exist in database
    await check_existing_user_data(None, user.username, user.email, db)
    # Create user and add to database
    new_user = models.User(
        username=user.username,
        email=user.email.lower(),
        password_hash=hash_password(user.password),
    )
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)

    return new_user


@router.post("/token", response_model=Token)
async def login_for_access_token(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()], db: SessionDep
):
    # Treat username field on form data as email
    user = await fetch_user_email(form_data.username, db)

    if not user or not verify_password(form_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = create_access_token(data={"sub": str(user.id)})
    return Token(access_token=access_token, token_type="bearer")


@router.get("/me", response_model=UserPrivate)
async def get_current_user(current_user: CurrentUser, db: SessionDep):
    return current_user


@router.get("/{user_id}", response_model=UserPublic)
async def get_user(user_id: int, current_user: CurrentUser, db: SessionDep):
    if current_user.id != user_id and current_user.role is UserRole.CUSTOMER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized.",
        )
    return await check_user_existance(user_id, db)


@router.patch("/{user_id}", response_model=UserPrivate)
async def update_user(
    user_id: int, current_user: CurrentUser, user_data: UserUpdateData, db: SessionDep
):
    if current_user.id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized.",
        )
    if user_data.email is not None:
        user_data.email = user_data.email.lower()
    await check_existing_user_data(user_id, user_data.username, user_data.email, db)

    new_data = user_data.model_dump(exclude_none=True, exclude_unset=True)

    for field, value in new_data.items():
        setattr(current_user, field, value)
    await db.commit()
    await db.refresh(current_user)
    return current_user


@router.patch("/{user_id}/role", response_model=UserPrivate)
async def update_user_role(
    user_id: int, current_user: CurrentUser, user_role: UserUpdateRole, db: SessionDep
):
    if current_user.role is not UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized.",
        )
    user = await check_user_existance(user_id, db)
    user.role = user_role.role
    await db.commit()
    await db.refresh(user)
    return user


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(user_id: int, current_user: CurrentUser, db: SessionDep):
    if current_user.role is not UserRole.ADMIN and current_user.id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized.",
        )
    user = await check_user_existance(user_id, db)
    created_tickets = await fetch_created_tickets(user_id, db)
    messages = await fetch_messages(user_id, db)
    if created_tickets or messages:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User has tickets or messages.",
        )
    assigned_tickets = await fetch_assigned_tickets(user_id, db)
    if assigned_tickets is not None:
        for ticket in assigned_tickets:
            ticket.agent_id = None
    await db.delete(user)
    await db.commit()


# Get user tickets
@router.get("/me/tickets", response_model=list[TicketResponse])
async def get_current_user_tickets(current_user: CurrentUser, db: SessionDep):
    return await fetch_created_tickets(current_user.id, db)


@router.get("/{user_id}/tickets", response_model=list[TicketResponse])
async def get_user_ticket(user_id: int, current_user: CurrentUser, db: SessionDep):
    if current_user.id != user_id and current_user.role is UserRole.CUSTOMER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized.",
        )

    await check_user_existance(user_id, db)
    return await fetch_created_tickets(user_id, db)
