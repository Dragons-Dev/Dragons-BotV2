namespace DragonsDev.Bot.Core.Entities;

public sealed class TempVoiceChannel
{
    public ulong ChannelId { get; set; }

    public ulong GuildId { get; set; }

    public ulong OwnerId { get; set; }

    public ulong DerivedChannelId { get; set; }

    public DateTimeOffset CreatedAt { get; set; } = DateTimeOffset.UtcNow;
}
