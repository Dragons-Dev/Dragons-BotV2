using DragonsDev.Bot.Core.Services;
using DragonsDev.Bot.Infrastructure.Repositories;
using DragonsDev.Bot.Tests.Infrastructure;
using Microsoft.Extensions.Caching.Memory;
using Xunit;

namespace DragonsDev.Bot.Tests.Core;

public sealed class FeatureFlagServiceTests
{
    [Fact]
    public async Task IsEnabledAsync_RespectsGuildOverrideOverGlobalOverDefault()
    {
        await using SqliteTestContextFactory factory = await SqliteTestContextFactory.CreateAsync();
        EfFeatureFlagRepository repository = new(factory);
        using MemoryCache cache = new(new MemoryCacheOptions());
        FeatureFlagService service = new(repository, cache);
        const ulong guildId = 999UL;

        // Default when neither global nor guild flag exists is true
        Assert.True(await service.IsEnabledAsync("economy", guildId));

        // Global disable applies when no guild override exists
        await service.SetFlagAsync("Economy", isEnabled: false);
        cache.Compact(1.0);
        Assert.False(await service.IsEnabledAsync("economy", guildId));

        // Guild override takes precedence over global flag
        await service.SetFlagAsync("economy", isEnabled: true, guildId: guildId);
        Assert.True(await service.IsEnabledAsync("economy", guildId));

        // Clearing guild override falls back to global flag
        Assert.True(await service.ClearOverrideAsync("economy", guildId));
        Assert.False(await service.IsEnabledAsync("economy", guildId));
    }
}
