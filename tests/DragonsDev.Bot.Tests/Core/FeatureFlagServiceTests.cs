using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Services;
using DragonsDev.Bot.Infrastructure.Repositories;
using DragonsDev.Bot.Tests.Infrastructure;
using Microsoft.Extensions.Caching.Memory;
using Xunit;

namespace DragonsDev.Bot.Tests.Core;

public sealed class FeatureFlagServiceTests
{
    [Fact]
    public async Task IsEnabledAsync_GlobalUpdateImmediatelyAffectsCachedGuilds()
    {
        await using SqliteTestContextFactory factory = await SqliteTestContextFactory.CreateAsync();
        EfFeatureFlagRepository repository = new(factory);
        using MemoryCache cache = new(new MemoryCacheOptions());
        FeatureFlagService service = new(repository, cache);
        const ulong guildId = 999UL;

        // Populate both guild and global cache entries (defaults to true)
        Assert.True(await service.IsEnabledAsync("economy", guildId));

        // Disabling globally MUST immediately take effect for already-cached guilds without cache compaction
        await service.SetFlagAsync("Economy", isEnabled: false);
        Assert.False(await service.IsEnabledAsync("economy", guildId));

        // Guild override takes precedence over global flag
        await service.SetFlagAsync("economy", isEnabled: true, guildId: guildId);
        Assert.True(await service.IsEnabledAsync("economy", guildId));

        // Clearing guild override falls back to global flag
        Assert.True(await service.ClearOverrideAsync("economy", guildId));
        Assert.False(await service.IsEnabledAsync("economy", guildId));

        // Clearing global flag falls back to default (true) immediately
        Assert.True(await service.ClearOverrideAsync("economy", guildId: null));
        Assert.True(await service.IsEnabledAsync("economy", guildId));
    }

    [Fact]
    public async Task GlobalFlags_CannotInsertDuplicatesAndSupportGetForGuild()
    {
        await using SqliteTestContextFactory factory = await SqliteTestContextFactory.CreateAsync();
        EfFeatureFlagRepository repository = new(factory);

        FeatureFlag first = await repository.UpsertAsync("modmail", isEnabled: false, guildId: null);
        FeatureFlag second = await repository.UpsertAsync("modmail", isEnabled: true, guildId: null);
        Assert.Equal(first.Id, second.Id);

        await repository.UpsertAsync("modmail", isEnabled: false, guildId: 100UL);
        await repository.UpsertAsync("modmail", isEnabled: false, guildId: 200UL);

        IReadOnlyList<FeatureFlag> guild100Flags = await repository.GetForGuildAsync(100UL);
        Assert.Equal(2, guild100Flags.Count);
        Assert.DoesNotContain(guild100Flags, f => f.GuildId == 200UL);
    }
}
