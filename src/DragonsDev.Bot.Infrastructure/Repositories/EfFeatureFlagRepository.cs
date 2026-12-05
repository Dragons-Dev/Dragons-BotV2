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

    public async Task<bool> DeleteAsync(
        string featureKey,
        ulong? guildId = null,
        CancellationToken cancellationToken = default)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        FeatureFlag? existing = await db.FeatureFlags
            .FirstOrDefaultAsync(
                f => f.FeatureKey == featureKey && f.GuildId == guildId,
                cancellationToken);

        if (existing is null)
        {
            return false;
        }

        db.FeatureFlags.Remove(existing);
        await db.SaveChangesAsync(cancellationToken);
        return true;
    }
}
