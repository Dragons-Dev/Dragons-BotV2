using System.Diagnostics;
using System.Runtime.InteropServices;
using DisCatSharp.ApplicationCommands;
using DisCatSharp.ApplicationCommands.Attributes;
using DisCatSharp.ApplicationCommands.Context;
using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DragonsDev.Core.Abstractions;

namespace DragonsDev.Bot.Discord.Commands;

public sealed class GeneralCommands(
    IBotStatusProvider statusProvider,
    IApplicationEmojiProvider emojiProvider) : ApplicationCommandsModule
{
    [SlashCommand("ping", "Checks the bot's gateway latency and uptime.")]
    public async Task PingAsync(InteractionContext ctx)
    {
        BotStatusSnapshot status = statusProvider.GetSnapshot();
        string emoji = emojiProvider.GetEmojiOrFallback("dragon_scale", "🐉");

        DiscordInteractionResponseBuilder response = new DiscordInteractionResponseBuilder()
            .WithContent($"{emoji} Pong! Gateway latency: **{status.GatewayPingMs} ms** | Uptime: **{FormatUptime(status.Uptime)}**")
            .AsEphemeral();

        await ctx.CreateResponseAsync(InteractionResponseType.ChannelMessageWithSource, response);
    }

    [SlashCommand("botstats", "Displays runtime and bot status metrics.")]
    public async Task BotStatsAsync(InteractionContext ctx)
    {
        BotStatusSnapshot status = statusProvider.GetSnapshot();
        string emoji = emojiProvider.GetEmojiOrFallback("dragon_scale", "🐉");
        double memoryMb = Process.GetCurrentProcess().WorkingSet64 / (1024.0 * 1024.0);

        DiscordEmbed embed = new DiscordEmbedBuilder()
            .WithTitle($"{emoji} Dragons-Bot v{status.Version}")
            .WithColor(DiscordColor.Blurple)
            .AddField(new DiscordEmbedField("Runtime", RuntimeInformation.FrameworkDescription, inline: true))
            .AddField(new DiscordEmbedField("Latency", $"{status.GatewayPingMs} ms", inline: true))
            .AddField(new DiscordEmbedField("Guilds", status.GuildCount.ToString(), inline: true))
            .AddField(new DiscordEmbedField("Uptime", FormatUptime(status.Uptime), inline: true))
            .AddField(new DiscordEmbedField("Memory (RSS)", $"{memoryMb:F1} MB", inline: true))
            .WithTimestamp(DateTimeOffset.UtcNow)
            .Build();

        DiscordInteractionResponseBuilder response = new DiscordInteractionResponseBuilder()
            .AddEmbed(embed)
            .AsEphemeral();

        await ctx.CreateResponseAsync(InteractionResponseType.ChannelMessageWithSource, response);
    }

    private static string FormatUptime(TimeSpan uptime)
        => $"{(int)uptime.TotalDays}d {uptime.Hours:D2}h {uptime.Minutes:D2}m {uptime.Seconds:D2}s";
}
