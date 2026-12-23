import base64
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.methods import (
    AnswerCallbackQuery,
    EditMessageReplyMarkup,
    GetChatMember,
    SendMessage,
    SendPhoto,
)
from aiogram.types import (
    BufferedInputFile,
    ChatMemberLeft,
    ChatMemberMember,
    ChatMemberRestricted,
    Message,
    PhotoSize,
    User,
)
from db_helpers import prepare_test_database
from sqlalchemy.ext.asyncio import async_sessionmaker

from resellerbot_studio.bot.context import (
    BannerFileIdCache,
    BotContext,
    DatabaseBotContextLoader,
    decode_banner_data_url,
)
from resellerbot_studio.bot.dispatcher import create_dispatcher
from resellerbot_studio.bot.keyboards import main_menu_keyboard, quick_menu_keyboard
from resellerbot_studio.bot.localization import (
    API_DISABLED_TEXT,
    CHANNEL_GATE_TEXT,
    STORE_DISABLED_TEXT,
    language_prompt,
    support_page_text,
)
from resellerbot_studio.db.catalog import CatalogRepository
from resellerbot_studio.db.engine import database_engine
from resellerbot_studio.db.migrations import upgrade_database
from resellerbot_studio.db.models import BotInstance, BotSetting, Tenant

VALID_PNG_B64 = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16).decode("ascii")
VALID_PNG_DATA_URL = f"data:image/png;base64,{VALID_PNG_B64}"
VALID_JPEG_DATA_URL = "data:image/jpeg;base64," + base64.b64encode(
    b"\xff\xd8\xff\xe0" + b"\x00" * 16
).decode("ascii")
VALID_WEBP_DATA_URL = "data:image/webp;base64," + base64.b64encode(
    b"RIFF\x10\x00\x00\x00WEBP" + b"\x00" * 8
).decode("ascii")


class _MemoryUsers:
    def __init__(self, language: str | None = None) -> None:
        self.language = language

    async def get_language(self, telegram_user_id: int) -> str | None:
        return self.language

    async def set_language(self, telegram_user_id: int, language: str) -> None:
        self.language = language


def _message_update(text: str, user_id: int = 42, chat_type: str = "private") -> dict:
    entities = (
        [{"offset": 0, "length": len(text.split()[0]), "type": "bot_command"}]
        if text.startswith("/")
        else []
    )
    return {
        "update_id": 1,
        "message": {
            "message_id": 10,
            "date": 1760000000,
            "chat": {"id": user_id if chat_type == "private" else -100, "type": chat_type},
            "from": {"id": user_id, "is_bot": False, "first_name": "Customer"},
            "text": text,
            "entities": entities,
        },
    }


def _callback_update(
    data: str, user_id: int = 42, *, with_photo: bool = False, text: str | None = "Menu"
) -> dict:
    msg: dict = {
        "message_id": 11,
        "date": 1760000000,
        "chat": {"id": user_id, "type": "private"},
        "from": {"id": 999, "is_bot": True, "first_name": "Bot"},
    }
    if with_photo:
        msg["photo"] = [{"file_id": "photo-1", "file_unique_id": "u1", "width": 100, "height": 100}]
        msg["caption"] = "Banner"
    elif text is not None:
        msg["text"] = text
    return {
        "update_id": 1,
        "callback_query": {
            "id": "cb-1",
            "from": {
                "id": user_id,
                "is_bot": False,
                "first_name": "Customer",
                "username": "cust",
            },
            "chat_instance": "chat-1",
            "data": data,
            "message": msg,
        },
    }


class BotContextUnitTests(IsolatedAsyncioTestCase):
    def test_context_properties_parsing_and_fallbacks(self) -> None:
        ctx = BotContext(
            name="Fallback Name",
            shop_name="  Shop Brand  ",
            telegram_support="https://t.me/Alice_1/, @Bob_2; t.me/Alice_1 invalid! ab",
            zalo_support=" 0912345678 ",
            channel_link="@news_hub",
            chat_id_or_username="-1001234567890",
        )
        self.assertEqual(ctx.display_name, "Shop Brand")
        self.assertEqual(ctx.telegram_support_handles, ("Alice_1", "Bob_2"))
        self.assertEqual(ctx.zalo_support_phone, "0912345678")
        self.assertEqual(ctx.channel_url, "https://t.me/news_hub")
        self.assertEqual(ctx.channel_display_label, "@news_hub")
        self.assertEqual(ctx.channel_gate_target, -1001234567890)

        fallback_ctx = BotContext(
            name="Named Bot",
            shop_name="   ",
            zalo_support="12345",
            channel_link="",
            chat_id_or_username="@public_chan",
        )
        self.assertEqual(fallback_ctx.display_name, "Named Bot")
        self.assertIsNone(fallback_ctx.zalo_support_phone)
        self.assertEqual(fallback_ctx.channel_url, "https://t.me/public_chan")
        self.assertEqual(fallback_ctx.channel_display_label, "@public_chan")
        self.assertEqual(fallback_ctx.channel_gate_target, "@public_chan")

        invite_ctx = BotContext(
            channel_link="https://t.me/+SecretInviteCode",
            chat_id_or_username="https://t.me/+SecretInviteCode",
        )
        self.assertEqual(invite_ctx.channel_url, "https://t.me/+SecretInviteCode")
        self.assertEqual(invite_ctx.channel_display_label, "https://t.me/+SecretInviteCode")
        self.assertIsNone(invite_ctx.channel_gate_target)

    def test_decode_banner_data_url_validates_format_magic_and_size(self) -> None:
        for data_url, expected_name in (
            (VALID_PNG_DATA_URL, "banner.png"),
            (VALID_JPEG_DATA_URL, "banner.jpg"),
            (VALID_WEBP_DATA_URL, "banner.webp"),
        ):
            decoded = decode_banner_data_url(data_url)
            self.assertIsNotNone(decoded)
            self.assertEqual(decoded[1], expected_name)

        self.assertEqual(
            decode_banner_data_url(VALID_PNG_DATA_URL, "hero.png")[1],
            "hero.png",
        )
        # Wrong magic bytes for png
        bad_magic = "data:image/png;base64," + base64.b64encode(b"not-a-png").decode("ascii")
        self.assertIsNone(decode_banner_data_url(bad_magic))
        # Unsupported mime
        self.assertIsNone(decode_banner_data_url("data:image/gif;base64,R0lGODlh"))
        # Oversized payload (> 512_000 bytes)
        oversized = "data:image/png;base64," + base64.b64encode(
            b"\x89PNG\r\n\x1a\n" + b"\x00" * 512_001
        ).decode("ascii")
        self.assertIsNone(decode_banner_data_url(oversized))

    def test_banner_file_id_cache_lru_eviction(self) -> None:
        cache = BannerFileIdCache(max_entries=2)
        cache.set(1, "h1", "f1")
        cache.set(1, "h2", "f2")
        self.assertEqual(cache.get(1, "h1"), "f1")  # h1 becomes MRU
        cache.set(1, "h3", "f3")  # evicts h2
        self.assertIsNone(cache.get(1, "h2"))
        self.assertEqual(cache.get(1, "h1"), "f1")
        self.assertEqual(cache.get(1, "h3"), "f3")
        cache.delete(1, "h1")
        self.assertIsNone(cache.get(1, "h1"))

    async def test_database_context_loads_catalog_grid_settings(self) -> None:
        url = await prepare_test_database(self, "context_loader.db")
        engine = await self.enterAsyncContext(database_engine(url))
        await upgrade_database(engine)
        sessions = async_sessionmaker(engine)

        async with sessions.begin() as session:
            tenant = Tenant(slug="t1", name="Tenant One")
            session.add(tenant)
            await session.flush()
            bot_with_settings = BotInstance(
                tenant_id=tenant.id,
                name="Store Bot",
                slug="store-bot",
                status="active",
                owner_telegram_id=101,
                enabled_modules=["store"],
            )
            bot_no_settings = BotInstance(
                tenant_id=tenant.id,
                name="Bare Bot",
                slug="bare-bot",
                status="paused",
                owner_telegram_id=202,
                enabled_modules=[],
            )
            session.add_all([bot_with_settings, bot_no_settings])
            await session.flush()
            session.add(
                BotSetting(
                    bot_id=bot_with_settings.id,
                    shop_name="Custom Shop",
                    tagline="Fast & safe",
                    telegram_support="@helper",
                    zalo_support="0909000111",
                    require_channel_join=True,
                    show_api_key_button=False,
                    catalog_category_rows=3,
                    catalog_category_columns=4,
                    category_colors={"in_stock": "primary", "empty": "danger"},
                    completion_templates={},
                )
            )
            bot_with_settings_id = bot_with_settings.id
            bot_no_settings_id = bot_no_settings.id

        loader = DatabaseBotContextLoader(sessions)
        ctx1 = await loader.load_bot_context(bot_with_settings_id)
        self.assertIsNotNone(ctx1)
        self.assertEqual(ctx1.display_name, "Custom Shop")
        self.assertEqual(ctx1.owner_telegram_id, 101)
        self.assertTrue(ctx1.require_channel_join)
        self.assertFalse(ctx1.show_api_key_button)
        self.assertEqual(ctx1.catalog_category_rows, 3)
        self.assertEqual(ctx1.catalog_category_columns, 4)
        self.assertEqual(ctx1.category_colors.style(True), "primary")
        self.assertEqual(ctx1.category_colors.style(None), "danger")

        ctx2 = await loader.load_bot_context(bot_no_settings_id)
        self.assertIsNotNone(ctx2)
        self.assertEqual(ctx2.display_name, "Bare Bot")
        self.assertEqual(ctx2.status, "paused")
        self.assertEqual(ctx2.enabled_modules, ())
        self.assertEqual(ctx2.catalog_category_rows, 4)
        self.assertEqual(ctx2.catalog_category_columns, 2)
        self.assertEqual(ctx2.category_colors.style(True), "success")
        self.assertIsNone(ctx2.category_colors.style(None))

        self.assertIsNone(await loader.load_bot_context(9999))


class DynamicBotBehaviorTests(IsolatedAsyncioTestCase):
    async def _run(
        self,
        ctx: BotContext,
        update: dict,
        *,
        users: _MemoryUsers | None = None,
        banner_cache: BannerFileIdCache | None = None,
        side_effect=None,
    ) -> list[object]:
        requests: list[object] = []
        catalog = AsyncMock(spec=CatalogRepository)
        catalog.list_categories.return_value = []
        dispatcher = create_dispatcher(
            users or _MemoryUsers("en"),
            catalog,
            bot_context=ctx,
            banner_cache=banner_cache,
        )

        def _default_handler(method, **kwargs):
            requests.append(method)
            if side_effect is not None:
                return side_effect(method, requests)
            if isinstance(method, SendPhoto):
                return Message.model_validate(
                    {
                        "message_id": 50,
                        "date": 1760000000,
                        "chat": {"id": 42, "type": "private"},
                        "photo": [
                            PhotoSize(
                                file_id="cached-file-id",
                                file_unique_id="u-cached",
                                width=100,
                                height=100,
                            ).model_dump()
                        ],
                    },
                    context={"bot": bot},
                )
            return True

        async with Bot("123:test") as bot:
            with patch.object(Bot, "__call__", new_callable=AsyncMock) as telegram:
                telegram.side_effect = _default_handler
                await dispatcher.feed_raw_update(bot, update)
        return requests

    async def test_banner_upload_caches_file_id_and_falls_back_on_bad_cache(self) -> None:
        cache = BannerFileIdCache()
        ctx = BotContext(
            shop_name="Banner Shop",
            banner_data_url=VALID_PNG_DATA_URL,
            banner_file_name="hero.png",
        )
        first = await self._run(ctx, _message_update("/start"), banner_cache=cache)
        self.assertEqual(len(first), 1)
        self.assertIsInstance(first[0], SendPhoto)
        self.assertIsInstance(first[0].photo, BufferedInputFile)
        self.assertEqual(cache.get(ctx.bot_id, ctx.banner_hash), "cached-file-id")

        # Second call reuses cached file_id string
        second = await self._run(ctx, _message_update("/start"), banner_cache=cache)
        self.assertEqual(len(second), 1)
        self.assertIsInstance(second[0], SendPhoto)
        self.assertEqual(second[0].photo, "cached-file-id")

        # Stale cached file_id triggers eviction + re-upload
        def _reject_cached(method, reqs):
            if isinstance(method, SendPhoto) and method.photo == "cached-file-id":
                raise TelegramBadRequest(method=method, message="Bad Request: wrong file_id")
            return Message.model_validate(
                {
                    "message_id": 51,
                    "date": 1760000000,
                    "chat": {"id": 42, "type": "private"},
                    "photo": [
                        {
                            "file_id": "fresh-file-id",
                            "file_unique_id": "u-fresh",
                            "width": 100,
                            "height": 100,
                        }
                    ],
                },
                context={"bot": None},
            )

        third = await self._run(
            ctx, _message_update("/start"), banner_cache=cache, side_effect=_reject_cached
        )
        self.assertTrue(any(isinstance(m, SendPhoto) for m in third))
        self.assertEqual(cache.get(ctx.bot_id, ctx.banner_hash), "fresh-file-id")

    async def test_long_caption_splits_banner_and_text_and_photo_edit_sends_new_message(
        self,
    ) -> None:
        ctx = BotContext(
            shop_name="Long Shop",
            tagline="X" * 1100,
            banner_data_url=VALID_PNG_DATA_URL,
        )
        requests = await self._run(ctx, _message_update("/start"))
        self.assertEqual(len(requests), 2)
        self.assertIsInstance(requests[0], SendPhoto)
        self.assertIsNone(requests[0].caption)
        self.assertIsInstance(requests[1], SendMessage)
        self.assertIn("Long Shop", requests[1].text)

        # Callback from a photo message sends a new SendMessage instead of edit_text
        cb_requests = await self._run(ctx, _callback_update("menu:profile", with_photo=True))
        self.assertIsInstance(cb_requests[0], AnswerCallbackQuery)
        self.assertIsInstance(cb_requests[1], SendMessage)
        self.assertIn("Telegram: @cust", cb_requests[1].text)

    async def test_support_page_zalo_custom_message_and_empty_state(self) -> None:
        empty_ctx = BotContext(shop_name="Empty Support")
        self.assertEqual(
            support_page_text("en", empty_ctx, "support"),
            "Support contacts are not configured yet.",
        )

        zalo_ctx = BotContext(
            shop_name="Zalo Shop",
            telegram_support="@agent1",
            zalo_support="0987654321",
            custom_support_message="Reach out 24/7.",
        )
        text = support_page_text("en", zalo_ctx, "support")
        self.assertIn("Reach out 24/7.", text)
        self.assertIn("📱 Zalo: 0987654321", text)

        # Already inside custom_support_message -> not duplicated
        dup_ctx = BotContext(
            zalo_support="0987654321",
            custom_support_message="Call Zalo 0987654321 anytime.",
        )
        self.assertEqual(
            support_page_text("en", dup_ctx, "support"),
            "Call Zalo 0987654321 anytime.",
        )

        requests = await self._run(zalo_ctx, _callback_update("menu:support"))
        edit = requests[1]
        urls = [
            btn.url
            for row in edit.reply_markup.inline_keyboard
            for btn in row
            if btn.url is not None
        ]
        self.assertEqual(urls, ["https://t.me/agent1", "https://zalo.me/0987654321"])

    async def test_channel_hidden_and_api_button_disabled(self) -> None:
        ctx = BotContext(shop_name="Minimal", show_api_key_button=False)
        self.assertNotIn("Channel", language_prompt(ctx))

        quick = quick_menu_keyboard("en", show_api_key_button=False, store_enabled=True)
        quick_labels = [btn.text for row in quick.keyboard for btn in row]
        self.assertNotIn("🔗 API", quick_labels)

        inline = main_menu_keyboard("en", ctx)
        inline_callbacks = [btn.callback_data for row in inline.inline_keyboard for btn in row]
        inline_urls = [btn.url for row in inline.inline_keyboard for btn in row if btn.url]
        self.assertNotIn("menu:api", inline_callbacks)
        self.assertEqual(inline_urls, [])

        cmd_req = await self._run(ctx, _message_update("/api"))
        self.assertEqual(cmd_req[0].text, API_DISABLED_TEXT["en"])

        cb_req = await self._run(ctx, _callback_update("menu:api"))
        self.assertTrue(cb_req[0].show_alert)
        self.assertEqual(cb_req[0].text, API_DISABLED_TEXT["en"])

    async def test_store_disabled_hides_items_and_rejects_store_routes(self) -> None:
        ctx = BotContext(shop_name="No Store", enabled_modules=())
        quick = quick_menu_keyboard("en", show_api_key_button=True, store_enabled=False)
        quick_labels = [btn.text for row in quick.keyboard for btn in row]
        self.assertEqual(quick_labels, ["💬 Support", "🔗 API", "🎫 Warranty"])

        inline = main_menu_keyboard("en", ctx)
        inline_callbacks = [btn.callback_data for row in inline.inline_keyboard for btn in row]
        self.assertNotIn("menu:shop", inline_callbacks)
        self.assertNotIn("menu:wallet", inline_callbacks)
        self.assertNotIn("menu:orders", inline_callbacks)

        for cmd in ("/products", "/wallet"):
            req = await self._run(ctx, _message_update(cmd))
            self.assertEqual(req[0].text, STORE_DISABLED_TEXT["en"])

        for cb in ("menu:shop", "menu:wallet", "menu:orders", "catalog:c:0:0:0"):
            req = await self._run(ctx, _callback_update(cb))
            self.assertTrue(req[0].show_alert)
            self.assertEqual(req[0].text, STORE_DISABLED_TEXT["en"])

    async def test_channel_gate_blocks_non_members_allows_owner_verifies_and_fails_open(
        self,
    ) -> None:
        ctx = BotContext(
            shop_name="Gated Shop",
            owner_telegram_id=999,
            channel_link="https://t.me/gated_channel",
            require_channel_join=True,
        )

        # Non-member blocked
        test_user = User(id=42, is_bot=False, first_name="U")

        def _not_member(method, reqs):
            if isinstance(method, GetChatMember):
                return ChatMemberLeft(user=test_user)
            return True

        blocked = await self._run(ctx, _message_update("/start"), side_effect=_not_member)
        self.assertIsInstance(blocked[1], SendMessage)
        self.assertIn("@gated_channel", blocked[1].text)
        gate_buttons = [btn for row in blocked[1].reply_markup.inline_keyboard for btn in row]
        self.assertEqual(gate_buttons[0].url, "https://t.me/gated_channel")
        self.assertEqual(gate_buttons[1].callback_data, "gate:check")

        # gate:check still not joined -> alert
        still_out = await self._run(ctx, _callback_update("gate:check"), side_effect=_not_member)
        self.assertIsInstance(still_out[1], AnswerCallbackQuery)
        self.assertTrue(still_out[1].show_alert)
        self.assertEqual(still_out[1].text, CHANNEL_GATE_TEXT["en"]["still_not_joined"])

        # gate:check joined -> removes markup and welcomes user
        def _is_member(method, reqs):
            if isinstance(method, GetChatMember):
                return ChatMemberMember(user=test_user)
            return True

        verified = await self._run(ctx, _callback_update("gate:check"), side_effect=_is_member)
        self.assertTrue(any(isinstance(m, EditMessageReplyMarkup) for m in verified))
        welcome = next(m for m in verified if isinstance(m, SendMessage))
        self.assertIn("Welcome to Gated Shop", welcome.text)

        # Owner bypasses gate without GetChatMember
        owner_reqs = await self._run(
            ctx, _message_update("/start", user_id=999), side_effect=_not_member
        )
        self.assertFalse(any(isinstance(m, GetChatMember) for m in owner_reqs))
        self.assertIn("Welcome to Gated Shop", owner_reqs[0].text)

        # Restricted with is_member=True passes
        def _restricted_member(method, reqs):
            if isinstance(method, GetChatMember):
                return ChatMemberRestricted(
                    user=test_user,
                    is_member=True,
                    can_send_messages=False,
                    can_send_audios=False,
                    can_send_documents=False,
                    can_send_photos=False,
                    can_send_videos=False,
                    can_send_video_notes=False,
                    can_send_voice_notes=False,
                    can_send_polls=False,
                    can_send_other_messages=False,
                    can_add_web_page_previews=False,
                    can_change_info=False,
                    can_invite_users=False,
                    can_pin_messages=False,
                    can_manage_topics=False,
                    can_react_to_messages=False,
                    can_edit_tag=False,
                    until_date=0,
                )
            return True

        allowed = await self._run(ctx, _message_update("/start"), side_effect=_restricted_member)
        self.assertIn("Welcome to Gated Shop", allowed[1].text)

        # Restricted with is_member=False is blocked
        def _restricted_non_member(method, reqs):
            if isinstance(method, GetChatMember):
                return ChatMemberRestricted(
                    user=test_user,
                    is_member=False,
                    can_send_messages=False,
                    can_send_audios=False,
                    can_send_documents=False,
                    can_send_photos=False,
                    can_send_videos=False,
                    can_send_video_notes=False,
                    can_send_voice_notes=False,
                    can_send_polls=False,
                    can_send_other_messages=False,
                    can_add_web_page_previews=False,
                    can_change_info=False,
                    can_invite_users=False,
                    can_pin_messages=False,
                    can_manage_topics=False,
                    can_react_to_messages=False,
                    can_edit_tag=False,
                    until_date=0,
                )
            return True

        blocked_restricted = await self._run(
            ctx, _message_update("/start"), side_effect=_restricted_non_member
        )
        self.assertIn("@gated_channel", blocked_restricted[1].text)

        # Fail-open on TelegramForbiddenError
        def _forbidden(method, reqs):
            if isinstance(method, GetChatMember):
                raise TelegramForbiddenError(
                    method=method, message="Forbidden: bot is not a member"
                )
            return True

        fail_open = await self._run(ctx, _message_update("/start"), side_effect=_forbidden)
        self.assertIn("Welcome to Gated Shop", fail_open[1].text)

    async def test_inactive_or_missing_bot_is_ignored_and_dynamic_admin_follows_context(
        self,
    ) -> None:
        paused_ctx = BotContext(bot_id=7, status="paused")
        ignored = await self._run(paused_ctx, _message_update("/start"))
        self.assertEqual(ignored, [])

        # Dynamic context loader changes owner at runtime
        class _MutableLoader:
            def __init__(self) -> None:
                self.context = BotContext(
                    bot_id=1, owner_telegram_id=100, enabled_modules=("store",)
                )

            async def load_bot_context(self, bot_id: int) -> BotContext | None:
                return self.context if bot_id == 1 else None

        loader = _MutableLoader()
        dispatcher = create_dispatcher(
            _MemoryUsers("en"),
            AsyncMock(spec=CatalogRepository),
            context_loader=loader,
        )
        requests: list[object] = []
        async with Bot("123:test") as bot:
            with patch.object(Bot, "__call__", new_callable=AsyncMock) as telegram:
                telegram.side_effect = lambda m, **kw: requests.append(m) or True
                await dispatcher.feed_raw_update(bot, _message_update("/admin", user_id=200))
                self.assertEqual(requests, [])
                loader.context = BotContext(
                    bot_id=1, owner_telegram_id=200, enabled_modules=("store",)
                )
                await dispatcher.feed_raw_update(bot, _message_update("/admin", user_id=200))
                self.assertEqual(len(requests), 1)
                self.assertIsInstance(requests[0], SendMessage)
                self.assertIn("Store Admin", requests[0].text)
