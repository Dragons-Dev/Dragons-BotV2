using DragonsDev.Bot.Host.Api;

namespace DragonsDev.Bot.Host.Modules;

public sealed class CoreModule : IBotModule
{
    public string FeatureKey => "core";

    public string DisplayName => "Core & Health";

    public string Description => "Bot health checks, runtime statistics, and core status commands.";

    public void MapEndpoints(IEndpointRouteBuilder app)
    {
        app.MapHealthEndpoints();
        app.MapStatsEndpoints();
    }
}
