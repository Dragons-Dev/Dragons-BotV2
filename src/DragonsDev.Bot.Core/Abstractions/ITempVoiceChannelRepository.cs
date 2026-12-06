using DragonsDev.Bot.Core.Entities;

namespace DragonsDev.Bot.Core.Abstractions;

public interface ITempVoiceChannelRepository
{
    Task<TempVoiceChannel?> GetAsync(ulong channelId, CancellationToken cancellationToken = default);

    Task<IReadOnlyList<TempVoiceChannel>> GetByGuildAsync(ulong guildId, CancellationToken cancellationToken = default);

    Task<TempVoiceChannel> CreateAsync(TempVoiceChannel channel, CancellationToken cancellationToken = default);

    Task<bool> UpdateOwnerAsync(ulong channelId, ulong newOwnerId, CancellationToken cancellationToken = default);

    Task<bool> DeleteAsync(ulong channelId, CancellationToken cancellationToken = default);
}
