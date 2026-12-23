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
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resellerbot_studio.bot.commands import register_chat_menu
from resellerbot_studio.bot.context import BannerFileIdCache, DatabaseBotContextLoader
from resellerbot_studio.bot.dispatcher import create_dispatcher
from resellerbot_studio.db.bot_config import ActiveRuntimeBot, BotConfigRepository
from resellerbot_studio.menu.schemas import MenuConfig
from resellerbot_studio.security.secrets import SecretCipher
from resellerbot_studio.store.worker import StoreJobWorker
from resellerbot_studio.suppliers.base import SupplierError, SupplierRateLimitError
from resellerbot_studio.suppliers.sync import SupplierSyncService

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


async def sync_published_commands(
    bot: Bot, target: ActiveRuntimeBot, repo: BotConfigRepository | None
) -> bool:
    try:
        menu = (
            MenuConfig.model_validate(target.published_config)
            if target.menu_version is not None
            else None
        )
    except ValidationError:
        logger.error("Invalid published menu for bot %s.", target.bot_id)
        return False
    try:
        success = await register_chat_menu(
            bot,
            menu=menu,
            menu_version=target.menu_version or 0,
            show_api_key_button=target.show_api_key_button,
            store_enabled="store" in target.enabled_modules,
        )
    except (Exception, asyncio.CancelledError):
        if repo is not None:
            await repo.record_command_sync(target, success=False)
        raise
    if repo is None:
        return success
    return await repo.record_command_sync(target, success=success)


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
        self._cipher = cipher
        self._config_repo = BotConfigRepository(session_factory)
        self._webhook_base_url = webhook_base_url.rstrip("/") if webhook_base_url else None
        self._bot_factory = bot_factory
        self.banner_cache = banner_cache if banner_cache is not None else BannerFileIdCache()
        self._bots: dict[int, tuple[str, Bot]] = {}
        self._bot_ids_by_instance: dict[int, int] = {}
        self._bot_locks: dict[int, asyncio.Lock] = {}
        self._menu_locks: dict[int, asyncio.Lock] = {}
        self.dispatcher = create_dispatcher(
            session_factory=session_factory,
            cipher=cipher,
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

    async def sync_menu_commands(self, bot_id: int, *, tenant_id: int | None = None) -> bool:
        async with self._menu_locks.setdefault(bot_id, asyncio.Lock()):
            target = await self._config_repo.get_runtime_bot(
                bot_id, tenant_id=tenant_id, for_sync=True
            )
            if target is None or target.status != "active" or not target.bot_token_encrypted:
                return False
            bot = await self.get_bot_client(bot_id, target.bot_token_encrypted)
            return await sync_published_commands(bot, target, self._config_repo)

    async def reconcile_menu_commands_once(self) -> None:
        for bot_id, tenant_id in await self._config_repo.list_pending_command_bots():
            try:
                await self.sync_menu_commands(bot_id, tenant_id=tenant_id)
            except Exception as error:
                logger.warning("Command sync failed for bot %s (%s).", bot_id, type(error).__name__)

    async def run_menu_reconciliation(self) -> None:
        while True:
            try:
                await self.reconcile_menu_commands_once()
            except Exception as error:
                logger.warning("Could not check pending menu commands (%s).", type(error).__name__)
            await asyncio.sleep(30)

    async def sync_bot_runtime(
        self, bot_id: int, *, tenant_id: int | None = None
    ) -> RuntimeSyncResult | None:
        target = await self._config_repo.get_runtime_bot(bot_id, tenant_id=tenant_id, for_sync=True)
        if target is None:
            return None
        status = target.status
        bot_token_encrypted = target.bot_token_encrypted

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
                commands_synced=await self.sync_menu_commands(bot_id, tenant_id=target.tenant_id),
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


class RuntimeTelegramSender:
    """Implements TelegramSender using cached active Bot instances or explicit bots map."""

    def __init__(
        self,
        *,
        runtime_manager: BotRuntimeManager | None = None,
        bots: dict[int, Bot] | None = None,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._runtime = runtime_manager
        self._bots = bots or {}
        self._config_repo = (
            BotConfigRepository(session_factory) if session_factory is not None else None
        )

    async def send_message(
        self, bot_id: int, chat_id: int, text: str, *, parse_mode: str | None = None
    ) -> None:
        bot = self._bots.get(bot_id)
        if bot is None and self._runtime is not None:
            cached = self._runtime._bots.get(bot_id)
            if cached is not None:
                bot = cached[1]
            elif self._config_repo is not None:
                runtime_bot = await self._config_repo.get_runtime_bot(bot_id)
                if runtime_bot is not None and runtime_bot.bot_token_encrypted:
                    bot = await self._runtime.get_bot_client(
                        bot_id, runtime_bot.bot_token_encrypted
                    )
        if bot is None:
            raise RuntimeError(f"No active Telegram bot client for bot_id={bot_id}")
        await bot.send_message(chat_id=chat_id, text=text, parse_mode=parse_mode)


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
        store_worker: StoreJobWorker | None = None,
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
        self._store_worker = store_worker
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
                type(exc).__name__,
            )
            self._invalid_token_by_bot[bot_id] = active_bot.bot_token_encrypted
            return

        offset: int | None = None
        network_attempt = 0
        initialized = False

        try:
            while True:
                try:
                    if not initialized:
                        await bot.delete_webhook(drop_pending_updates=False)
                        profile = await bot.me()
                        try:
                            await self._runtime.sync_menu_commands(
                                bot_id, tenant_id=active_bot.tenant_id
                            )
                        except (TelegramUnauthorizedError, TokenValidationError, InvalidToken):
                            raise
                        except Exception as error:
                            logger.warning(
                                "Starting polling with command sync pending for bot %s (%s).",
                                bot_id,
                                type(error).__name__,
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
                        type(exc).__name__,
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
                if active_bot.commands_pending or (
                    worker.show_api_key_button,
                    worker.store_enabled,
                ) != (
                    active_bot.show_api_key_button,
                    store_enabled,
                ):
                    try:
                        synced = await self._runtime.sync_menu_commands(
                            bot_id, tenant_id=active_bot.tenant_id
                        )
                        if synced:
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
                    except Exception as exc:
                        logger.warning(
                            "Failed to refresh commands for bot %s (%s).",
                            bot_id,
                            type(exc).__name__,
                        )
                continue

            if self._invalid_token_by_bot.get(bot_id) == active_bot.bot_token_encrypted:
                continue

            task = asyncio.create_task(
                self._run_bot_loop(active_bot),
                name=f"resellerbot-poll-{bot_id}",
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
        worker_task: asyncio.Task[None] | None = None
        worker_stop = asyncio.Event()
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
                    self._supplier_sync_loop(), name="resellerbot-supplier-sync"
                )
            if self._store_worker is not None:
                worker_task = asyncio.create_task(
                    self._store_worker.run_forever(worker_stop),
                    name="resellerbot-store-worker",
                )
            while True:
                await asyncio.sleep(self._reconcile_interval)
                await self.reconcile_once()
        finally:
            worker_stop.set()
            for task, label in (
                (worker_task, "Store job worker loop"),
                (sync_task, "Supplier sync loop"),
            ):
                if task is None:
                    continue
                if not task.done():
                    task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    logger.exception("%s exited with error", label)
            await self.stop()
