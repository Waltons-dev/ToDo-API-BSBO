from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from database import get_async_session
from models import User, Task
from dependencies import get_current_admin


router = APIRouter(
    prefix="/admin",
    tags=["admin"]
)


@router.get("/users")
async def get_all_users(
    db: AsyncSession = Depends(get_async_session),
    current_admin: User = Depends(get_current_admin)
):
    result = await db.execute(
        select(
            User.id,
            User.nickname,
            User.email,
            User.role,
            func.count(Task.id).label("tasks_count")
        )
        .outerjoin(Task, Task.user_id == User.id)
        .group_by(
            User.id,
            User.nickname,
            User.email,
            User.role
        )
    )

    users = result.all()

    return [
        {
            "id": user.id,
            "nickname": user.nickname,
            "email": user.email,
            "role": user.role.value,
            "tasks_count": user.tasks_count
        }
        for user in users
    ]