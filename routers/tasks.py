from typing import List
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from database import get_async_session
from models import Task
from schemas import TaskCreate, TaskUpdate, TaskResponse
from utils import calculate_days_until_deadline, calculate_urgency, determine_quadrant
from datetime import datetime, date, time, timedelta

router = APIRouter(
    prefix="/tasks",
    tags=["tasks"]
)

# Формирование ответа задачи с вычисляемыми полями
def build_task_response(task: Task) -> TaskResponse:
    days_deadline = calculate_days_until_deadline(task.deadline_at)
    task_response = TaskResponse.model_validate(task)
    task_response.days_until_deadline = days_deadline

    if task.deadline_at is not None and days_deadline is not None and days_deadline < 0:
        task_response.status_message = "Задача просрочена"
    else:
        task_response.status_message = "Двигаемся дальше"

    return task_response


# GET ALL TASKS - Получить все задачи
@router.get("", response_model=List[TaskResponse])
async def get_all_tasks(
    db: AsyncSession = Depends(get_async_session)
) -> List[TaskResponse]:
    result = await db.execute(select(Task)) 
    tasks = result.scalars().all()
    return [build_task_response(task) for task in tasks]


# GET TASKS BY QUADRANT - Получить задачи по квадранту
@router.get("/quadrant/{quadrant}", response_model=List[TaskResponse])
async def get_tasks_by_quadrant(
    quadrant: str,
    db: AsyncSession = Depends(get_async_session)
) -> List[TaskResponse]:
    if quadrant not in ["Q1", "Q2", "Q3", "Q4"]:
        raise HTTPException(
            status_code=400,
            detail="Неверный квадрант. Используйте: Q1, Q2, Q3, Q4" 
        )
    
    result = await db.execute(
        select(Task).where(Task.quadrant == quadrant)
    )
    tasks = result.scalars().all()
    return [build_task_response(task) for task in tasks]


# SEARCH TASKS - Поиск задач
@router.get("/search", response_model=List[TaskResponse])
async def search_tasks(
    q: str = Query(..., min_length=2),
    db: AsyncSession = Depends(get_async_session)
) -> List[TaskResponse]:
    keyword = f"%{q.lower()}%" 
    result = await db.execute(
        select(Task).where(
            (Task.title.ilike(keyword)) | (Task.description.ilike(keyword))
        )
    )
    tasks = result.scalars().all()

    if not tasks:
        raise HTTPException(status_code=404, detail="По данному запросу ничего не найдено")
    
    return [build_task_response(task) for task in tasks]


# GET TASKS BY STATUS - Получить задачи по статусу
@router.get("/status/{status}", response_model=List[TaskResponse])
async def get_tasks_by_status(
    status: str,
    db: AsyncSession = Depends(get_async_session)
) -> List[TaskResponse]:
    if status not in ["completed", "pending"]:
        raise HTTPException(
            status_code=404,
            detail="Недопустимый статус. Используйте: completed или pending"
        )
    
    is_completed = (status == "completed")
    
    result = await db.execute(
        select(Task).where(Task.completed == is_completed)
    )
    tasks = result.scalars().all()
    return [build_task_response(task) for task in tasks]

# GET TASKS DUE TODAY - Получить задачи, срок которых истекает сегодня
@router.get("/today", response_model=List[TaskResponse])
async def get_tasks_due_today(
    db: AsyncSession = Depends(get_async_session)
) -> List[TaskResponse]:
    today = date.today()

    start_of_day = datetime.combine(today, time.min)
    end_of_day = start_of_day + timedelta(days=1)

    result = await db.execute(
        select(Task).where(
            Task.deadline_at >= start_of_day,
            Task.deadline_at < end_of_day
        )
    )

    tasks = result.scalars().all()

    tasks_response = []

    for task in tasks:
        task_dict = task.__dict__.copy()

        days_deadline = calculate_days_until_deadline(task.deadline_at)

        task_dict["days_until_deadline"] = days_deadline
        task_dict["status_message"] = "Срок истекает сегодня"

        tasks_response.append(TaskResponse(**task_dict))

    return tasks_response

# GET TASK BY ID - Получить задачу по ID
@router.get("/{task_id}", response_model=TaskResponse)
async def get_task_by_id(
    task_id: int,
    db: AsyncSession = Depends(get_async_session)
) -> TaskResponse:
    result = await db.execute(
        select(Task).where(Task.id == task_id)
    )
    task = result.scalar_one_or_none()
    
    if not task:
        raise HTTPException(status_code=404, detail="Задача не найдена")
    
    return build_task_response(task)


# POST - СОЗДАНИЕ НОВОЙ ЗАДАЧИ
@router.post("/", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def create_task(
    task: TaskCreate,
    db: AsyncSession = Depends(get_async_session)
) -> TaskResponse:
    is_urgent = calculate_urgency(task.deadline_at)
    
    quadrant = determine_quadrant(task.is_important, is_urgent)
    
    new_task = Task(
        title=task.title,
        description=task.description,
        is_important=task.is_important,
        is_urgent=is_urgent,
        quadrant=quadrant,
        deadline_at=task.deadline_at,
        completed=False 
    )
    
    db.add(new_task) 
    await db.commit() 
    await db.refresh(new_task) 
    
    return build_task_response(new_task)


# PUT - ОБНОВЛЕНИЕ ЗАДАЧИ
@router.put("/{task_id}", response_model=TaskResponse)
async def update_task(
    task_id: int,
    task_update: TaskUpdate,
    db: AsyncSession = Depends(get_async_session)
) -> TaskResponse:
    result = await db.execute(
        select(Task).where(Task.id == task_id)
    )
    task = result.scalar_one_or_none()
    
    if not task:
        raise HTTPException(status_code=404, detail="Задача не найдена")
    
    update_data = task_update.model_dump(exclude_unset=True)
    
    for field, value in update_data.items():
        setattr(task, field, value) 
    
    if "is_important" in update_data or "deadline_at" in update_data:
        task.is_urgent = calculate_urgency(task.deadline_at)
        task.quadrant = determine_quadrant(task.is_important, task.is_urgent)
    
    await db.commit()  
    await db.refresh(task)

    return build_task_response(task)


# DELETE - УДАЛЕНИЕ ЗАДАЧИ
@router.delete("/{task_id}", status_code=status.HTTP_200_OK)
async def delete_task(
    task_id: int,
    db: AsyncSession = Depends(get_async_session)
) -> dict:
    result = await db.execute(
        select(Task).where(Task.id == task_id)
    )
    task = result.scalar_one_or_none()
    
    if not task:
        raise HTTPException(status_code=404, detail="Задача не найдена")
    
    deleted_task_info = {
        "id": task.id,
        "title": task.title
    }
    
    await db.delete(task)  
    await db.commit()  
    
    return {
        "message": "Задача успешно удалена",
        "id": deleted_task_info["id"],
        "title": deleted_task_info["title"]
    }


# PATCH - ОТМЕТИТЬ ЗАДАЧУ ВЫПОЛНЕННОЙ
@router.patch("/{task_id}/complete", response_model=TaskResponse)
async def complete_task(
    task_id: int,
    db: AsyncSession = Depends(get_async_session)
) -> TaskResponse:
    result = await db.execute(
        select(Task).where(Task.id == task_id)
    )
    task = result.scalar_one_or_none()
    
    if not task:
        raise HTTPException(status_code=404, detail="Задача не найдена")
    
    task.completed = True
    task.completed_at = datetime.now(timezone.utc)
    
    await db.commit()
    await db.refresh(task)

    return build_task_response(task)