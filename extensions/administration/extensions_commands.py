import asyncio
import json
import os
from pathlib import Path
import tempfile

import discord
from discord.ext import commands

from utils import NON_EXTENSION_MODULES, Bot, CustomLogger

EXTENSIONS_DIR = Path("./extensions")
DISABLED_STORE_PATH = Path("./assets/disabled.json")
BLACKLIST = frozenset({"extensions_commands", "internal", "__pycache__", *NON_EXTENSION_MODULES})


def _list_extension_folders() -> list[str]:
    if not EXTENSIONS_DIR.is_dir():
        return []
    return sorted(
        entry.name
        for entry in EXTENSIONS_DIR.iterdir()
        if entry.is_dir() and not entry.name.startswith("_") and entry.name not in BLACKLIST
    )


def _is_valid_segment(name: str) -> bool:
    if not name or name in BLACKLIST:
        return False
    return "/" not in name and "\\" not in name and ".." not in name


def _list_extensions_in_folder(folder_name: str) -> list[str]:
    allowed_folders = set(_list_extension_folders())
    if not _is_valid_segment(folder_name) or folder_name not in allowed_folders:
        return []
    target_dir = EXTENSIONS_DIR / folder_name
    if not target_dir.is_dir():
        return []
    extensions = [
        entry.name.removesuffix(".py")
        for entry in target_dir.iterdir()
        if entry.is_file() and entry.name.endswith(".py") and not entry.name.startswith("_")
    ]
    return sorted(ext for ext in extensions if ext not in BLACKLIST)


async def folder(ctx: discord.AutocompleteContext) -> list[str]:
    if ctx.interaction.user is None or not await ctx.bot.is_owner(ctx.interaction.user):
        return []
    entered = (ctx.value or "").lower()
    folders = await asyncio.to_thread(_list_extension_folders)
    return [name for name in folders if entered in name.lower()][:25]


async def extension(ctx: discord.AutocompleteContext) -> list[str]:
    if ctx.interaction.user is None or not await ctx.bot.is_owner(ctx.interaction.user):
        return []
    selected_folder: str | None = ctx.options.get("folder")
    if not selected_folder:
        return ["Please select a folder first"]
    entered = (ctx.value or "").lower()
    extensions = await asyncio.to_thread(_list_extensions_in_folder, selected_folder)
    return [ext for ext in extensions if entered in ext.lower()][:25]


def _read_extension_store(store_path: Path) -> dict[str, bool]:
    with store_path.open(encoding="utf-8") as file_obj:
        data = json.load(file_obj)
    if not isinstance(data, dict):
        raise ValueError("Extension store JSON must be an object.")
    return data


def _write_extension_store_atomic(store_path: Path, data: dict[str, bool]) -> None:
    store_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=store_path.parent,
            prefix=".disabled.",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = tmp_file.name
            json.dump(data, tmp_file, indent=4)
            tmp_file.write("\n")
        os.replace(tmp_path, store_path)
    except Exception:
        if tmp_path is not None and os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


class ExtensionsCommands(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)
        self._store_lock = asyncio.Lock()

    async def _set_extension_state(
        self,
        ctx: discord.ApplicationContext,
        folder_name: str,
        extension_name: str,
        *,
        enabled: bool,
    ) -> None:
        clean_ext = extension_name.removesuffix(".py")
        allowed_folders = await asyncio.to_thread(_list_extension_folders)
        if not _is_valid_segment(folder_name) or folder_name not in allowed_folders or not _is_valid_segment(clean_ext):
            await ctx.respond("The selected extension doesn't exist.", ephemeral=True)
            return

        path = f"extensions.{folder_name}.{clean_ext}"
        async with self._store_lock:
            try:
                extension_store = await asyncio.to_thread(_read_extension_store, DISABLED_STORE_PATH)
            except (OSError, ValueError) as exc:
                self.logger.error(f"Failed to read extension store: {exc}")
                await ctx.respond("Could not read extension configuration.", ephemeral=True)
                return

            if path not in extension_store:
                await ctx.respond(f"The selected extension `{path}` doesn't exist.", ephemeral=True)
                return

            extension_store[path] = enabled
            try:
                await asyncio.to_thread(_write_extension_store_atomic, DISABLED_STORE_PATH, extension_store)
            except OSError as exc:
                self.logger.error(f"Failed to write extension store: {exc}")
                await ctx.respond("Could not save extension configuration.", ephemeral=True)
                return

        if enabled:
            self.logger.info(f"Extension {path} has been enabled and will be active after restart.")
            await ctx.respond(
                f"✅ `{path}` has been marked as activated and will be active after restart.",
                ephemeral=True,
            )
        else:
            self.logger.info(f"Extension: {path} has been disabled and will not be loaded on the next restart.")
            await ctx.respond(
                f"🚫 `{folder_name}.{clean_ext}` has been marked as deactivated and will not be loaded on the next restart.",
                ephemeral=True,
            )

    @commands.slash_command(name="activate_extension", description="Activate a selected Extension")
    @discord.option(autocomplete=folder, name="folder", description="Select the Folder", required=True)
    @discord.option(
        autocomplete=extension, name="extension", description="Select the Extension to activate", required=True
    )
    @commands.is_owner()
    async def activate_extension(self, ctx: discord.ApplicationContext, folder: str, extension: str) -> None:
        await self._set_extension_state(ctx, folder, extension, enabled=True)

    @commands.slash_command(name="deactivate_extension", description="Deactivate a selected Extension")
    @discord.option(autocomplete=folder, name="folder", description="Select the Folder", required=True)
    @discord.option(
        autocomplete=extension, name="extension", description="Select the Extension to deactivate", required=True
    )
    @commands.is_owner()
    async def deactivate_extension(self, ctx: discord.ApplicationContext, folder: str, extension: str) -> None:
        await self._set_extension_state(ctx, folder, extension, enabled=False)


def setup(client: Bot) -> None:
    client.add_cog(ExtensionsCommands(client))
