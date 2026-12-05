using System.Diagnostics;
using System.Runtime.InteropServices;
using DisCatSharp.ApplicationCommands;
using DisCatSharp.ApplicationCommands.Attributes;
using DisCatSharp.ApplicationCommands.Context;
using DisCatSharp.Entities;
using DisCatSharp.Enums;
using DragonsDev.Bot.Core.Abstractions;
using DragonsDev.Bot.Host.Discord.UI;

namespace DragonsDev.Bot.Host.Discord.Commands;

public sealed class GeneralCommands(IBotStatusProvider statusProvider) : ApplicationCommandsModule
{
    [SlashCommand("ping", "Checks the bot's gateway latency and uptime.")]
    public async Task PingAsync(InteractionContext ctx)
    {
        BotStatusSnapshot status = statusProvider.GetSnapshot();

        DiscordEmbed embed = BotEmbeds.Info(
                "Pong!",
                footer: $"v{status.Version}")
            .AddField(new DiscordEmbedField("Gateway Latency", $"**{status.GatewayPingMs} ms**", inline: true))
            .AddField(new DiscordEmbedField("Uptime", $"**{FormatUptime(status.Uptime)}**", inline: true))
            .Build();

        await ctx.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder().AddEmbed(embed).AsEphemeral());
    }

    [SlashCommand("botstats", "Displays runtime and bot status metrics.")]
    public async Task BotStatsAsync(InteractionContext ctx)
    {
        BotStatusSnapshot status = statusProvider.GetSnapshot();
        double memoryMb = Process.GetCurrentProcess().WorkingSet64 / (1024.0 * 1024.0);

        DiscordEmbed embed = BotEmbeds.Primary(
                "📊 Bot Statistics",
                footer: $"v{status.Version}")
            .AddField(new DiscordEmbedField("Runtime", RuntimeInformation.FrameworkDescription, inline: true))
            .AddField(new DiscordEmbedField("Latency", $"{status.GatewayPingMs} ms", inline: true))
            .AddField(new DiscordEmbedField("Guilds", status.GuildCount.ToString(), inline: true))
            .AddField(new DiscordEmbedField("Uptime", FormatUptime(status.Uptime), inline: true))
            .AddField(new DiscordEmbedField("Memory (RSS)", $"{memoryMb:F1} MB", inline: true))
            .Build();

        await ctx.CreateResponseAsync(
            InteractionResponseType.ChannelMessageWithSource,
            new DiscordInteractionResponseBuilder().AddEmbed(embed).AsEphemeral());
    }

    private static string FormatUptime(TimeSpan uptime)
        => $"{(int)uptime.TotalDays}d {uptime.Hours:D2}h {uptime.Minutes:D2}m {uptime.Seconds:D2}s";
}
