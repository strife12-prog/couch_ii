from aiogram.fsm.state import State, StatesGroup


class Onboarding(StatesGroup):
    gender = State()
    age = State()
    height = State()
    weight = State()
    activity = State()
    goal = State()


class FoodStates(StatesGroup):
    waiting = State()
    confirm = State()


class WorkoutStates(StatesGroup):
    waiting = State()
    confirm = State()
    builder_input = State()
    calc_1rm = State()


class WeightStates(StatesGroup):
    waiting = State()


class CoachStates(StatesGroup):
    chat = State()
