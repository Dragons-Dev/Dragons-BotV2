using DragonsDev.Bot.Core.Abstractions;
using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Infrastructure.Data;
using Microsoft.EntityFrameworkCore;

namespace DragonsDev.Bot.Infrastructure.Repositories;

public sealed class EfTempVoiceChannelRepository(
    IDbContextFactory<AppDbContext> contextFactory) : ITempVoiceChannelRepository
{
    public async Task<TempVoiceChannel?> GetAsync(
        ulong channelId,
        CancellationToken cancellationToken = default)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        return await db.TempVoiceChannels
            .AsNoTracking()
            .FirstOrDefaultAsync(c => c.ChannelId == channelId, cancellationToken);
    }

    public async Task<IReadOnlyList<TempVoiceChannel>> GetByGuildAsync(
        ulong guildId,
        CancellationToken cancellationToken = default)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        return await db.TempVoiceChannels
            .AsNoTracking()
            .Where(c => c.GuildId == guildId)
            .OrderBy(c => c.CreatedAt)
            .ToListAsync(cancellationToken);
    }

    public async Task<TempVoiceChannel> CreateAsync(
        TempVoiceChannel channel,
        CancellationToken cancellationToken = default)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        db.TempVoiceChannels.Add(channel);
        await db.SaveChangesAsync(cancellationToken);
        return channel;
    }

    public async Task<bool> UpdateOwnerAsync(
        ulong channelId,
        ulong newOwnerId,
        CancellationToken cancellationToken = default)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        int affected = await db.TempVoiceChannels
            .Where(c => c.ChannelId == channelId)
            .ExecuteUpdateAsync(setters => setters.SetProperty(c => c.OwnerId, newOwnerId), cancellationToken);

        return affected > 0;
    }

    public async Task<bool> DeleteAsync(ulong channelId, CancellationToken cancellationToken = default)
    {
        await using AppDbContext db = await contextFactory.CreateDbContextAsync(cancellationToken);
        int affected = await db.TempVoiceChannels
            .Where(c => c.ChannelId == channelId)
            .ExecuteDeleteAsync(cancellationToken);

        return affected > 0;
    }
}
