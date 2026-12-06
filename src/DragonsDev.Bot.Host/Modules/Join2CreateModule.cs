using DisCatSharp;
using DisCatSharp.Enums;
using DragonsDev.Bot.Host.Api;
using DragonsDev.Bot.Host.Discord.Join2Create;

namespace DragonsDev.Bot.Host.Modules;

public sealed class Join2CreateModule : IBotModule
{
    public string FeatureKey => "join2create";

    public string DisplayName => "Join-to-Create Voice";

    public string Description => "Dynamic temporary voice channels with interactive Voice Board controls.";

    public DiscordIntents RequiredIntents => DiscordIntents.GuildVoiceStates;

    public void ConfigureServices(IServiceCollection services, IConfiguration configuration)
    {
        services.AddSingleton<VoiceChannelSuffixProvider>();
        services.AddSingleton<Join2CreateHandler>();
    }

    public void ConfigureDiscord(DiscordClient client, IServiceProvider services)
    {
        Join2CreateHandler handler = services.GetRequiredService<Join2CreateHandler>();
        client.VoiceStateUpdated += handler.OnVoiceStateUpdatedAsync;
        client.ComponentInteractionCreated += handler.OnComponentInteractionCreatedAsync;
        client.InteractionCreated += handler.OnInteractionCreatedAsync;
    }

    public void MapEndpoints(IEndpointRouteBuilder app)
    {
        app.MapJoin2CreateEndpoints();
    }
}
