using System.Diagnostics;
using System.Runtime.InteropServices;
using DragonsDev.Bot.Core.Abstractions;

namespace DragonsDev.Bot.Host.Api;

public static class StatsEndpoints
{
    public static RouteGroupBuilder MapStatsEndpoints(this IEndpointRouteBuilder app)
    {
        RouteGroupBuilder group = app.MapGroup("/api/stats");

        group.MapGet("/", (IBotStatusProvider botStatusProvider) =>
        {
            BotStatusSnapshot bot = botStatusProvider.GetSnapshot();
            double memoryMb = Math.Round(Process.GetCurrentProcess().WorkingSet64 / (1024.0 * 1024.0), 2);

            return Results.Ok(new
            {
                bot.Version,
                bot.IsConnected,
                bot.BotUsername,
                bot.GuildCount,
                bot.GatewayPingMs,
                bot.StartedAt,
                UptimeSeconds = Math.Round(bot.Uptime.TotalSeconds, 1),
                Runtime = RuntimeInformation.FrameworkDescription,
                MemoryMb = memoryMb,
            });
        });

        return group;
    }
}
