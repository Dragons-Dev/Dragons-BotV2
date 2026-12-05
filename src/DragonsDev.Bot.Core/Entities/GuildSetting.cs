using DragonsDev.Bot.Core.Enums;

namespace DragonsDev.Bot.Core.Entities;

public sealed class GuildSetting
{
    public long Id { get; set; }

    public ulong GuildId { get; set; }

    public SettingKey Key { get; set; }

    public string Value { get; set; } = string.Empty;

    public DateTimeOffset UpdatedAt { get; set; } = DateTimeOffset.UtcNow;
}
