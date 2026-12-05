using DragonsDev.Bot.Core.Abstractions;
using DragonsDev.Bot.Core.Entities;
using Microsoft.Extensions.Caching.Memory;

namespace DragonsDev.Bot.Core.Services;

public sealed class FeatureFlagService(IFeatureFlagRepository repository, IMemoryCache cache)
{
    private static readonly TimeSpan CacheTtl = TimeSpan.FromMinutes(5);

    /// <summary>
    /// Resolves whether a feature is enabled using precedence: Guild override -&gt; Global flag -&gt; default (true).
    /// </summary>
    public async Task<bool> IsEnabledAsync(
        string featureKey,
        ulong? guildId = null,
        CancellationToken cancellationToken = default)
    {
        string normalizedKey = NormalizeKey(featureKey);
        string cacheKey = BuildCacheKey(normalizedKey, guildId);
        if (cache.TryGetValue(cacheKey, out bool cached))
        {
            return cached;
        }

        if (guildId is not null)
        {
            FeatureFlag? guildFlag = await repository.GetAsync(normalizedKey, guildId, cancellationToken);
            if (guildFlag is not null)
            {
                cache.Set(cacheKey, guildFlag.IsEnabled, CacheTtl);
                return guildFlag.IsEnabled;
            }
        }

        FeatureFlag? globalFlag = await repository.GetAsync(normalizedKey, guildId: null, cancellationToken);
        bool resolved = globalFlag?.IsEnabled ?? true;
        cache.Set(cacheKey, resolved, CacheTtl);
        return resolved;
    }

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
        cache.Remove(BuildCacheKey(normalizedKey, guildId));
        return saved;
    }

    public async Task<bool> ClearOverrideAsync(
        string featureKey,
        ulong? guildId = null,
        CancellationToken cancellationToken = default)
    {
        string normalizedKey = NormalizeKey(featureKey);
        bool deleted = await repository.DeleteAsync(normalizedKey, guildId, cancellationToken);
        cache.Remove(BuildCacheKey(normalizedKey, guildId));
        return deleted;
    }

    private static string NormalizeKey(string featureKey)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(featureKey);
        return featureKey.Trim().ToLowerInvariant();
    }

    private static string BuildCacheKey(string normalizedKey, ulong? guildId)
        => $"feature:{normalizedKey}:{guildId?.ToString() ?? "global"}";
}
