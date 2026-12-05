using DragonsDev.Bot.Core.Abstractions;
using DragonsDev.Bot.Infrastructure.Data;
using Microsoft.EntityFrameworkCore;

namespace DragonsDev.Bot.Host.Api;

public static class HealthEndpoints
{
    public static RouteGroupBuilder MapHealthEndpoints(this IEndpointRouteBuilder app)
    {
        RouteGroupBuilder group = app.MapGroup("/health");

        group.MapGet("/", async (
            IDbContextFactory<AppDbContext> dbContextFactory,
            IBotStatusProvider botStatusProvider,
            CancellationToken cancellationToken) =>
        {
            bool databaseHealthy;
            try
            {
                await using AppDbContext db = await dbContextFactory.CreateDbContextAsync(cancellationToken);
                databaseHealthy = await db.Database.CanConnectAsync(cancellationToken);
            }
            catch
            {
                databaseHealthy = false;
            }

            BotStatusSnapshot botStatus = botStatusProvider.GetSnapshot();
            var payload = new
            {
                status = databaseHealthy ? "healthy" : "unhealthy",
                database = databaseHealthy ? "connected" : "disconnected",
                discord = botStatus.IsConnected ? "connected" : "offline",
                timestamp = DateTimeOffset.UtcNow,
            };

            return databaseHealthy
                ? Results.Ok(payload)
                : Results.Json(payload, statusCode: StatusCodes.Status503ServiceUnavailable);
        });

        return group;
    }
}
