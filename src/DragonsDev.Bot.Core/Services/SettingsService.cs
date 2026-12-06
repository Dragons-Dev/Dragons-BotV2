using DragonsDev.Bot.Core.Abstractions;
using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Enums;
using DragonsDev.Bot.Core.Exceptions;
using DragonsDev.Bot.Core.Metadata;
using Microsoft.Extensions.Caching.Memory;

namespace DragonsDev.Bot.Core.Services;

public sealed class SettingsService(ISettingsRepository repository, IMemoryCache cache)
{
    public const int MaxValueLength = 1024;

    private static readonly TimeSpan CacheTtl = TimeSpan.FromMinutes(10);

    private sealed record CachedSetting(string? Value);

    public async Task<string?> GetValueAsync(
        ulong guildId,
        SettingKey key,
        CancellationToken cancellationToken = default)
    {
        string cacheKey = BuildCacheKey(guildId, key);
        if (cache.TryGetValue(cacheKey, out CachedSetting? cached) && cached is not null)
        {
            return cached.Value;
        }

        GuildSetting? setting = await repository.GetAsync(guildId, key, cancellationToken);
        string? value = setting?.Value;
        cache.Set(cacheKey, new CachedSetting(value), CacheTtl);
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
        string validated = ValidateValue(key, value);
        GuildSetting saved = await repository.UpsertAsync(guildId, key, validated, cancellationToken);
        cache.Set(BuildCacheKey(guildId, key), new CachedSetting(saved.Value), CacheTtl);
        return saved;
    }

    public async Task<bool> RemoveAsync(
        ulong guildId,
        SettingKey key,
        CancellationToken cancellationToken = default)
    {
        bool deleted = await repository.DeleteAsync(guildId, key, cancellationToken);
        cache.Set(BuildCacheKey(guildId, key), new CachedSetting(null), CacheTtl);
        return deleted;
    }

    private static string ValidateValue(SettingKey key, string value)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            throw new DomainValidationException("Setting value cannot be empty.");
        }

        string trimmed = value.Trim();
        if (trimmed.Length > MaxValueLength)
        {
            throw new DomainValidationException(
                $"Setting value cannot exceed {MaxValueLength} characters.");
        }

        SettingDefinition definition = SettingMetadata.Get(key);
        if (definition.ValueKind != SettingValueKind.Text && !ulong.TryParse(trimmed, out ulong id))
        {
            throw new DomainValidationException(
                $"Setting '{definition.DisplayName}' requires a valid numeric Discord snowflake ID.");
        }
        else if (definition.ValueKind != SettingValueKind.Text && ulong.TryParse(trimmed, out ulong parsedId) && parsedId == 0)
        {
            throw new DomainValidationException(
                $"Setting '{definition.DisplayName}' requires a non-zero Discord snowflake ID.");
        }

        return trimmed;
    }

    private static string BuildCacheKey(ulong guildId, SettingKey key)
        => $"settings:{guildId}:{(int)key}";
}
