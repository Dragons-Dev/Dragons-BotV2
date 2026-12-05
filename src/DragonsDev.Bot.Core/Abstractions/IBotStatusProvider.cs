namespace DragonsDev.Bot.Core.Abstractions;

public sealed record BotStatusSnapshot(
    bool IsConnected,
    string BotUsername,
    int GuildCount,
    int GatewayPingMs,
    DateTimeOffset StartedAt,
    TimeSpan Uptime,
    string Version);

public interface IBotStatusProvider
{
    BotStatusSnapshot GetSnapshot();
}
