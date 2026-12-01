import io

import discord
from discord.ext import commands

from utils import Bot, CustomLogger

nato_alphabet = {
    "a": "ALPHA",
    "b": "BRAVO",
    "c": "CHARLIE",
    "d": "DELTA",
    "e": "ECHO",
    "f": "FOXTROT",
    "g": "GOLF",
    "h": "HOTEL",
    "i": "INDIA",
    "j": "JULIET",
    "k": "KILO",
    "l": "LIMA",
    "m": "MIKE",
    "n": "NOVEMBER",
    "o": "OSCAR",
    "p": "PAPA",
    "q": "QUEBEC",
    "r": "ROMEO",
    "s": "SIERRA",
    "t": "TANGO",
    "u": "UNIFORM",
    "v": "VICTOR",
    "w": "WHISKEY",
    "x": "XRAY",
    "y": "YANKEE",
    "z": "ZULU",
    "ä": "ALPHA-ECHO",
    "ö": "OSCAR-ECHO",
    "ü": "UNIFORM-ECHO",
}


class NatoTranslator(commands.Cog):
    def __init__(self, client: Bot) -> None:
        self.client: Bot = client
        self.logger = CustomLogger(self.qualified_name, self.client.boot_time)

    @commands.slash_command(
        name="nato-translator",
        description="Translates an input into the Nato alphabet",
        contexts={
            discord.InteractionContextType.guild,
            discord.InteractionContextType.bot_dm,
            discord.InteractionContextType.private_channel,
        },
    )
    @discord.option(
        "input",
        input_type=str,
        description="The word or sentence you want to translate into Nato Alphabet.",
        parameter_name="text",
    )
    async def nato_translator(
        self,
        ctx: discord.ApplicationContext,
        text: str,
    ) -> None:
        """
        Takes an input from the command and translates every single letter to the nato alphabet. Ignores numbers and
        unknown characters. If the output is longer than 2000 Characters long it's sent back as a file else as embed.
        """
        output: list[str] = []
        for letter in text:
            if letter.isdigit():
                output.append(letter)
            elif letter == " ":
                output.append("|")
            else:
                translated = nato_alphabet.get(letter.lower())
                if translated is not None:
                    output.append(translated)
                else:
                    self.logger.debug(f"{letter!r} is not supported in NATO ALPHABET")

        out = " ".join(output)
        if not out:
            await ctx.response.send_message(
                "No translatable characters were found in your input.",
                ephemeral=True,
            )
            return

        em = discord.Embed(description=out)
        if len(em) <= 2000:
            await ctx.response.send_message("There you go!", embed=em, ephemeral=True)
        else:
            with io.BytesIO(out.encode("utf-8")) as temp:
                file = discord.File(fp=temp, filename="output.txt")
                await ctx.response.send_message("There you go!", file=file, ephemeral=True)


def setup(client: Bot) -> None:
    client.add_cog(NatoTranslator(client))
