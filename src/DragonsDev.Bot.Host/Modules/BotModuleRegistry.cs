using System.Reflection;
using DisCatSharp;

namespace DragonsDev.Bot.Host.Modules;

public sealed class BotModuleRegistry(IReadOnlyList<IBotModule> modules)
{
    public IReadOnlyList<IBotModule> Modules { get; } = modules;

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
