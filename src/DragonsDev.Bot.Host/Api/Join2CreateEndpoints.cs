using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Services;

namespace DragonsDev.Bot.Host.Api;

public static class Join2CreateEndpoints
{
    public sealed record TempVoiceChannelDto(
        string ChannelId,
        string GuildId,
        string OwnerId,
        string DerivedChannelId,
        DateTimeOffset CreatedAt);

    public static RouteGroupBuilder MapJoin2CreateEndpoints(this IEndpointRouteBuilder app)
    {
        RouteGroupBuilder group = app.MapGroup("/api/guilds/{guildId}/voice")
            .RequireFeature("join2create");

        group.MapGet("/temp-channels", async (
            string guildId,
            Join2CreateService join2CreateService,
            CancellationToken cancellationToken) =>
        {
            if (!ulong.TryParse(guildId, out ulong parsedGuildId) || parsedGuildId == 0)
            {
                return Results.Problem(
                    title: "Invalid Guild ID",
                    detail: "Guild ID must be a valid positive Discord snowflake.",
                    statusCode: StatusCodes.Status400BadRequest);
            }

            IReadOnlyList<TempVoiceChannel> channels = await join2CreateService.GetByGuildAsync(
                parsedGuildId,
                cancellationToken);

            return Results.Ok(channels.Select(c => new TempVoiceChannelDto(
                ChannelId: c.ChannelId.ToString(),
                GuildId: c.GuildId.ToString(),
                OwnerId: c.OwnerId.ToString(),
                DerivedChannelId: c.DerivedChannelId.ToString(),
                CreatedAt: c.CreatedAt)));
        });

        return group;
    }
}
