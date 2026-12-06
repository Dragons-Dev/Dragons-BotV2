using DragonsDev.Bot.Core.Entities;

namespace DragonsDev.Bot.Core.Abstractions;

public interface IFeatureFlagRepository
{
    Task<FeatureFlag?> GetAsync(string featureKey, ulong? guildId = null, CancellationToken cancellationToken = default);

    Task<IReadOnlyList<FeatureFlag>> GetForGuildAsync(ulong guildId, CancellationToken cancellationToken = default);

    Task<IReadOnlyList<FeatureFlag>> GetAllAsync(CancellationToken cancellationToken = default);

    Task<FeatureFlag> UpsertAsync(
        string featureKey,
        bool isEnabled,
        ulong? guildId = null,
        CancellationToken cancellationToken = default);

    Task<bool> DeleteAsync(string featureKey, ulong? guildId = null, CancellationToken cancellationToken = default);
}
