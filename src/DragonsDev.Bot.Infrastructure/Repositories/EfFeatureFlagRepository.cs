using DragonsDev.Bot.Core.Abstractions;
using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Infrastructure.Data;
using Microsoft.EntityFrameworkCore;

namespace DragonsDev.Bot.Infrastructure.Repositories;

public sealed class EfFeatureFlagRepository(IDbContextFactory<AppDbContext> contextFactory) : IFeatureFlagRepository
{
    public async Task<FeatureFlag?> GetAsync(
        string featureKey,
        ulong? guildId = null,
        CancellationToken cancellationToken = default)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        return await db.FeatureFlags
            .AsNoTracking()
            .FirstOrDefaultAsync(
                f => f.FeatureKey == featureKey && f.GuildId == guildId,
                cancellationToken);
    }

    public async Task<IReadOnlyList<FeatureFlag>> GetForGuildAsync(
        ulong guildId,
        CancellationToken cancellationToken = default)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        return await db.FeatureFlags
            .AsNoTracking()
            .Where(f => f.GuildId == null || f.GuildId == guildId)
            .OrderBy(f => f.FeatureKey)
            .ThenBy(f => f.GuildId.HasValue)
            .ToListAsync(cancellationToken);
    }

    public async Task<IReadOnlyList<FeatureFlag>> GetAllAsync(CancellationToken cancellationToken = default)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        return await db.FeatureFlags
            .AsNoTracking()
            .OrderBy(f => f.FeatureKey)
            .ThenBy(f => f.GuildId)
            .ToListAsync(cancellationToken);
    }

    public async Task<FeatureFlag> UpsertAsync(
        string featureKey,
        bool isEnabled,
        ulong? guildId = null,
        CancellationToken cancellationToken = default)
    {
        try
        {
            return await UpsertCoreAsync(featureKey, isEnabled, guildId, cancellationToken);
        }
        catch (DbUpdateException)
        {
            // Retry once if a concurrent insert hit the unique index.
            return await UpsertCoreAsync(featureKey, isEnabled, guildId, cancellationToken);
        }
    }

    public async Task<bool> DeleteAsync(
        string featureKey,
        ulong? guildId = null,
        CancellationToken cancellationToken = default)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        int affected = await db.FeatureFlags
            .Where(f => f.FeatureKey == featureKey && f.GuildId == guildId)
            .ExecuteDeleteAsync(cancellationToken);

        return affected > 0;
    }

    private async Task<FeatureFlag> UpsertCoreAsync(
        string featureKey,
        bool isEnabled,
        ulong? guildId,
        CancellationToken cancellationToken)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        FeatureFlag? existing = await db.FeatureFlags
            .FirstOrDefaultAsync(
                f => f.FeatureKey == featureKey && f.GuildId == guildId,
                cancellationToken);

        DateTimeOffset now = DateTimeOffset.UtcNow;
        if (existing is null)
        {
            existing = new FeatureFlag
            {
                FeatureKey = featureKey,
                GuildId = guildId,
                IsEnabled = isEnabled,
                UpdatedAt = now,
            };
            db.FeatureFlags.Add(existing);
        }
        else
        {
            existing.IsEnabled = isEnabled;
            existing.UpdatedAt = now;
        }

        await db.SaveChangesAsync(cancellationToken);
        return existing;
    }
}
