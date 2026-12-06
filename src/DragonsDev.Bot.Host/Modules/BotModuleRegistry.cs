using System.Reflection;
using DisCatSharp;
using DisCatSharp.Enums;
using DragonsDev.Bot.Core.Metadata;

namespace DragonsDev.Bot.Host.Modules;

public sealed class BotModuleRegistry
{
    private readonly Dictionary<string, IBotModule> _byFeatureKey;

    public BotModuleRegistry(IReadOnlyList<IBotModule> modules)
    {
        Modules = modules;
        _byFeatureKey = new Dictionary<string, IBotModule>(StringComparer.OrdinalIgnoreCase);

        foreach (IBotModule module in modules)
        {
            if (!_byFeatureKey.TryAdd(module.FeatureKey, module))
            {
                throw new InvalidOperationException(
                    $"Duplicate bot module FeatureKey '{module.FeatureKey}' detected on '{module.GetType().Name}'.");
            }
        }
    }

    public IReadOnlyList<IBotModule> Modules { get; }

    public DiscordIntents GetRequiredIntents()
    {
        DiscordIntents intents = default;
        foreach (IBotModule module in Modules)
        {
            intents |= module.RequiredIntents;
        }

        return intents;
    }

    public string GetDisplayName(string featureKey)
    {
        if (!string.IsNullOrWhiteSpace(featureKey)
            && _byFeatureKey.TryGetValue(featureKey.Trim(), out IBotModule? module))
        {
            return module.DisplayName;
        }

        return FeatureMetadata.GetDisplayName(featureKey);
    }

    public void ConfigureDiscord(DiscordClient client, IServiceProvider services)
    {
        foreach (IBotModule module in Modules)
        {
            module.ConfigureDiscord(client, services);
        }
    }

    public void MapEndpoints(IEndpointRouteBuilder app)
    {
        foreach (IBotModule module in Modules)
        {
            module.MapEndpoints(app);
        }
    }

    public static IReadOnlyList<IBotModule> DiscoverModules(Assembly assembly)
    {
        return assembly
            .GetTypes()
            .Where(t => t is { IsClass: true, IsAbstract: false } && typeof(IBotModule).IsAssignableFrom(t))
            .OrderBy(t => t.Name, StringComparer.Ordinal)
            .Select(t => (IBotModule)Activator.CreateInstance(t)!)
            .ToList();
    }
}

public static class BotModuleServiceCollectionExtensions
{
    public static IServiceCollection AddBotModules(
        this IServiceCollection services,
        IConfiguration configuration,
        Assembly? assembly = null)
    {
        IReadOnlyList<IBotModule> modules = BotModuleRegistry.DiscoverModules(
            assembly ?? Assembly.GetExecutingAssembly());

        foreach (IBotModule module in modules)
        {
            module.ConfigureServices(services, configuration);
        }

        services.AddSingleton(new BotModuleRegistry(modules));
        return services;
    }
}
