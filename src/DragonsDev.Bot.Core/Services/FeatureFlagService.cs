using DragonsDev.Bot.Core.Abstractions;
using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Exceptions;
using Microsoft.Extensions.Caching.Memory;

namespace DragonsDev.Bot.Core.Services;

public sealed class FeatureFlagService(IFeatureFlagRepository repository, IMemoryCache cache)
{
    public const int MaxFeatureKeyLength = 128;

    private static readonly TimeSpan CacheTtl = TimeSpan.FromMinutes(5);

    private sealed record CachedFlag(bool? Value);

    /// <summary>
    /// Resolves whether a feature is enabled using precedence: Guild override -&gt; Global flag -&gt; default (true).
    /// Global and guild overrides are cached independently so global updates take effect immediately across all guilds.
    /// </summary>
    public async Task<bool> IsEnabledAsync(
        string featureKey,
        ulong? guildId = null,
        CancellationToken cancellationToken = default)
    {
        string normalizedKey = NormalizeKey(featureKey);

        if (guildId is not null)
        {
            bool? guildOverride = await GetRawFlagAsync(normalizedKey, guildId, cancellationToken);
            if (guildOverride.HasValue)
            {
                return guildOverride.Value;
            }
        }

        bool? globalFlag = await GetRawFlagAsync(normalizedKey, guildId: null, cancellationToken);
        return globalFlag ?? true;
    }

    public Task<IReadOnlyList<FeatureFlag>> GetForGuildAsync(
        ulong guildId,
        CancellationToken cancellationToken = default)
        => repository.GetForGuildAsync(guildId, cancellationToken);

    public Task<IReadOnlyList<FeatureFlag>> GetAllAsync(CancellationToken cancellationToken = default)
        => repository.GetAllAsync(cancellationToken);

    public async Task<FeatureFlag> SetFlagAsync(
        string featureKey,
        bool isEnabled,
        ulong? guildId = null,
        CancellationToken cancellationToken = default)
    {
        string normalizedKey = NormalizeKey(featureKey);
        FeatureFlag saved = await repository.UpsertAsync(normalizedKey, isEnabled, guildId, cancellationToken);
        cache.Set(BuildCacheKey(normalizedKey, guildId), new CachedFlag(saved.IsEnabled), CacheTtl);
        return saved;
    }

    public async Task<bool> ClearOverrideAsync(
        string featureKey,
        ulong? guildId = null,
        CancellationToken cancellationToken = default)
    {
        string normalizedKey = NormalizeKey(featureKey);
        bool deleted = await repository.DeleteAsync(normalizedKey, guildId, cancellationToken);
        cache.Set(BuildCacheKey(normalizedKey, guildId), new CachedFlag(null), CacheTtl);
        return deleted;
    }

    private async Task<bool?> GetRawFlagAsync(
        string normalizedKey,
        ulong? guildId,
        CancellationToken cancellationToken)
    {
        string cacheKey = BuildCacheKey(normalizedKey, guildId);
        if (cache.TryGetValue(cacheKey, out CachedFlag? cached) && cached is not null)
        {
            return cached.Value;
        }

        FeatureFlag? flag = await repository.GetAsync(normalizedKey, guildId, cancellationToken);
        bool? value = flag?.IsEnabled;
        cache.Set(cacheKey, new CachedFlag(value), CacheTtl);
        return value;
    }

    private static string NormalizeKey(string featureKey)
    {
        if (string.IsNullOrWhiteSpace(featureKey))
        {
            throw new DomainValidationException("Feature key cannot be empty.");
        }

        string normalized = featureKey.Trim().ToLowerInvariant();
        if (normalized.Length > MaxFeatureKeyLength)
        {
            throw new DomainValidationException(
                $"Feature key cannot exceed {MaxFeatureKeyLength} characters.");
        }

        return normalized;
    }

    private static string BuildCacheKey(string normalizedKey, ulong? guildId)
        => $"feature:raw:{normalizedKey}:{guildId?.ToString() ?? "global"}";
}
