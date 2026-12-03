from aiogram.fsm.state import StatesGroup, State

class TaskForm(StatesGroup):
    task_date = State() # Bugun, Ertaga, Har kuni, Maxsus
    priority = State() # O'ta muhim, O'rtacha, Oddiy
    title = State()
    description = State()
    remind_time = State()

class TaskAction(StatesGroup):
    waiting_for_comment = State()
    waiting_for_postpone_time = State()

class TaskImportState(StatesGroup):
    waiting_for_file = State()
