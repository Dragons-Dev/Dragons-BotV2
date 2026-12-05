namespace DragonsDev.Bot.Core.Entities;

public sealed class FeatureFlag
{
    public long Id { get; set; }

    /// <summary>
    /// Null represents the global default flag; a non-null value overrides the flag for a specific guild.
    /// </summary>
    public ulong? GuildId { get; set; }

    public string FeatureKey { get; set; } = string.Empty;

    public bool IsEnabled { get; set; } = true;

    public DateTimeOffset UpdatedAt { get; set; } = DateTimeOffset.UtcNow;
}
