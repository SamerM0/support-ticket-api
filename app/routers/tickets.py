from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app import models
from app.dependencies import CurrentUser, SessionDep
from app.enums import UserRole
from app.schemas import (
    MessageCreate,
    MessageResponse,
    TicketAssign,
    TicketCreate,
    TicketResponse,
    TicketStatusUpdate,
)

router = APIRouter()


@router.post("", response_model=TicketResponse, status_code=status.HTTP_201_CREATED)
async def create_ticket(
    ticket: TicketCreate, current_user: CurrentUser, db: SessionDep
):
    # Create ticket and add to database
    new_ticket = models.Ticket(
        title=ticket.title, content=ticket.content, customer_id=current_user.id
    )
    db.add(new_ticket)
    await db.commit()
    await db.refresh(new_ticket)

    return new_ticket


@router.get("/{ticket_id}", response_model=TicketResponse)
async def get_ticket(ticket_id: int, current_user: CurrentUser, db: SessionDep):
    result = await db.execute(
        select(models.Ticket).where(models.Ticket.id == ticket_id)
    )
    ticket = result.scalars().first()
    if not ticket:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found."
        )
    if current_user.id != ticket.customer_id and current_user.role is UserRole.CUSTOMER:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found."
        )

    return ticket


@router.patch("/{ticket_id}/status", response_model=TicketResponse)
async def update_ticket_status(
    ticket_id: int,
    current_user: CurrentUser,
    ticket_data: TicketStatusUpdate,
    db: SessionDep,
):
    result = await db.execute(
        select(models.Ticket).where(models.Ticket.id == ticket_id)
    )
    ticket = result.scalars().first()
    if not ticket:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found."
        )
    if current_user.role is UserRole.CUSTOMER and current_user.id != ticket.customer_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found."
        )
    if current_user.id != ticket.agent_id and current_user.role is UserRole.AGENT:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to update ticket status.",
        )

    ticket.status = ticket_data.status
    await db.commit()
    await db.refresh(ticket)
    return ticket


@router.patch("/{ticket_id}/assign", response_model=TicketResponse)
async def update_ticket_agent(
    ticket_id: int,
    current_user: CurrentUser,
    assignment_data: TicketAssign,
    db: SessionDep,
):
    result = await db.execute(
        select(models.Ticket).where(models.Ticket.id == ticket_id)
    )
    ticket = result.scalars().first()

    # Filter out customers
    if not ticket:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found."
        )
    if current_user.role is UserRole.CUSTOMER and current_user.id != ticket.customer_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found."
        )
    if current_user.role is UserRole.CUSTOMER and current_user.id == ticket.customer_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to assign tickets.",
        )

    # Filter agents
    if (
        ticket.agent_id is not None
        and current_user.role is UserRole.AGENT
        and ticket.agent_id != current_user.id
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ticket already assigned.",
        )
    if (
        assignment_data.agent_id != current_user.id
        and assignment_data.agent_id is not None
        and current_user.role is UserRole.AGENT
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to assign tickets to other agents.",
        )
    if assignment_data.agent_id == ticket.customer_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Can't assign ticket to the owner.",
        )

    # Filter bad admin requests
    if current_user.role is UserRole.ADMIN and assignment_data.agent_id is not None:
        result = await db.execute(
            select(models.User).where(models.User.id == assignment_data.agent_id)
        )
        agent = result.scalars().first()
        if not agent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found."
            )
        if agent.role is not UserRole.AGENT and agent.role is not UserRole.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="User is not an agent."
            )

    ticket.agent_id = assignment_data.agent_id
    await db.commit()
    await db.refresh(ticket)
    return ticket


@router.delete("/{ticket_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_ticket(ticket_id: int, current_user: CurrentUser, db: SessionDep):
    if current_user.role is not UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to delete tickets.",
        )
    result = await db.execute(
        select(models.Ticket).where(models.Ticket.id == ticket_id)
    )
    ticket = result.scalars().first()
    if not ticket:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found."
        )

    await db.delete(ticket)
    await db.commit()


@router.post(
    "/{ticket_id}/messages",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_message(
    message: MessageCreate, ticket_id: int, current_user: CurrentUser, db: SessionDep
):
    result = await db.execute(
        select(models.Ticket).where(models.Ticket.id == ticket_id)
    )
    ticket = result.scalars().first()
    if not ticket:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found."
        )
    if current_user.role is UserRole.CUSTOMER and current_user.id != ticket.customer_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found."
        )
    if current_user.role is UserRole.AGENT and current_user.id != ticket.agent_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to reply to ticket.",
        )
    # Create message and add to database
    new_message = models.Message(
        content=message.content, ticket_id=ticket_id, author_id=current_user.id
    )
    db.add(new_message)
    await db.commit()
    await db.refresh(new_message)

    return new_message


# Get ticket messages
@router.get("/{ticket_id}/messages", response_model=list[MessageResponse])
async def get_ticket_messages(
    ticket_id: int, current_user: CurrentUser, db: SessionDep
):
    result = await db.execute(
        select(models.Ticket)
        .options(selectinload(models.Ticket.messages))
        .where(models.Ticket.id == ticket_id)
    )
    ticket = result.scalars().first()

    if not ticket:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found."
        )

    if current_user.id != ticket.customer_id and current_user.role is UserRole.CUSTOMER:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found."
        )
    return ticket.messages
