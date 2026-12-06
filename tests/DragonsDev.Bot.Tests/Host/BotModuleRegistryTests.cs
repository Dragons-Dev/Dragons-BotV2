using DisCatSharp.Enums;
using DragonsDev.Bot.Host.Modules;
using Xunit;

namespace DragonsDev.Bot.Tests.Host;

public sealed class BotModuleRegistryTests
{
    [Fact]
    public void DiscoverModules_FindsCoreAdministrationAndJoin2CreateModules()
    {
        IReadOnlyList<IBotModule> modules = BotModuleRegistry.DiscoverModules(typeof(CoreModule).Assembly);
        BotModuleRegistry registry = new(modules);

        Assert.Contains(modules, m => m is CoreModule && m.FeatureKey == "core");
        Assert.Contains(modules, m => m is AdministrationModule && m.FeatureKey == "administration");
        Assert.Contains(modules, m => m is Join2CreateModule && m.FeatureKey == "join2create");
        Assert.True(registry.GetRequiredIntents().HasFlag(DiscordIntents.GuildVoiceStates));
    }
}
