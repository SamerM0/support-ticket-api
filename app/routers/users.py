from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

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

router = APIRouter()


@router.post("", response_model=UserPrivate, status_code=status.HTTP_201_CREATED)
async def create_user(user: UserCreate, db: SessionDep):
    # Check if username or email already exist in database
    result = await db.execute(
        select(models.User).where(
            func.lower(models.User.username) == user.username.lower()
        )
    )
    existing_user = result.scalars().first()
    if existing_user:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="Username already exists."
        )

    result = await db.execute(
        select(models.User).where(func.lower(models.User.email) == user.email.lower())
    )
    existing_email = result.scalars().first()
    if existing_email:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Email already exists.")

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
    result = await db.execute(
        select(models.User).where(models.User.email == form_data.username.lower())
    )
    user = result.scalars().first()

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
            detail="Not authorized to view user.",
        )
    result = await db.execute(select(models.User).where(models.User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found."
        )
    return user


@router.patch("/{user_id}", response_model=UserPrivate)
async def update_user(
    user_id: int, current_user: CurrentUser, user_data: UserUpdateData, db: SessionDep
):
    if current_user.id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to update user.",
        )

    if user_data.username is not None and user_data.username != current_user.username:
        result = await db.execute(
            select(models.User).where(models.User.username == user_data.username)
        )
        existing_username = result.scalars().first()
        if existing_username:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Username already exists.",
            )

    if user_data.email is not None and user_data.email != current_user.email:
        result = await db.execute(
            select(models.User).where(models.User.email == user_data.email)
        )
        existing_email = result.scalars().first()
        if existing_email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email already exists.",
            )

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
            detail="Not authorized to update user.",
        )
    result = await db.execute(select(models.User).where(models.User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found."
        )

    user.role = user_role.role
    await db.commit()
    await db.refresh(user)
    return user


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(user_id: int, current_user: CurrentUser, db: SessionDep):
    if current_user.role is not UserRole.ADMIN and current_user.id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to update user.",
        )
    result = await db.execute(
        select(models.User)
        .options(
            selectinload(models.User.created_tickets),
            selectinload(models.User.assigned_tickets),
            selectinload(models.User.messages),
        )
        .where(models.User.id == user_id)
    )
    user = result.scalars().first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found."
        )
    if user.created_tickets or user.messages:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User has tickets or messages.",
        )
    for ticket in user.assigned_tickets:
        ticket.agent_id = None
    await db.delete(user)
    await db.commit()


# Get user tickets
@router.get("/me/tickets", response_model=list[TicketResponse])
async def get_current_user_tickets(current_user: CurrentUser, db: SessionDep):
    result = await db.execute(
        select(models.Ticket).where(models.Ticket.customer_id == current_user.id)
    )
    return result.scalars().all()


@router.get("/{user_id}/tickets", response_model=list[TicketResponse])
async def get_user_ticket(user_id: int, current_user: CurrentUser, db: SessionDep):
    if current_user.id != user_id and current_user.role is UserRole.CUSTOMER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to view tickets.",
        )
    result = await db.execute(
        select(models.User)
        .options(selectinload(models.User.created_tickets))
        .where(models.User.id == user_id)
    )
    user = result.scalars().first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found."
        )

    return user.created_tickets
