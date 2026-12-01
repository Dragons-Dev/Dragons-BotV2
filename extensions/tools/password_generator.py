import secrets
import string

import discord
from discord.ext import commands
from discord.utils import escape_markdown

from utils import Bot, CustomLogger

MIN_PASSWORD_LENGTH = 1
MAX_PASSWORD_LENGTH = 512


class PasswordSelector(discord.ui.Select):
    def __init__(self, length: int) -> None:
        self.length = length
        options = [
            discord.SelectOption(
                label="Upper-case Letters", description="Password will contain Upper-case letters.", value="uppercase"
            ),
            discord.SelectOption(
                label="Lower-case Letters", description="Password will contain lower-case letters.", value="lowercase"
            ),
            discord.SelectOption(label="Numbers", description="Password will contain numbers.", value="numbers"),
            discord.SelectOption(
                label="Punctuation", description="Password will contain punctuation.", value="punctuation"
            ),
        ]
        super().__init__(
            options=options,
            min_values=1,
            max_values=4,
            placeholder="Select all elements your password should contain!",
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        selected = self.values or []
        choices = ""
        if "uppercase" in selected:
            choices += string.ascii_uppercase
        if "lowercase" in selected:
            choices += string.ascii_lowercase
        if "numbers" in selected:
            choices += string.digits
        if "punctuation" in selected:
            choices += string.punctuation

        if not choices:
            await interaction.response.send_message(
                "Please select at least one character set.",
                ephemeral=True,
            )
            return

        length = max(MIN_PASSWORD_LENGTH, min(self.length, MAX_PASSWORD_LENGTH))
        pw = "".join(secrets.choice(choices) for _ in range(length))
        await interaction.response.send_message(escape_markdown(pw), ephemeral=True)


class PasswordView(discord.ui.View):
    def __init__(self, length: int) -> None:
        self.length = length
        super().__init__(timeout=30, disable_on_timeout=True)
        self.add_item(PasswordSelector(length=self.length))


class PasswordGenerator(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)

    @commands.slash_command(
        name="generate_password",
        description="Generate a random password.",
        contexts={
            discord.InteractionContextType.guild,
            discord.InteractionContextType.bot_dm,
            discord.InteractionContextType.private_channel,
        },
    )
    @discord.option(
        name="length",
        default=16,
        required=False,
        type=discord.SlashCommandOptionType.integer,
        min_value=MIN_PASSWORD_LENGTH,
        max_value=MAX_PASSWORD_LENGTH,
        description="The length of the generated password.",
        parameter_name="length",
    )
    async def generate_password(self, ctx: discord.ApplicationContext, length: int) -> None:
        if length < MIN_PASSWORD_LENGTH or length > MAX_PASSWORD_LENGTH:
            await ctx.response.send_message(
                f"Password length must be between {MIN_PASSWORD_LENGTH} and {MAX_PASSWORD_LENGTH}.",
                ephemeral=True,
            )
            return
        view = PasswordView(length=length)
        await ctx.response.send_message(
            "Please select all elements your password should contain!", ephemeral=True, view=view
        )


def setup(client: Bot) -> None:
    client.add_cog(PasswordGenerator(client))
