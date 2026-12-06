using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Enums;
using DragonsDev.Bot.Core.Exceptions;
using DragonsDev.Bot.Core.Services;
using DragonsDev.Bot.Infrastructure.Data;
using DragonsDev.Bot.Infrastructure.Repositories;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Caching.Memory;
using Xunit;

namespace DragonsDev.Bot.Tests.Infrastructure;

public sealed class SettingsRepositoryTests
{
    [Fact]
    public async Task UpsertGetAndDelete_WorkAgainstSqliteInMemory()
    {
        await using SqliteTestContextFactory factory = await SqliteTestContextFactory.CreateAsync();
        EfSettingsRepository repository = new(factory);
        const ulong guildId = 123456789012345678UL;

        GuildSetting inserted = await repository.UpsertAsync(guildId, SettingKey.ModLogChannel, "987654321");
        Assert.Equal(guildId, inserted.GuildId);
        Assert.Equal("987654321", inserted.Value);

        GuildSetting updated = await repository.UpsertAsync(guildId, SettingKey.ModLogChannel, "111222333");
        Assert.Equal(inserted.Id, updated.Id);
        Assert.Equal("111222333", updated.Value);

        GuildSetting? fetched = await repository.GetAsync(guildId, SettingKey.ModLogChannel);
        Assert.NotNull(fetched);
        Assert.Equal("111222333", fetched.Value);

        bool deleted = await repository.DeleteAsync(guildId, SettingKey.ModLogChannel);
        Assert.True(deleted);
        Assert.Null(await repository.GetAsync(guildId, SettingKey.ModLogChannel));
    }

    [Fact]
    public async Task SettingsService_CachesValuesValidatesSnowflakesAndInvalidatesOnUpdate()
    {
        await using SqliteTestContextFactory factory = await SqliteTestContextFactory.CreateAsync();
        EfSettingsRepository repository = new(factory);
        using MemoryCache cache = new(new MemoryCacheOptions());
        SettingsService service = new(repository, cache);
        const ulong guildId = 42UL;

        Assert.Null(await service.GetValueAsync(guildId, SettingKey.CurrencyName));

        await service.SetValueAsync(guildId, SettingKey.CurrencyName, "Dragon Scales");
        Assert.Equal("Dragon Scales", await service.GetValueAsync(guildId, SettingKey.CurrencyName));

        await service.SetValueAsync(guildId, SettingKey.CurrencyName, "Gold");
        Assert.Equal("Gold", await service.GetValueAsync(guildId, SettingKey.CurrencyName));

        await Assert.ThrowsAsync<DomainValidationException>(
            () => service.SetValueAsync(guildId, SettingKey.ModLogChannel, "not-a-snowflake"));

        await Assert.ThrowsAsync<DomainValidationException>(
            () => service.SetValueAsync(guildId, SettingKey.CurrencyName, "   "));

        Assert.True(await service.RemoveAsync(guildId, SettingKey.CurrencyName));
        Assert.Null(await service.GetValueAsync(guildId, SettingKey.CurrencyName));
    }

    [Fact]
    public async Task AppDbContext_SupportsDateTimeOffsetOrderingOnSqlite()
    {
        await using SqliteTestContextFactory factory = await SqliteTestContextFactory.CreateAsync();
        EfSettingsRepository repository = new(factory);

        await repository.UpsertAsync(1UL, SettingKey.CurrencyName, "First");
        await repository.UpsertAsync(2UL, SettingKey.CurrencyName, "Second");

        await using AppDbContext db = await factory.CreateDbContextAsync();
        List<GuildSetting> ordered = await db.GuildSettings
            .OrderByDescending(s => s.UpdatedAt)
            .ToListAsync();

        Assert.Equal(2, ordered.Count);
    }
}
