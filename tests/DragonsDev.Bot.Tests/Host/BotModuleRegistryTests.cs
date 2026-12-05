using DragonsDev.Bot.Host.Modules;
using Xunit;

namespace DragonsDev.Bot.Tests.Host;

public sealed class BotModuleRegistryTests
{
    [Fact]
    public void DiscoverModules_FindsCoreAndAdministrationModules()
    {
        IReadOnlyList<IBotModule> modules = BotModuleRegistry.DiscoverModules(typeof(CoreModule).Assembly);

        Assert.Contains(modules, m => m is CoreModule && m.FeatureKey == "core");
        Assert.Contains(modules, m => m is AdministrationModule && m.FeatureKey == "administration");
    }
}
