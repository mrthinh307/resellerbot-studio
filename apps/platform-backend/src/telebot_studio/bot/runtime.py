import asyncio
import hmac
import inspect
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from aiogram import Bot
from aiogram.exceptions import (
    TelegramConflictError,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
    TelegramUnauthorizedError,
)
from aiogram.utils.token import TokenValidationError
from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from telebot_studio.bot.commands import register_chat_menu
from telebot_studio.bot.context import BannerFileIdCache, DatabaseBotContextLoader
from telebot_studio.bot.dispatcher import create_dispatcher
from telebot_studio.db.bot_config import ActiveRuntimeBot, BotConfigRepository
from telebot_studio.db.models import BotInstance, BotSetting
from telebot_studio.security.secrets import SecretCipher
from telebot_studio.suppliers.base import SupplierError, SupplierRateLimitError
from telebot_studio.suppliers.sync import SupplierSyncService

logger = logging.getLogger(__name__)


class WebhookDispatchStatus(StrEnum):
    OK = "ok"
    NOT_FOUND = "not_found"
    FORBIDDEN = "forbidden"
    INVALID_TOKEN = "invalid_token"


@dataclass(frozen=True)
class RuntimeSyncResult:
    bot_id: int
    status: str
    commands_synced: bool
    webhook_configured: bool
    webhook_deleted: bool


async def _close_bot_session(bot: Bot) -> None:
    session = getattr(bot, "session", None)
    if session is None:
        return
    close_fn = getattr(session, "close", None)
    if close_fn is None:
        return
    try:
        result = close_fn()
        if inspect.isawaitable(result):
            await result
    except Exception:
        logger.warning("Failed to close Telegram bot session cleanly.", exc_info=True)


class BotRuntimeManager:
    """Manages shared dispatcher dispatch and cached per-bot Telegram clients."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        cipher: SecretCipher,
        *,
        webhook_base_url: str | None = None,
        bot_factory: Callable[[str], Bot] = Bot,
        banner_cache: BannerFileIdCache | None = None,
    ) -> None:
        self._sessions = session_factory
        self._cipher = cipher
        self._config_repo = BotConfigRepository(session_factory)
        self._webhook_base_url = webhook_base_url.rstrip("/") if webhook_base_url else None
        self._bot_factory = bot_factory
        self.banner_cache = banner_cache if banner_cache is not None else BannerFileIdCache()
        self._bots: dict[int, tuple[str, Bot]] = {}
        self._bot_ids_by_instance: dict[int, int] = {}
        self._bot_locks: dict[int, asyncio.Lock] = {}
        self.dispatcher = create_dispatcher(
            session_factory=session_factory,
            context_loader=DatabaseBotContextLoader(session_factory),
            bot_id_resolver=self.resolve_bot_id,
            banner_cache=self.banner_cache,
        )

    @property
    def webhook_base_url(self) -> str | None:
        return self._webhook_base_url

    def resolve_bot_id(self, bot: Bot) -> int | None:
        return self._bot_ids_by_instance.get(id(bot))

    async def get_bot_client(self, bot_id: int, bot_token_encrypted: str) -> Bot:
        lock = self._bot_locks.setdefault(bot_id, asyncio.Lock())
        async with lock:
            cached = self._bots.get(bot_id)
            if cached is not None:
                cached_encrypted, cached_bot = cached
                if cached_encrypted == bot_token_encrypted:
                    return cached_bot
                self._bots.pop(bot_id, None)
                self._bot_ids_by_instance.pop(id(cached_bot), None)
                await _close_bot_session(cached_bot)

            token = self._cipher.decrypt(bot_token_encrypted)
            bot = self._bot_factory(token)
            self._bots[bot_id] = (bot_token_encrypted, bot)
            self._bot_ids_by_instance[id(bot)] = bot_id
            return bot

    async def process_webhook_update(
        self, bot_id: int, secret_token: str | None, payload: dict[str, object]
    ) -> WebhookDispatchStatus:
        runtime_bot = await self._config_repo.get_runtime_bot(bot_id)
        if runtime_bot is None or runtime_bot.status != "active":
            return WebhookDispatchStatus.NOT_FOUND

        if (
            not runtime_bot.webhook_secret
            or not secret_token
            or not hmac.compare_digest(runtime_bot.webhook_secret, secret_token)
        ):
            return WebhookDispatchStatus.FORBIDDEN

        try:
            bot = await self.get_bot_client(bot_id, runtime_bot.bot_token_encrypted)
        except (InvalidToken, TokenValidationError, ValueError):
            return WebhookDispatchStatus.INVALID_TOKEN

        await self.dispatcher.feed_raw_update(bot, payload, bot_id=bot_id)
        return WebhookDispatchStatus.OK

    async def retire_bot_webhook(self, bot_id: int, *, tenant_id: int | None = None) -> None:
        runtime_bot = await self._config_repo.get_runtime_bot(bot_id, tenant_id=tenant_id)
        if runtime_bot is None:
            if tenant_id is None:
                await self.close_bot(bot_id)
            return

        try:
            bot = await self.get_bot_client(bot_id, runtime_bot.bot_token_encrypted)
            await bot.delete_webhook(drop_pending_updates=False)
        except Exception as error:
            logger.warning(
                "Could not delete the current webhook for bot %s (%s).",
                bot_id,
                type(error).__name__,
            )
        finally:
            await self.close_bot(bot_id)

    async def sync_bot_runtime(
        self, bot_id: int, *, tenant_id: int | None = None
    ) -> RuntimeSyncResult | None:
        stmt = (
            select(BotInstance, BotSetting)
            .outerjoin(BotSetting, BotSetting.bot_id == BotInstance.id)
            .where(BotInstance.id == bot_id)
        )
        if tenant_id is not None:
            stmt = stmt.where(BotInstance.tenant_id == tenant_id)

        async with self._sessions() as session:
            row = (await session.execute(stmt)).first()
            if row is None:
                return None
            bot_record, setting = row
            status = bot_record.status
            bot_token_encrypted = bot_record.bot_token_encrypted
            show_api = True if setting is None else bool(setting.show_api_key_button)
            modules = tuple(str(module) for module in (bot_record.enabled_modules or ()))

        if not bot_token_encrypted:
            await self.close_bot(bot_id)
            return RuntimeSyncResult(
                bot_id=bot_id,
                status=status,
                commands_synced=False,
                webhook_configured=False,
                webhook_deleted=False,
            )

        bot = await self.get_bot_client(bot_id, bot_token_encrypted)
        if status == "active":
            await register_chat_menu(
                bot,
                show_api_key_button=show_api,
                store_enabled="store" in modules,
            )
            webhook_configured = False
            if self._webhook_base_url:
                webhook_secret = await self._config_repo.ensure_webhook_secret(
                    bot_id, tenant_id=tenant_id
                )
                await bot.set_webhook(
                    url=f"{self._webhook_base_url}/webhooks/telegram/{bot_id}",
                    secret_token=webhook_secret,
                    drop_pending_updates=False,
                )
                webhook_configured = True
            return RuntimeSyncResult(
                bot_id=bot_id,
                status=status,
                commands_synced=True,
                webhook_configured=webhook_configured,
                webhook_deleted=False,
            )

        webhook_deleted = False
        if self._webhook_base_url:
            await bot.delete_webhook(drop_pending_updates=False)
            webhook_deleted = True
        await self.close_bot(bot_id)
        return RuntimeSyncResult(
            bot_id=bot_id,
            status=status,
            commands_synced=False,
            webhook_configured=False,
            webhook_deleted=webhook_deleted,
        )

    async def close_bot(self, bot_id: int) -> None:
        lock = self._bot_locks.setdefault(bot_id, asyncio.Lock())
        async with lock:
            cached = self._bots.pop(bot_id, None)
            if cached is None:
                return
            _, bot = cached
            self._bot_ids_by_instance.pop(id(bot), None)
            await _close_bot_session(bot)

    async def close(self) -> None:
        for bot_id in list(self._bots):
            await self.close_bot(bot_id)


@dataclass
class _ManagedBotWorker:
    bot_id: int
    bot_token_encrypted: str
    show_api_key_button: bool
    store_enabled: bool
    task: asyncio.Task[None]


class MultiPollingRunner:
    """Reconciles active database bots and polls Telegram updates concurrently per bot."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        cipher: SecretCipher,
        *,
        bot_id: int | None = None,
        reconcile_interval: float = 15.0,
        supplier_sync_interval: float = 300.0,
        supplier_sync_service: SupplierSyncService | None = None,
        bot_factory: Callable[[str], Bot] = Bot,
        runtime_manager: BotRuntimeManager | None = None,
        poll_timeout: int = 30,
    ) -> None:
        self._runtime = runtime_manager or BotRuntimeManager(
            session_factory, cipher, bot_factory=bot_factory
        )
        self._config_repo = BotConfigRepository(session_factory)
        self._target_bot_id = bot_id
        self._reconcile_interval = reconcile_interval
        self._supplier_sync_interval = supplier_sync_interval
        self._supplier_sync = supplier_sync_service or SupplierSyncService(session_factory, cipher)
        self._source_cooldown_until: dict[int, float] = {}
        self._poll_timeout = poll_timeout
        self._workers: dict[int, _ManagedBotWorker] = {}
        self._invalid_token_by_bot: dict[int, str] = {}

    @property
    def runtime(self) -> BotRuntimeManager:
        return self._runtime

    @property
    def running_bot_ids(self) -> set[int]:
        return {bot_id for bot_id, worker in self._workers.items() if not worker.task.done()}

    async def _stop_worker(self, bot_id: int) -> None:
        worker = self._workers.pop(bot_id, None)
        if worker is None:
            return
        if not worker.task.done():
            worker.task.cancel()
        try:
            await worker.task
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("Polling task for bot %s exited with error", bot_id)
        await self._runtime.close_bot(bot_id)

    def _cleanup_finished_workers(self) -> None:
        for bot_id, worker in list(self._workers.items()):
            if not worker.task.done():
                continue
            self._workers.pop(bot_id, None)
            if not worker.task.cancelled():
                exc = worker.task.exception()
                if exc is not None:
                    logger.error(
                        "Polling task for bot %s stopped unexpectedly: %s",
                        bot_id,
                        exc,
                    )

    async def _run_bot_loop(self, active_bot: ActiveRuntimeBot) -> None:
        bot_id = active_bot.bot_id
        try:
            bot = await self._runtime.get_bot_client(bot_id, active_bot.bot_token_encrypted)
        except (InvalidToken, TokenValidationError, ValueError) as exc:
            logger.error(
                "Stopping polling for bot %s (%s): invalid token (%s).",
                bot_id,
                active_bot.slug,
                exc,
            )
            self._invalid_token_by_bot[bot_id] = active_bot.bot_token_encrypted
            return

        offset: int | None = None
        network_attempt = 0
        initialized = False
        store_enabled = "store" in active_bot.enabled_modules

        try:
            while True:
                try:
                    if not initialized:
                        await bot.delete_webhook(drop_pending_updates=False)
                        profile = await bot.me()
                        await register_chat_menu(
                            bot,
                            show_api_key_button=active_bot.show_api_key_button,
                            store_enabled=store_enabled,
                        )
                        logger.info(
                            "Bot %s (%s, @%s) started polling.",
                            bot_id,
                            active_bot.slug,
                            profile.username,
                        )
                        initialized = True

                    allowed_updates = self._runtime.dispatcher.resolve_used_update_types()
                    updates = await bot.get_updates(
                        offset=offset,
                        timeout=self._poll_timeout,
                        allowed_updates=allowed_updates,
                    )
                    network_attempt = 0
                    for update in updates:
                        try:
                            await self._runtime.dispatcher.feed_update(bot, update, bot_id=bot_id)
                        except asyncio.CancelledError:
                            raise
                        except TelegramRetryAfter as exc:
                            delay = max(1.0, float(exc.retry_after))
                            logger.warning(
                                "Rate limited handling update %s for bot %s; retrying in %.1fs.",
                                update.update_id,
                                bot_id,
                                delay,
                            )
                            await asyncio.sleep(delay)
                            break
                        except (TelegramNetworkError, TelegramServerError) as exc:
                            logger.warning(
                                "Temporary Telegram error handling update %s for bot %s (%s); "
                                "retrying in 1.0s.",
                                update.update_id,
                                bot_id,
                                type(exc).__name__,
                            )
                            await asyncio.sleep(1.0)
                            break
                        except Exception:
                            logger.exception(
                                "Error handling update %s for bot %s",
                                update.update_id,
                                bot_id,
                            )
                            offset = update.update_id + 1
                        else:
                            offset = update.update_id + 1
                except asyncio.CancelledError:
                    raise
                except (TelegramUnauthorizedError, TokenValidationError, InvalidToken) as exc:
                    logger.error(
                        "Stopping polling for bot %s (%s): unauthorized or invalid token (%s).",
                        bot_id,
                        active_bot.slug,
                        exc,
                    )
                    self._invalid_token_by_bot[bot_id] = active_bot.bot_token_encrypted
                    return
                except TelegramConflictError as exc:
                    network_attempt += 1
                    delay = min(30.0, float(2 ** min(network_attempt, 5)))
                    logger.warning(
                        "Polling conflict for bot %s (%s): another poller or webhook is active "
                        "(%s). Retrying in %.1fs.",
                        bot_id,
                        active_bot.slug,
                        exc,
                        delay,
                    )
                    await asyncio.sleep(delay)
                except TelegramRetryAfter as exc:
                    delay = max(1.0, float(exc.retry_after))
                    logger.warning(
                        "Rate limited polling bot %s (%s); sleeping %.1fs.",
                        bot_id,
                        active_bot.slug,
                        delay,
                    )
                    await asyncio.sleep(delay)
                except (TelegramNetworkError, TelegramServerError) as exc:
                    network_attempt += 1
                    delay = min(30.0, float(2 ** min(network_attempt, 5)))
                    logger.warning(
                        "Temporary Telegram error polling bot %s (%s). Retrying in %.1fs.",
                        bot_id,
                        active_bot.slug,
                        type(exc).__name__,
                        delay,
                    )
                    await asyncio.sleep(delay)
        finally:
            await self._runtime.close_bot(bot_id)

    async def reconcile_once(self) -> None:
        self._cleanup_finished_workers()
        active_bots = await self._config_repo.list_active_runtime_bots(bot_id=self._target_bot_id)
        active_by_id = {bot.bot_id: bot for bot in active_bots}

        for bot_id in list(self._invalid_token_by_bot):
            active_bot = active_by_id.get(bot_id)
            if (
                active_bot is None
                or active_bot.bot_token_encrypted != self._invalid_token_by_bot[bot_id]
            ):
                self._invalid_token_by_bot.pop(bot_id, None)

        for bot_id, worker in list(self._workers.items()):
            active_bot = active_by_id.get(bot_id)
            if active_bot is None or worker.bot_token_encrypted != active_bot.bot_token_encrypted:
                await self._stop_worker(bot_id)

        for bot_id, active_bot in active_by_id.items():
            store_enabled = "store" in active_bot.enabled_modules
            worker = self._workers.get(bot_id)
            if worker is not None:
                if (worker.show_api_key_button, worker.store_enabled) != (
                    active_bot.show_api_key_button,
                    store_enabled,
                ):
                    try:
                        bot = await self._runtime.get_bot_client(
                            bot_id, active_bot.bot_token_encrypted
                        )
                        await register_chat_menu(
                            bot,
                            show_api_key_button=active_bot.show_api_key_button,
                            store_enabled=store_enabled,
                        )
                        worker.show_api_key_button = active_bot.show_api_key_button
                        worker.store_enabled = store_enabled
                    except (
                        InvalidToken,
                        TokenValidationError,
                        TelegramUnauthorizedError,
                        ValueError,
                    ):
                        logger.warning(
                            "Stopping polling for bot %s after menu sync failed due to invalid token.",
                            bot_id,
                        )
                        self._invalid_token_by_bot[bot_id] = active_bot.bot_token_encrypted
                        await self._stop_worker(bot_id)
                    except TelegramNetworkError as exc:
                        logger.warning(
                            "Failed to refresh commands for bot %s: %s",
                            bot_id,
                            exc,
                        )
                continue

            if self._invalid_token_by_bot.get(bot_id) == active_bot.bot_token_encrypted:
                continue

            task = asyncio.create_task(
                self._run_bot_loop(active_bot),
                name=f"telebot-poll-{bot_id}",
            )
            self._workers[bot_id] = _ManagedBotWorker(
                bot_id=bot_id,
                bot_token_encrypted=active_bot.bot_token_encrypted,
                show_api_key_button=active_bot.show_api_key_button,
                store_enabled=store_enabled,
                task=task,
            )

    async def sync_suppliers_once(self) -> None:
        targets = await self._supplier_sync.list_auto_sync_targets(bot_id=self._target_bot_id)
        now = time.monotonic()
        for target_bot_id, source_id in targets:
            cooldown_until = self._source_cooldown_until.get(source_id, 0.0)
            if now < cooldown_until:
                continue
            try:
                await self._supplier_sync.sync_source(
                    target_bot_id,
                    source_id,
                    notify_restock=True,
                    bot_runtime=self._runtime,
                )
            except SupplierRateLimitError as exc:
                retry_after = max(1, exc.retry_after or 12)
                self._source_cooldown_until[source_id] = time.monotonic() + float(retry_after)
                logger.warning(
                    "Supplier source %s for bot %s rate limited; cooling down for %ss.",
                    source_id,
                    target_bot_id,
                    retry_after,
                )
            except SupplierError as exc:
                logger.warning(
                    "Supplier auto-sync failed for bot %s source %s (%s).",
                    target_bot_id,
                    source_id,
                    exc.code,
                )
            except Exception:
                logger.exception(
                    "Unexpected error during supplier auto-sync for bot %s source %s.",
                    target_bot_id,
                    source_id,
                )
            else:
                self._source_cooldown_until.pop(source_id, None)

    async def _supplier_sync_loop(self) -> None:
        while True:
            await self.sync_suppliers_once()
            await asyncio.sleep(self._supplier_sync_interval)

    async def stop(self) -> None:
        for bot_id in list(self._workers):
            await self._stop_worker(bot_id)
        await self._runtime.close()

    async def run_forever(self) -> None:
        sync_task: asyncio.Task[None] | None = None
        try:
            await self.reconcile_once()
            if not self._workers:
                scope = (
                    f" for bot_id={self._target_bot_id}" if self._target_bot_id is not None else ""
                )
                logger.info(
                    "No active bots with configured tokens found%s. "
                    "Activate a bot in the Admin Portal or pass --legacy-env to poll from .env.",
                    scope,
                )
            if self._supplier_sync_interval > 0:
                sync_task = asyncio.create_task(
                    self._supplier_sync_loop(), name="telebot-supplier-sync"
                )
            while True:
                await asyncio.sleep(self._reconcile_interval)
                await self.reconcile_once()
        finally:
            if sync_task is not None:
                if not sync_task.done():
                    sync_task.cancel()
                try:
                    await sync_task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    logger.exception("Supplier sync loop exited with error")
            await self.stop()
