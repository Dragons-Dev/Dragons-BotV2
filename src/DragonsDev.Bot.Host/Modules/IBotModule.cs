using DisCatSharp;

namespace DragonsDev.Bot.Host.Modules;

public interface IBotModule
{
    string FeatureKey { get; }

    string DisplayName { get; }

    string Description { get; }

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
