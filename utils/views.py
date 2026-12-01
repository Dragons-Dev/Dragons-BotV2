from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import discord


class ButtonInfo(discord.ui.View):
    def __init__(self, text: str):
        if len(text) > 80:
            raise discord.ValidationError("Buttons text is limited to 80 characters")
        self.text = text
        super().__init__(timeout=0)

        self.add_item(discord.ui.Button(label=text, disabled=True, style=discord.ButtonStyle.red))


class ButtonConfirm(discord.ui.View):
    def __init__(self, cancel_title: str, author: discord.User | discord.Member | None = None):
        super().__init__(timeout=120, disable_on_timeout=True)
        self.value: bool | None = None
        self.cancel_title: str = cancel_title
        self.author: discord.User | discord.Member | None = author
        self.original_msg: discord.Interaction | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.author is not None and (interaction.user is None or interaction.user.id != self.author.id):
            await interaction.response.send_message("You cannot interact with this confirmation.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.green)
    async def confirm_callback(self, button: discord.ui.Button, interaction: discord.Interaction):
        await interaction.response.defer(invisible=True)
        self.value = True
        self.disable_all_items()
        button.style = discord.ButtonStyle.blurple
        if self.original_msg is not None:
            await self.original_msg.edit(view=self)
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.red)
    async def cancel_callback(self, button: discord.ui.Button, interaction: discord.Interaction):
        await interaction.response.send_message(
            embed=discord.Embed(title=self.cancel_title, color=discord.Color.red(), timestamp=datetime.now(UTC)),
            ephemeral=True,
        )
        self.value = False
        self.disable_all_items()
        button.style = discord.ButtonStyle.blurple
        if self.original_msg is not None:
            await self.original_msg.edit(view=self)
        self.stop()


class PaginationButton(discord.ui.Button):
    def __init__(self, label: str, *, new_page: int, discord_id: int | None = None, disabled: bool = False):
        """
        A button that changes the page of a ContainerPaginator when clicked.
        :param label: The buttons label
        :param new_page: the page the paginator should switch to when this button is clicked
        :param discord_id: a unique identifier for this button, required if you want to disable/enable it later.
        :param disabled: if the button should be disabled (e.g. on the next button on the last page)
        """
        super().__init__(
            label=label,
            style=(discord.ButtonStyle.blurple if not disabled else discord.ButtonStyle.gray),
            id=discord_id,
            disabled=disabled,
        )
        self.new_page = new_page

    async def callback(self, interaction: discord.Interaction):
        view: ContainerPaginator = self.view  # type: ignore[assignment]
        view.set_page(self.new_page)
        await interaction.response.edit_message(view=view.update_view())


class PageSelectModal(discord.ui.Modal):
    def __init__(self, trigger_view: "ContainerPaginator"):
        """
        This modal is triggered by the "Page X/Y" button in the ContainerPaginator.
        It allows the user to input a page number to jump to.
        :param trigger_view: The ContainerPaginator that triggered this modal.
        """
        super().__init__(title="Go to page")
        self.trigger_view: ContainerPaginator = trigger_view
        self.total_pages = len(trigger_view.pages)

        self.page_input = discord.ui.InputText(
            label="Page Number", placeholder=f"Page (1-{self.total_pages})", required=True
        )
        self.add_item(self.page_input)

    async def callback(self, interaction: discord.Interaction):
        raw_value = self.page_input.value
        if raw_value is None:
            await interaction.response.send_message("Please input a valid number.", ephemeral=True)
            return
        try:
            page_number = int(raw_value)
        except (ValueError, TypeError):
            await interaction.response.send_message("Please input a valid number.", ephemeral=True)
            return

        if 1 <= page_number <= self.total_pages:
            self.trigger_view.set_page(page_number - 1)
            self.trigger_view.update_view()
            await interaction.response.edit_message(view=self.trigger_view)
        else:
            await interaction.response.send_message(
                f"Please input a number between 1 and {self.total_pages}.", ephemeral=True
            )


class PageSelectButton(discord.ui.Button):
    def __init__(self, label: str):
        """
        A button that opens a PageSelectModal when clicked, allowing the user to input a page number to jump to.
        :param label: The buttons label, usually something like "Page X/Y".
        """
        super().__init__(label=label, style=discord.ButtonStyle.green)

    async def callback(self, interaction: discord.Interaction):
        view: ContainerPaginator = self.view  # type: ignore[assignment]
        await interaction.response.send_modal(PageSelectModal(trigger_view=view))


class ContainerPaginator(discord.ui.DesignerView):
    def __init__(
        self,
        author: discord.User | discord.Member | None = None,
        *,
        pages: list[discord.ui.Container] | None = None,
    ):
        """
        A view that can hold multiple Containers and display them one at a time with pagination buttons.
        :param author: the user who can interact with this paginator. If None, anyone can interact with it.
        :param pages: the pages this paginator should start with. Each page is a Container.
        """
        super().__init__(timeout=120, disable_on_timeout=True)
        self.author: discord.User | discord.Member | None = author
        self.current_page = 0
        self.pages: list[discord.ui.Container] = []
        if pages:
            for page in pages:
                self.add_page(page)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.author is not None and (interaction.user is None or interaction.user.id != self.author.id):
            await interaction.response.send_message("You cannot interact with this paginator.", ephemeral=True)
            return False
        return True

    @staticmethod
    def _count_components(container: discord.ui.Container) -> int:
        total_components = 0
        for item in container.walk_items():
            if isinstance(item, discord.ui.ActionRow):
                total_components += len(item.children)
            elif isinstance(item, (discord.ui.Section, discord.ui.MediaGallery)):
                total_components += len(item.items)
            else:
                total_components += 1
        return total_components

    def add_page(self, container: discord.ui.Container) -> None:
        """
        Add a page to this paginator. Each page is a Container.
        :param container: ``discord.ui.Container`` to append to this paginator
        """
        total_components = self._count_components(container)
        if total_components + 6 > 40:  # Reserve 6 components for actionrow + pagination buttons
            raise ValueError(f"{container} has too many components ({total_components}) limit is 40!")
        self.pages.append(container)

    def set_page(self, page: int) -> None:
        """
        Set the current page of this paginator. Call update_view after this to see the changes.
        :param page: the page index in range len(pages) you want to switch to
        """
        if not self.pages:
            raise IndexError("Cannot set page on an empty ContainerPaginator.")
        if not 0 <= page < len(self.pages):
            raise IndexError(f"Page index {page} out of range (0..{len(self.pages) - 1}).")
        self.current_page = page

    def _add_pagination_buttons(self) -> None:
        """Add pagination buttons to the view below the current page's container."""
        if len(self.pages) > 1:
            first = PaginationButton("First", new_page=0, discord_id=100, disabled=(self.current_page == 0))
            prev = PaginationButton(
                "Previous", new_page=self.current_page - 1, discord_id=101, disabled=(self.current_page == 0)
            )
            page_select = PageSelectButton(f"Page {self.current_page + 1}/{len(self.pages)}")
            next_ = PaginationButton(
                "Next",
                new_page=self.current_page + 1,
                discord_id=102,
                disabled=(self.current_page == len(self.pages) - 1),
            )
            last = PaginationButton(
                "Last",
                new_page=len(self.pages) - 1,
                discord_id=103,
                disabled=(self.current_page == len(self.pages) - 1),
            )
            action_row: discord.ui.ActionRow[Any] = discord.ui.ActionRow(first, prev, page_select, next_, last)
            self.add_item(action_row)

    def update_view(self) -> "ContainerPaginator":
        """
        Clear the view and add the current page's container and pagination buttons again.
        :return: the updated view itself
        """
        if not self.pages:
            raise IndexError("Cannot update view on an empty ContainerPaginator.")
        if not 0 <= self.current_page < len(self.pages):
            self.current_page = max(0, min(self.current_page, len(self.pages) - 1))
        self.clear_items()
        self.add_item(self.pages[self.current_page])
        self._add_pagination_buttons()
        return self


class CallbackButton(discord.ui.Button):
    def __init__(
        self,
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.secondary,
        label: str | None = None,
        disabled: bool = False,
        custom_id: str | None = None,
        url: str | None = None,
        emoji: str | discord.Emoji | discord.PartialEmoji | None = None,
        sku_id: int | None = None,
        row: int | None = None,
        id: int | None = None,
        callback: Callable[[discord.Interaction], Awaitable[Any]] | None = None,
    ):
        """
        callback: An async callable taking the interaction that triggered the button press.
        """
        super().__init__(
            label=label,
            style=style,
            disabled=disabled,
            custom_id=custom_id,
            url=url,
            emoji=emoji,
            sku_id=sku_id,
            row=row,
            id=id,
        )
        if callback is None:
            raise ValueError("callback must be provided for CallbackButton")
        self._callback = callback

    async def callback(self, interaction: discord.Interaction) -> None:
        await self._callback(interaction)
