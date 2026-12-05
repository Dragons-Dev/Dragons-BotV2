using DragonsDev.Bot.Host.Api;

namespace DragonsDev.Bot.Host.Modules;

public sealed class AdministrationModule : IBotModule
{
    public string FeatureKey => "administration";

    public string DisplayName => "Administration & Settings";

    public string Description => "Guild settings management, feature flag overrides, and guild config APIs.";

    public void MapEndpoints(IEndpointRouteBuilder app)
    {
        app.MapGuildSettingsEndpoints();
    }
}
