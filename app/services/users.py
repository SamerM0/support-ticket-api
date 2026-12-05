from fastapi import HTTPException, status
from sqlalchemy import func, select

from app import models


async def fetch_user_email(email, db):
    result = await db.execute(
        select(models.User).where(func.lower(models.User.email) == email.lower())
    )
    return result.scalars().first()


async def fetch_user_username(username, db):
    result = await db.execute(
        select(models.User).where(func.lower(models.User.username) == username.lower())
    )
    return result.scalars().first()


async def fetch_user_id(id, db):
    result = await db.execute(select(models.User).where(models.User.id == id))
    return result.scalars().first()


async def fetch_created_tickets(id, db):
    result = await db.execute(
        select(models.Ticket).where(models.Ticket.customer_id == id)
    )
    tickets = result.scalars().all()
    return tickets


async def fetch_assigned_tickets(id, db):
    result = await db.execute(select(models.Ticket).where(models.Ticket.agent_id == id))
    tickets = result.scalars().all()
    return tickets


async def fetch_messages(id, db):
    result = await db.execute(
        select(models.Message).where(models.Message.author_id == id)
    )
    messages = result.scalars().all()
    return messages


async def check_existing_user_data(id, username, email, db):
    if username is not None:
        existing_username = await fetch_user_username(username, db)
        if existing_username and existing_username.id != id:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, detail="Username already exists."
            )
    if email is not None:
        existing_email = await fetch_user_email(email, db)
        if existing_email and existing_email.id != id:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, detail="Email already exists."
            )


async def check_user_existance(id, db):
    user = await fetch_user_id(id, db)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found."
        )
    return user
