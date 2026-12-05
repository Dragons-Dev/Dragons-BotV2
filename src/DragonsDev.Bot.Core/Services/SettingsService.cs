using DragonsDev.Bot.Core.Abstractions;
using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Enums;
using Microsoft.Extensions.Caching.Memory;

namespace DragonsDev.Bot.Core.Services;

public sealed class SettingsService(ISettingsRepository repository, IMemoryCache cache)
{
    private static readonly TimeSpan CacheTtl = TimeSpan.FromMinutes(10);

    public async Task<string?> GetValueAsync(
        ulong guildId,
        SettingKey key,
        CancellationToken cancellationToken = default)
    {
        string cacheKey = BuildCacheKey(guildId, key);
        if (cache.TryGetValue(cacheKey, out string? cachedValue))
        {
            return cachedValue;
        }

        GuildSetting? setting = await repository.GetAsync(guildId, key, cancellationToken);
        string? value = setting?.Value;
        cache.Set(cacheKey, value, CacheTtl);
        return value;
    }

    public Task<IReadOnlyList<GuildSetting>> GetGuildSettingsAsync(
        ulong guildId,
        CancellationToken cancellationToken = default)
        => repository.GetByGuildAsync(guildId, cancellationToken);

    public async Task<GuildSetting> SetValueAsync(
        ulong guildId,
        SettingKey key,
        string value,
        CancellationToken cancellationToken = default)
    {
        GuildSetting saved = await repository.UpsertAsync(guildId, key, value, cancellationToken);
        cache.Set(BuildCacheKey(guildId, key), saved.Value, CacheTtl);
        return saved;
    }

    public async Task<bool> RemoveAsync(
        ulong guildId,
        SettingKey key,
        CancellationToken cancellationToken = default)
    {
        bool deleted = await repository.DeleteAsync(guildId, key, cancellationToken);
        cache.Remove(BuildCacheKey(guildId, key));
        return deleted;
    }

    private static string BuildCacheKey(ulong guildId, SettingKey key)
        => $"settings:{guildId}:{(int)key}";
}
