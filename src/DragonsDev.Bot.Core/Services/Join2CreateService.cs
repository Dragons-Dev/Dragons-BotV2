using DragonsDev.Bot.Core.Abstractions;
using DragonsDev.Bot.Core.Entities;
using DragonsDev.Bot.Core.Exceptions;

namespace DragonsDev.Bot.Core.Services;

public sealed class Join2CreateService(ITempVoiceChannelRepository repository)
{
    public const int MinUserLimit = 0;
    public const int MaxUserLimit = 99;
    public const int MinBitrateKbps = 8;
    public const int MaxChannelNameLength = 100;

    public Task<TempVoiceChannel?> GetAsync(ulong channelId, CancellationToken cancellationToken = default)
        => repository.GetAsync(channelId, cancellationToken);

    public Task<IReadOnlyList<TempVoiceChannel>> GetByGuildAsync(
        ulong guildId,
        CancellationToken cancellationToken = default)
        => repository.GetByGuildAsync(guildId, cancellationToken);

    public Task<TempVoiceChannel> RegisterAsync(
        ulong guildId,
        ulong channelId,
        ulong ownerId,
        ulong derivedChannelId,
        CancellationToken cancellationToken = default)
    {
        TempVoiceChannel entity = new()
        {
            ChannelId = channelId,
            GuildId = guildId,
            OwnerId = ownerId,
            DerivedChannelId = derivedChannelId,
            CreatedAt = DateTimeOffset.UtcNow,
        };

        return repository.CreateAsync(entity, cancellationToken);
    }

    public Task<bool> TransferOwnershipAsync(
        ulong channelId,
        ulong newOwnerId,
        CancellationToken cancellationToken = default)
        => repository.UpdateOwnerAsync(channelId, newOwnerId, cancellationToken);

    public Task<bool> RemoveAsync(ulong channelId, CancellationToken cancellationToken = default)
        => repository.DeleteAsync(channelId, cancellationToken);

    public static int ValidateUserLimit(int limit)
    {
        if (limit < MinUserLimit || limit > MaxUserLimit)
        {
            throw new DomainValidationException(
                $"User limit must be between {MinUserLimit} (unlimited) and {MaxUserLimit}.");
        }

        return limit;
    }

    public static int ValidateBitrateKbps(int bitrateKbps, int maxBitrateKbps)
    {
        if (bitrateKbps < MinBitrateKbps || bitrateKbps > maxBitrateKbps)
        {
            throw new DomainValidationException(
                $"Bitrate must be between {MinBitrateKbps} and {maxBitrateKbps} kbps.");
        }

        return bitrateKbps;
    }

    public static string BuildChannelName(string memberDisplayName, string suffix, bool appendPossessiveS)
    {
        string cleanName = string.IsNullOrWhiteSpace(memberDisplayName) ? "User" : memberDisplayName.Trim();
        if (appendPossessiveS && !cleanName.EndsWith('s') && !cleanName.EndsWith('S'))
        {
            cleanName += "s";
        }

        string combined = $"{cleanName}{suffix}";
        return combined.Length <= MaxChannelNameLength
            ? combined
            : combined[..MaxChannelNameLength];
    }
}
