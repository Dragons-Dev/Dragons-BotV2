using DisCatSharp;
using DisCatSharp.Enums;

namespace DragonsDev.Bot.Host.Modules;

public interface IBotModule
{
    string FeatureKey { get; }

    string DisplayName { get; }

    string Description { get; }

    DiscordIntents RequiredIntents => default;

    void ConfigureServices(IServiceCollection services, IConfiguration configuration)
    {
    }

    void ConfigureDiscord(DiscordClient client, IServiceProvider services)
    {
    }

    void MapEndpoints(IEndpointRouteBuilder app)
    {
    }
}
