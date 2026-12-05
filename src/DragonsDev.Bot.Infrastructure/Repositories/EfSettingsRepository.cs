using DragonsDev.Bot.Core.Abstractions;
using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Enums;
using DragonsDev.Bot.Infrastructure.Data;
using Microsoft.EntityFrameworkCore;

namespace DragonsDev.Bot.Infrastructure.Repositories;

public sealed class EfSettingsRepository(IDbContextFactory<AppDbContext> contextFactory) : ISettingsRepository
{
    public async Task<GuildSetting?> GetAsync(
        ulong guildId,
        SettingKey key,
        CancellationToken cancellationToken = default)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        return await db.GuildSettings
            .AsNoTracking()
            .FirstOrDefaultAsync(s => s.GuildId == guildId && s.Key == key, cancellationToken);
    }

    public async Task<IReadOnlyList<GuildSetting>> GetByGuildAsync(
        ulong guildId,
        CancellationToken cancellationToken = default)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        return await db.GuildSettings
            .AsNoTracking()
            .Where(s => s.GuildId == guildId)
            .OrderBy(s => s.Key)
            .ToListAsync(cancellationToken);
    }

    public async Task<IReadOnlyList<GuildSetting>> GetByKeyAsync(
        SettingKey key,
        CancellationToken cancellationToken = default)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        return await db.GuildSettings
            .AsNoTracking()
            .Where(s => s.Key == key)
            .ToListAsync(cancellationToken);
    }

    public async Task<GuildSetting> UpsertAsync(
        ulong guildId,
        SettingKey key,
        string value,
        CancellationToken cancellationToken = default)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        GuildSetting? existing = await db.GuildSettings
            .FirstOrDefaultAsync(s => s.GuildId == guildId && s.Key == key, cancellationToken);

        DateTimeOffset now = DateTimeOffset.UtcNow;
        if (existing is null)
        {
            existing = new GuildSetting
            {
                GuildId = guildId,
                Key = key,
                Value = value,
                UpdatedAt = now,
            };
            db.GuildSettings.Add(existing);
        }
        else
        {
            existing.Value = value;
            existing.UpdatedAt = now;
        }

        await db.SaveChangesAsync(cancellationToken);
        return existing;
    }

    public async Task<bool> DeleteAsync(
        ulong guildId,
        SettingKey key,
        CancellationToken cancellationToken = default)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        GuildSetting? existing = await db.GuildSettings
            .FirstOrDefaultAsync(s => s.GuildId == guildId && s.Key == key, cancellationToken);

        if (existing is null)
        {
            return false;
        }

        db.GuildSettings.Remove(existing);
        await db.SaveChangesAsync(cancellationToken);
        return true;
    }
}
