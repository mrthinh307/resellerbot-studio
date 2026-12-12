from aiogram import Dispatcher

from supermax_store.bot.routers.menu import create_menu_router
from supermax_store.bot.routers.onboarding import create_onboarding_router
from supermax_store.user_language import LanguagePreferences


def create_dispatcher(users: LanguagePreferences) -> Dispatcher:
    dispatcher = Dispatcher(users=users)
    dispatcher.include_routers(create_onboarding_router(), create_menu_router())
    return dispatcher
